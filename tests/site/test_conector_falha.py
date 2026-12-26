"""Site fora do ar vira `Result.falha` (#275): matriz de respostas, com o par oposto de cada caso.

Transporte e Policy Gate reais sobre `httpx.MockTransport`, relógio e DNS falsos: nada abre rede.
Só domínios reservados e CNPJ sintético.
"""

from collections.abc import Callable, Mapping
from typing import Any

import httpx
import pytest
from site_conector import (
    CNPJ,
    OUTRO,
    PUBLICO,
    SITE,
    Ambiente,
    ambiente,
    aprova_tudo,
    dns_publico,
    formatado,
    html,
    menu,
    site_completo,
)
from transporte_falso import HTML, FluxoLento, FluxoQuebrado, pagina, redirect

from raio_x.pistas import (
    Action,
    EvidenciaRef,
    FalhaDaFonte,
    MotivoNegacao,
    Node,
    PolicyGate,
    Result,
    Roteador,
)
from raio_x.site.conector import (
    ConectorSite,
    LeituraDoSite,
    PaginaDoSite,
    VinculoAgregador,
    abrir_transporte,
    falha_da_leitura,
    pagina_do_site,
)
from raio_x.site.manifesto import ACAO_LER, ADAPTADOR, MANIFESTO
from raio_x.site.transporte import Limites, Motivo, Pagina

DOMINIO = Node("dominio", "example.com")
ACAO = Action(ACAO_LER, DOMINIO, "completo", ADAPTADOR)
INICIAL = f"{SITE}/"
ROBOTS = f"{SITE}/robots.txt"
WWW = "https://www.example.com/"

Rotas = Mapping[str, Any]


def levanta(erro: type[Exception]) -> Callable[[httpx.Request], httpx.Response]:
    def rota(_pedido: httpx.Request) -> httpx.Response:
        raise erro("falha sintética")

    return rota


def status(codigo: int, corpo: bytes = b"x", **cabecalhos: str) -> httpx.Response:
    return httpx.Response(codigo, headers={**HTML, **cabecalhos}, content=corpo)


def ler(rotas: Rotas, limites: Limites | None = None) -> Result:
    return ambiente(rotas).conector(limites).executar(ACAO)


def com_retry(segundos: str) -> httpx.Response:
    return httpx.Response(429, headers={"retry-after": segundos})


def lento(amb: Ambiente) -> httpx.Response:
    fluxo = FluxoLento(amb.relogio, [b"<html>", b"</html>"], por_pedaco=30.0)
    return httpx.Response(200, headers=HTML, stream=fluxo)


def cortado() -> httpx.Response:
    fluxo = FluxoQuebrado([b"<html>"], httpx.ReadError("queda sintética"))
    return httpx.Response(200, headers=HTML, stream=fluxo)


