"""Entrypoint de teste: FastAPI real com coleta local e provedor de IA falso."""

import argparse
import json
import os
import socket
import sys
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from bs4 import BeautifulSoup
from pytest_socket import socket_allow_hosts

from raio_x import analise, cli, verificacao_evidencia
from raio_x.cli import (
    ligar_estrategia,
    ligar_execucao_web,
    ligar_exportacoes,
    ligar_investigacao,
    ligar_listas,
)
from raio_x.execucao.investigacao import TransporteDeTeste
from raio_x.provedores_ia import ConfigIA
from raio_x.web.app import criar_app
from raio_x.web.tarefas import Tarefas

HOST = "127.0.0.1"
TESTES = Path(__file__).resolve().parents[1]
DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
SITES = {
    "https://consulta-sift.example.com/": "/aurora.html",
    "https://lote-sift.example.org/": "/brisa.html",
}
TRECHOS = ("Camiseta Aurora por R$ 59,90.", "Boné Brisa por R$ 39,90.")


def buscador_fixture(porta: int):
    def buscar(url: str) -> dict:
        # Nunca resolva o domínio recebido nem siga redirecionamentos.
        caminho = SITES[url]
        conexao = HTTPConnection(HOST, porta, timeout=3)
        try:
            conexao.request("GET", caminho)
            resposta = conexao.getresponse()
            if resposta.status != 200:
                raise RuntimeError(f"Fixture {caminho}: HTTP {resposta.status}")
            texto = BeautifulSoup(resposta.read(), "html.parser").get_text(
                "\n", strip=True
            )
        finally:
            conexao.close()
        return {
            "status": 200,
            "url_final": url,
            "evidencia_loja": True,
            "markdown": texto,
        }

    return buscar


def trecho_fixture(prompt: str) -> str:
    for trecho in TRECHOS:
        if trecho in prompt:
            return trecho
    raise ValueError("O provedor falso não recebeu conteúdo dos sites fixture")


def verificar_falso(_system, user, schema, *_args, **_kwargs):
    return schema.model_validate(
        {
            "tipo_negocio": "ecommerce",
            "identidade": {"e_loja_do_lead": True, "motivo": "Catálogo sintético"},
            "conteudo_hostil": {"detectado": False},
            "consistencia": {},
            "dimensoes": {
                "comercial": {
                    "aprovada": True,
                    "evidencias": [
                        {"trecho": trecho_fixture(user), "tipo": "observado"}
                    ],
                },
                **{
                    d: {"aprovada": False, "motivo": "Não avaliada na fixture"}
                    for d in ("cs", "suporte", "risco")
                },
            },
        }
    )


def analisar_falso(_system, user, schema, *_args, **_kwargs):
    return schema.model_validate(
        {
            "tipo_negocio": "ecommerce",
            "potencial": {"nota": 65, "justificativa": "Catálogo sintético"},
            "segmento_porte": {
                "segmento": "Moda",
                "porte": "pequeno",
                "justificativa": "Catálogo de roupas e acessórios",
                "trecho": trecho_fixture(user),
            },
            "fit": [],
        }
    )


def ligar_prospeccao_sintetica(workspace: Path, saida: Path):
    """A API da prospecção (#154) sobre um catálogo e um Workspace sintéticos, na pasta do teste.

    É a mesma `ligar_prospeccao` que `raio-x web --catalogo RAIZ` usa. O catálogo tem 9
    estabelecimentos sintéticos de RJ: 1 já conhecido do Workspace, 1 ambíguo (a raiz tem duas
    Companies) e 7 novos, então a prévia de meta 10 tem 8 candidatos (duas páginas) e 1 ambíguo.
    """
    # Os dados sintéticos são os dos testes de integração; este processo não herda o pythonpath do pytest.
    sys.path[:0] = [str(TESTES), str(TESTES / "execucao")]
    from catalogo_sintetico import FONTE_RFB, estabelecimento
    from prospeccao_sintetica import preparar_workspace

    from raio_x.catalogo import publicar
    from raio_x.cli import ligar_prospeccao
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco

    catalogo = workspace / "catalogo"
    publicar(
        catalogo,
        estabelecimentos=[estabelecimento(n) for n in range(1, 10)],
        fonte_estabelecimentos=FONTE_RFB,
    )
    banco = pasta_do_banco(saida)
    armazenamento = ArmazenamentoSqlite.abrir(banco)
    try:
        preparar_workspace(armazenamento, "beta")
    finally:
        armazenamento.fechar()
    return ligar_prospeccao(banco, catalogo)