# ------------------------------------------------------------------ conta como falha
@pytest.mark.parametrize(
    ("rotas", "falha"),
    [
        ({ROBOTS: levanta(httpx.ConnectTimeout)}, FalhaDaFonte.TEMPO_ESGOTADO),
        ({INICIAL: levanta(httpx.ReadTimeout)}, FalhaDaFonte.TEMPO_ESGOTADO),
        ({ROBOTS: levanta(httpx.ConnectError)}, FalhaDaFonte.CONEXAO_RECUSADA),
        ({INICIAL: levanta(httpx.ConnectError)}, FalhaDaFonte.CONEXAO_RECUSADA),
        ({INICIAL: levanta(httpx.ReadError)}, FalhaDaFonte.CONEXAO_RECUSADA),
        ({INICIAL: cortado()}, FalhaDaFonte.CONEXAO_RECUSADA),
        ({INICIAL: status(500)}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({INICIAL: status(503, b"")}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({INICIAL: status(599)}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({ROBOTS: status(503)}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({INICIAL: redirect(WWW), WWW: status(502)}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({INICIAL: com_retry("1")}, FalhaDaFonte.LIMITE_DE_REQUISICOES),
        ({ROBOTS: com_retry("1")}, FalhaDaFonte.LIMITE_DE_REQUISICOES),
        ({INICIAL: status(429)}, FalhaDaFonte.LIMITE_DE_REQUISICOES),
        ({INICIAL: com_retry("9999")}, FalhaDaFonte.LIMITE_DE_REQUISICOES),
    ],
)
def test_issue_275_falha_de_transporte_conta(
    rotas: dict[str, Any], falha: FalhaDaFonte
) -> None:
    assert ler(rotas) == Result(ACAO, (), falha)


def test_issue_275_corpo_que_nao_chega_no_prazo_conta_como_tempo_esgotado() -> None:
    amb = ambiente({})
    amb.servidor.rotas[INICIAL] = lento(amb)
    assert amb.conector().executar(ACAO).falha is FalhaDaFonte.TEMPO_ESGOTADO


def conector_com_dns(
    dns: Callable[..., list[str]],
    guardrail: Callable[[str], dict[str, Any]] = aprova_tudo,
    limites: Limites | None = None,
) -> tuple[ConectorSite, Ambiente]:
    amb = ambiente()
    transporte = abrir_transporte(
        limites,
        cliente=amb.servidor.cliente(),
        relogio=amb.relogio.agora,
        dormir=amb.relogio.dormir,
        resolvedor_dns=dns,
        guardrail_url=guardrail,
    )
    return ConectorSite(transporte), amb


def sem_nome(_host: str, _porta: int = 443) -> list[str]:
    raise OSError("sem nome")


def test_issue_275_nome_que_nao_resolve_conta_e_nada_e_pedido() -> None:
    for dns in (sem_nome, lambda _h, _p=443: []):
        conector, amb = conector_com_dns(dns)
        assert conector.executar(ACAO).falha is FalhaDaFonte.NOME_NAO_RESOLVIDO
        assert amb.servidor.pedidos == []
    # par oposto: o mesmo site, com o nome resolvendo.
    conector, _ = conector_com_dns(dns_publico)
    assert conector.executar(ACAO).falha is None


# ------------------------------------------------------------------ não conta
@pytest.mark.parametrize(
    "rotas",
    [
        {INICIAL: pagina()},  # lida, sem pista
        {INICIAL: pagina(b"")},
        {INICIAL: status(200, b"%PDF", **{"content-type": "application/pdf"})},
        {},  # 404
        {INICIAL: status(410)},
        {INICIAL: status(499)},
        {INICIAL: status(600)},
        {INICIAL: status(401)},
        {INICIAL: status(403)},
        {INICIAL: status(451)},
        {INICIAL: status(503, b"<html>captcha</html>")},  # desafio: respondeu
        {ROBOTS: pagina(b"User-agent: *\nDisallow: /"), INICIAL: pagina()},
        {ROBOTS: redirect(ROBOTS)},  # robots.txt em laço
        {INICIAL: redirect(INICIAL)},
        {INICIAL: redirect(f"{OUTRO}/")},  # para fora do domínio
        {INICIAL: redirect(f"{SITE}/login")},
        {INICIAL: pagina(html('<div id="root"></div><script src="/a.js"></script>'))},
    ],
)
def test_issue_275_site_que_respondeu_nao_e_falha(rotas: dict[str, Any]) -> None:
    assert ler(rotas) == Result(ACAO)


def test_issue_275_429_que_passa_na_segunda_tentativa_nao_e_falha() -> None:
    amb = ambiente()
    respostas = [com_retry("1"), site_completo()[INICIAL]]
    amb.servidor.rotas[INICIAL] = lambda _pedido: respostas.pop(0)
    resultado = amb.conector().executar(ACAO)
    assert resultado.falha is None and len(resultado.arestas) == 1


def test_issue_275_recusa_por_politica_nao_e_falha() -> None:
    def bloqueia(url: str) -> dict[str, Any]:
        return {"decisao": "BLOQUEADA", "url_limpa": url, "motivos": "sintético"}

    for conector, amb in (
        conector_com_dns(dns_publico, bloqueia),
        conector_com_dns(lambda _h, _p=443: ["10.0.0.1"]),  # nome interno
    ):
        assert conector.executar(ACAO) == Result(ACAO)
        assert amb.servidor.pedidos == []


@pytest.mark.parametrize(
    "limites", [Limites(max_bytes_por_pagina=10), Limites(max_bytes_por_execucao=10)]
)
def test_issue_275_limite_do_proprio_sift_nao_e_falha_do_site(limites: Limites) -> None:
    assert ler({INICIAL: pagina(html("texto " * 50))}, limites) == Result(ACAO)


def test_issue_275_prazo_da_execucao_ja_gasto_nao_e_falha_do_site() -> None:
    amb = ambiente()
    conector = amb.conector(Limites(tempo_por_execucao_s=5.0))
    amb.relogio.t += 5.0  # gasto por outros sites da mesma execução
    assert conector.executar(ACAO) == Result(ACAO)
    assert amb.servidor.pedidos == []


@pytest.mark.parametrize(
    "queda", [status(503), levanta(httpx.ReadTimeout), levanta(httpx.ConnectError)]
)
def test_issue_275_uma_pagina_que_respondeu_basta(queda: Any) -> None:
    rotas = {url: queda for url in site_completo()}
    rotas[INICIAL] = site_completo()[INICIAL]
    resultado = ler(rotas)
    assert resultado.falha is None
    assert [a.para for a in resultado.arestas] == [Node("cnpj", CNPJ)]


# ------------------------------------------------------------------ domínio já encerrado
@pytest.mark.parametrize(
    ("rotas", "falha"),
    [
        ({ROBOTS: status(503)}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({ROBOTS: status(500)}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({ROBOTS: status(599)}, FalhaDaFonte.ERRO_DO_SERVIDOR),
        ({ROBOTS: status(600)}, None),
        ({ROBOTS: redirect(ROBOTS)}, None),
        ({ROBOTS: status(302)}, None),
        ({ROBOTS: status(503, b"<html>captcha</html>")}, None),
        ({INICIAL: status(429)}, FalhaDaFonte.LIMITE_DE_REQUISICOES),
        ({INICIAL: status(403)}, None),
    ],
)
def test_issue_275_segunda_acao_no_dominio_encerrado_repete_a_falha(
    rotas: dict[str, Any], falha: FalhaDaFonte | None
) -> None:
    amb = ambiente(rotas)
    conector = amb.conector()
    assert conector.executar(ACAO).falha is falha
    pedidos = len(amb.servidor.pedidos)
    outra = Action(ACAO_LER, DOMINIO, "rodape", ADAPTADOR)
    assert conector.executar(outra) == Result(outra, (), falha)
    assert len(amb.servidor.pedidos) == pedidos


def test_issue_275_encerramento_do_robots_e_isolado_por_dominio() -> None:
    outro = "https://example.org/robots.txt"
    amb = ambiente({ROBOTS: redirect(ROBOTS), outro: status(503)})
    transporte = amb.transporte()
    conector = ConectorSite(transporte)
    outra = Action(ACAO_LER, Node("dominio", "example.org"), "completo", ADAPTADOR)
    for _ in range(2):
        assert conector.executar(ACAO).falha is None
        assert conector.executar(outra).falha is FalhaDaFonte.ERRO_DO_SERVIDOR
    assert amb.servidor.urls() == [ROBOTS] * (Limites().max_redirects + 1) + [outro]
    repetidas = transporte.resumo().resultados[-2:]
    assert [p.status_do_encerramento for p in repetidas] == [None, 503]
    for repetida in repetidas:
        assert repetida.motivo is Motivo.DOMINIO_ENCERRADO
        assert repetida.status is None
        assert repetida.detalhe == Motivo.ROBOTS_INACESSIVEL.value


# ------------------------------------------------------------------ tabela inteira
def leitura(
    motivo: Motivo | None, status: int | None = None, detalhe: str | None = None
) -> LeituraDoSite:
    recebida = Pagina(INICIAL, status, None, 0, motivo, detalhe=detalhe)
    return LeituraDoSite((PaginaDoSite(recebida),))


CONTAM = {
    Motivo.LIMITE_TEMPO_PAGINA: FalhaDaFonte.TEMPO_ESGOTADO,
    Motivo.ERRO_DE_REDE: FalhaDaFonte.CONEXAO_RECUSADA,
    Motivo.LIMITE_429: FalhaDaFonte.LIMITE_DE_REQUISICOES,
    Motivo.RETRY_AFTER_INVALIDO: FalhaDaFonte.LIMITE_DE_REQUISICOES,
    Motivo.RETRY_AFTER_ACIMA_DO_TETO: FalhaDaFonte.LIMITE_DE_REQUISICOES,
}


@pytest.mark.parametrize("motivo", list(Motivo))
def test_issue_275_todo_motivo_do_transporte_esta_classificado(motivo: Motivo) -> None:
    assert falha_da_leitura(leitura(motivo)) is CONTAM.get(motivo)
    com_5xx = falha_da_leitura(leitura(motivo, 503))
    assert com_5xx is (
        None if motivo is Motivo.DESAFIO else FalhaDaFonte.ERRO_DO_SERVIDOR
    )


@pytest.mark.parametrize("negacao", list(MotivoNegacao))
def test_issue_275_das_recusas_do_gate_so_o_nome_que_nao_resolve_conta(
    negacao: MotivoNegacao,
) -> None:
    sem_dns = negacao is MotivoNegacao.DNS_NAO_RESOLVEU
    assert falha_da_leitura(leitura(Motivo.NEGADO_PELO_GATE, None, negacao.value)) is (
        FalhaDaFonte.NOME_NAO_RESOLVIDO if sem_dns else None
    )


@pytest.mark.parametrize("motivo", list(Motivo))
def test_issue_275_dominio_encerrado_segue_o_motivo_que_o_encerrou(
    motivo: Motivo,
) -> None:
    # Sem status anterior, robots inacessível por si só não comprova um erro 5xx.
    encerrada = leitura(Motivo.DOMINIO_ENCERRADO, None, motivo.value)
    assert falha_da_leitura(encerrada) is CONTAM.get(motivo)


# ------------------------------------------------------------------ quem usa o conector
def test_issue_275_manifesto_declara_um_servidor_por_recurso() -> None:
    assert MANIFESTO.servidor_por_recurso is True


@pytest.mark.parametrize("fora_do_ar", [True, False])
def test_issue_275_com_agregador_a_falha_e_a_mesma(fora_do_ar: bool) -> None:
    pedidas: list[Node] = []

    def permitir(_origem: Any, destino: Node) -> EvidenciaRef:
        pedidas.append(destino)
        return EvidenciaRef("ev-sintetica")

    vinculo = VinculoAgregador(
        DOMINIO, Node("url_canonica", f"{OUTRO}/exemplo"), permitir
    )
    rotas = {INICIAL: status(503)} if fora_do_ar else {INICIAL: pagina(html(menu()))}
    conector = ConectorSite(ambiente(rotas).transporte(), agregador=vinculo)
    assert conector.manifesto.servidor_por_recurso is True
    esperada = FalhaDaFonte.ERRO_DO_SERVIDOR if fora_do_ar else None
    assert conector.executar(ACAO) == Result(ACAO, (), esperada)
    assert pedidas == []


def test_issue_275_o_roteador_sozinho_segue_como_com_o_resultado_vazio() -> None:
    def rodar(rotas: Rotas) -> Any:
        return Roteador(
            alvo="alvo_exemplo",
            adaptadores=[ambiente(rotas).conector()],
            avaliador=PolicyGate(
                resolvedor=lambda _host: [PUBLICO], guardrail_url=aprova_tudo
            ),
            limite_de_acoes=5,
        ).executar([DOMINIO, Node("dominio", "example.net")])

    fora, vazio = rodar({INICIAL: status(503)}), rodar({})
    assert len(fora.acoes) == 2
    for campo in ("acoes", "nos", "arestas", "descartes", "custo_total", "completo"):
        assert getattr(fora, campo) == getattr(vazio, campo), campo


def test_issue_275_a_falha_nao_leva_endereco_nem_conteudo() -> None:
    resultado = ler({INICIAL: status(503, b"segredo-sintetico")})
    assert repr(resultado.falha) == (
        "<FalhaDaFonte.ERRO_DO_SERVIDOR: 'erro_do_servidor'>"
    )


# ------------------------------------------------------------------ charset do cabeçalho
COM_ACENTO = html(f"<p>Clínica São João - CNPJ {formatado(CNPJ)}</p>")
NAO_SAO_DE_TEXTO = ("hex", "base64", "rot13", "zlib", "undefined", "idna", "punycode")


def com_charset(charset: str, corpo: bytes = COM_ACENTO) -> httpx.Response:
    return status(200, corpo, **{"content-type": f"text/html; charset={charset}"})


@pytest.mark.parametrize("charset", [*NAO_SAO_DE_TEXTO, "PunyCode", '"hex"', "nada"])
def test_issue_275_charset_que_nao_e_de_texto_e_lido_em_utf_8(charset: str) -> None:
    em_utf_8 = ler({INICIAL: com_charset("utf-8")})
    assert [a.para for a in em_utf_8.arestas] == [Node("cnpj", CNPJ)]
    assert ler({INICIAL: com_charset(charset)}) == em_utf_8  # mesmo trecho, sem falha


def test_issue_275_charset_de_texto_continua_valendo() -> None:
    """Par oposto: o acento só sai certo com a codificação que o cabeçalho diz."""
    corpo = COM_ACENTO.decode("utf-8").encode("iso-8859-1")
    em_utf_8 = ler({INICIAL: com_charset("utf-8")})
    assert ler({INICIAL: com_charset("iso-8859-1", corpo)}) == em_utf_8
    assert ler({INICIAL: com_charset("hex", corpo)}) != em_utf_8


@pytest.mark.parametrize("charset", [*NAO_SAO_DE_TEXTO, "a\0b", "", "../x", "x" * 5000])
def test_issue_275_nenhum_nome_de_charset_derruba_a_pagina(charset: str) -> None:
    tipo = f"text/html; charset={charset}"
    recebida = Pagina(INICIAL, 200, tipo, len(COM_ACENTO), None, corpo=COM_ACENTO)
    lida = pagina_do_site(recebida)
    assert lida.dados is not None and [c.valor for c in lida.dados.cnpjs] == [CNPJ]
    assert "Clínica São João" in repr(lida.lida)


# ------------------------------------------------------------------ página recebida
def test_issue_275_pagina_do_site_transforma_sem_buscar() -> None:
    amb = ambiente()
    recebida = amb.transporte().buscar(INICIAL)
    pedidos = len(amb.servidor.pedidos)
    lida = pagina_do_site(recebida)
    assert lida.pagina is recebida and lida.lida is not None and lida.dados is not None
    assert [c.valor for c in lida.dados.cnpjs] == [CNPJ]
    assert len(amb.servidor.pedidos) == pedidos


def test_issue_275_pagina_do_site_sem_html_legivel_nao_tem_campos() -> None:
    pdf = Pagina(INICIAL, 200, "application/pdf", 4, None, corpo=b"%PDF")
    assert pagina_do_site(pdf) == PaginaDoSite(pdf, erro="conteudo_nao_html")
    parada = Pagina(INICIAL, None, None, 0, Motivo.ERRO_DE_REDE)
    assert pagina_do_site(parada) == PaginaDoSite(parada)