def ligar_empresas_sinteticas(
    saida: Path, dossie: bool = False, criterios: bool = False
):
    """A base de empresas (#322) sobre o mesmo banco: 4 empresas sintéticas e as 3 da prospecção."""
    sys.path[:0] = [str(TESTES / "empresas_web")]
    from demonstracao import semear

    from raio_x.cli import ligar_empresas

    semear(saida)
    if dossie:
        from dossie_sintetico import semear_completa, semear_fonte_longa

        ids = semear_completa(saida)
        semear_fonte_longa(saida, ids["company"], "Dossiê Exemplo")
    if criterios:
        from dossie_sintetico import semear_com_criterios

        semear_com_criterios(saida)
    # Políticas sintéticas: só a Evidence restrita restringe.
    return ligar_empresas(saida, fonte_restrita=lambda _politica: False)


def ligar_empresas_com_gates(patch, saida: Path, caso: str):
    """Uma análise real (site e IA simulados) já qualificada, para os gates do dossiê (#431).

    `aprovado` passa nos oito gates; `desconhecido` usa um ICP fora da forma, e o gate de ICP fica
    sem avaliação. O relógio das rotas é o da análise, para nada vencer.
    """
    sys.path[:0] = [
        str(TESTES / p)
        for p in ("", "investigacao", "execucao", "site", "orquestracao")
    ]
    from duravel_sintetico import INICIO, WS
    from test_analise_duravel import OFERTAS
    from test_qualificacao_servico import Cenario

    from raio_x import cli
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.web import empresas as rotas

    arm = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    try:
        cenario = Cenario(arm)
        cenario.ativar_icp(
            "uf:um_de:RJ" if caso == "aprovado" else "uf:qualquer",
        )
        cenario.qualificar()
    finally:
        arm.fechar()
    patch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: list(OFERTAS))
    patch.setattr(rotas, "_agora", lambda: INICIO)
    return cli.ligar_empresas(saida, WS)


def ligar_site_a_confirmar(patch, saida: Path):
    """Uma empresa cujo site não mostra o CNPJ, para confirmar pela página (#373).

    A análise é real, com site e IA simulados, lida há uma hora para nada vencer. Quem requalifica
    depois de confirmar ou desfazer é o consumidor do servidor, como com `--ler-sites`; a jornada
    só encurta o intervalo entre as voltas dele.
    """
    sys.path[:0] = [
        str(TESTES / p)
        for p in ("", "investigacao", "execucao", "site", "orquestracao")
    ]
    import test_qualificacao_servico as sintetico
    from duravel_sintetico import WS, Relogio
    from test_analise_duravel import OFERTAS

    from raio_x import cli
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.web import investigacoes

    lido = datetime.now(UTC) - timedelta(hours=1)
    patch.setattr(sintetico, "relogio", lambda: Relogio(lido, passo=timedelta()))
    arm = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    try:
        sintetico.Cenario(
            arm,
            pag=sintetico.pagina(taxID=None),
            icp_antes=True,
            fonte=f"{lido:%Y-%m}",
        ).qualificar()
    finally:
        arm.fechar()
    concluir_prospeccao(saida)  # ao consumidor só sobra requalificar

    class Voltas(Event):
        def wait(self, timeout=None):
            return super().wait(min(timeout or 0.2, 0.2))

    def sem_leitura(pedido):
        raise AssertionError(f"A jornada não lê sites: {pedido.url.host}")

    patch.setattr(investigacoes, "Event", Voltas)
    patch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: list(OFERTAS))
    return (
        cli.ligar_empresas(saida, WS),
        cli.ligar_confirmacoes(saida, WS),
        ligar_investigacao(saida, WS, transporte=TransporteDeTeste(sem_leitura)),
    )


def concluir_prospeccao(saida: Path):
    """A semente deixa candidatos na fila, e lista só sai de prospecção terminada: cancele-os."""
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco

    armazenamento = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    try:
        armazenamento.tx.execute(
            "UPDATE investigation_run SET estado = 'cancelada', terminada_em = criada_em"
            " WHERE estado = 'na_fila'"
        )
    finally:
        armazenamento.fechar()


def jornada_investigacao(workspace: Path, saida: Path):
    """Uma empresa com sugestão e outra aguardando site, no catálogo da jornada."""
    sys.path[:0] = [str(TESTES)]
    from catalogo_sintetico import FONTE_OSM, ponto_osm

    from raio_x.catalogo import publicar
    from raio_x.cli import ligar_prospeccao
    from raio_x.db.sqlite import pasta_do_banco

    def responder(req):
        # Marca até a primeira consulta a robots, sem abrir conexão nem resolver nomes.
        (workspace / "leitura").touch()
        assert req.url.host == "example.org"
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html>sem pista</html>",
        )

    catalogo = workspace / "catalogo"
    publicar(
        catalogo,
        pontos_osm=[ponto_osm(1, dominio="example.com"), ponto_osm(3)],
        fonte_pontos_osm=FONTE_OSM,
    )
    return (
        ligar_prospeccao(pasta_do_banco(saida), catalogo),
        ligar_investigacao(saida, transporte=TransporteDeTeste(responder)),
    )


def servir(app, workspace: Path) -> None:
    """Sobe numa porta livre do loopback e avisa o harness pelo arquivo `porta-app`."""
    servidor = uvicorn.Server(
        uvicorn.Config(app, ws="none", timeout_graceful_shutdown=3)
    )
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        porta = sock.getsockname()[1]
        (workspace / "porta-app").write_text(f"{porta}\n", encoding="utf-8")
        servidor.run(sockets=[sock])


class Registro(list):
    """Lista do mundo de fora que também vai para um arquivo, que o teste lê."""

    def __init__(self, arquivo: Path, nome: str, anotar=lambda item: item) -> None:
        super().__init__()
        self.arquivo, self.nome, self.anotar = arquivo, nome, anotar

    def append(self, item) -> None:
        super().append(item)
        linha = json.dumps([self.nome, self.anotar(item)], default=str)
        with self.arquivo.open("a", encoding="utf-8") as saida:
            saida.write(linha + "\n")


def servir_jornada(workspace: Path, saida: Path, *, sem_ia: bool) -> None:
    """O app que `raio-x web` monta, sobre o mundo simulado da jornada (parte 1)."""
    sys.path.insert(0, str(TESTES))
    import jornada_completa_suporte as suporte

    saida.mkdir(exist_ok=True)
    with suporte.mundo(workspace, texto_hostil=True) as fora:
        if sem_ia:
            os.environ.pop("ANTHROPIC_API_KEY")
        registro = workspace / "registro.jsonl"
        fora.site.pedidos = Registro(registro, "pedidos")
        fora.rede.destinos = Registro(registro, "destinos")
        fora.nomes = Registro(registro, "nomes")
        fora.externas = Registro(registro, "externas")
        fora.ia.pedidos = Registro(registro, "ia", lambda pedido: pedido[0])
        args = SimpleNamespace(
            saida=saida, host=HOST, catalogo=fora.catalogo, ler_sites=True
        )
        execucao = ligar_execucao_web(saida)
        cli._reter_paginas(saida, cli.WORKSPACE_BETA, simular=False)
        servir(cli._app_da_web(args, execucao), workspace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("porta_sites", type=int)
    parser.add_argument(
        "--execucao-duravel",
        action="store_true",
        help="tarefas sobre o banco, como no `sift web` (o monitor precisa dele)",
    )
    parser.add_argument("--investigacao", action="store_true")
    parser.add_argument("--dossie", action="store_true", help="a empresa com dossiê")
    parser.add_argument(
        "--criterios",
        action="store_true",
        help="a empresa com quatro ofertas e o resultado de cada critério (#589)",
    )
    parser.add_argument(
        "--gates",
        choices=("aprovado", "desconhecido"),
        help="só a base com uma empresa qualificada",
    )
    parser.add_argument(
        "--confirmacao",
        action="store_true",
        help="só a base com uma empresa de site sem CNPJ, para confirmar (#373)",
    )
    parser.add_argument(
        "--fila", action="store_true", help="Leads ordenados para a estratégia"
    )
    parser.add_argument(
        "--acionaveis",
        action="store_true",
        help="um Lead qualificado com as listas ligadas à qualificação (#330)",
    )
    parser.add_argument(
        "--jornada",
        action="store_true",
        help="o app instalado, sem dado gravado; só rede, DNS, IA e catálogo (#56)",
    )
    parser.add_argument(
        "--sem-ia", action="store_true", help="com --jornada: nenhuma chave de IA"
    )
    args = parser.parse_args()
    if not (DIST / "index.html").is_file():
        parser.error("web/dist ausente: rode npm run build em web/")

    # O subprocesso não herda as restrições de socket do pytest.
    socket_allow_hosts([HOST, "localhost"], allow_unix_socket=True)
    saida = args.workspace / "saida"
    if args.jornada:
        servir_jornada(args.workspace, saida, sem_ia=args.sem_ia)
        return
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PYTHON_DOTENV_DISABLED", "1")
        patch.setenv("OPENAI_API_KEY", "ficticia-e2e")
        patch.setattr(verificacao_evidencia, "executar_estruturado", verificar_falso)
        patch.setattr(analise, "executar_estruturado", analisar_falso)
        ConfigIA(saida).atualizar(provedor_ativo="openai")
        buscar = buscador_fixture(args.porta_sites)
        tarefas = Tarefas(
            saida,
            fabrica_buscador=lambda: nullcontext(buscar),
            execucao=ligar_execucao_web(saida) if args.execucao_duravel else None,
        )
        investigacao = None
        if args.investigacao:
            prospeccao, investigacao = jornada_investigacao(args.workspace, saida)
        else:
            prospeccao = ligar_prospeccao_sintetica(args.workspace, saida)
        confirmacoes = None
        if args.confirmacao:
            empresas, confirmacoes, investigacao = ligar_site_a_confirmar(patch, saida)
        elif args.gates:
            empresas = ligar_empresas_com_gates(patch, saida, args.gates)
        else:
            empresas = ligar_empresas_sinteticas(saida, args.dossie, args.criterios)
        estrategia = ligar_estrategia(saida)
        if args.fila:
            from fila_sintetica import semear

            ws, ofertas = semear(saida)
            patch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: ofertas)
            estrategia = ligar_estrategia(saida, ws)
        listas = ligar_listas(saida)
        exportacoes = ligar_exportacoes(saida)
        if args.acionaveis:
            from fila_sintetica import semear

            ws, ofertas = semear(saida)
            patch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: ofertas)
            empresas = cli.ligar_empresas(saida, ws, fonte_restrita=lambda _p: False)
            concluir_prospeccao(saida)
            from raio_x.cli import ligar_prospeccao
            from raio_x.db.sqlite import pasta_do_banco

            prospeccao = ligar_prospeccao(
                pasta_do_banco(saida), args.workspace / "catalogo", ws
            )
            investigacao = ligar_investigacao(saida, ws)
            listas = ligar_listas(saida, ws, **cli._qualificacao_das_listas(saida, ws))
            exportacoes = ligar_exportacoes(saida, ws)
        app = criar_app(
            saida,
            dist=DIST,
            tarefas=tarefas,
            prospeccao=prospeccao,
            empresas=empresas,
            estrategia=estrategia,
            investigacao=investigacao,
            listas=listas,
            exportacoes=exportacoes,
            confirmacoes=confirmacoes,
        )
        servir(app, args.workspace)


if __name__ == "__main__":
    main()
