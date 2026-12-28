"""#543: as rotas do histórico (envio em partes, recusas, privacidade, exportações) e a ligação de
`raio-x web`. Só dados sintéticos."""

import asyncio
import json
import logging
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

import jsonschema
import pytest
from catalogo_sintetico import FONTE_RFB, cnpj_sintetico, estabelecimento
from fastapi.testclient import TestClient
from icp_historico_suporte import csv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "exportacao"))

from exportacao_suporte import OFERTA, Banco

from raio_x import catalogo, cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.listas import ContatosDoAlvo
from raio_x.listas.lista import MotivoDoHistorico
from raio_x.migracao_beta import WORKSPACE_BETA as WS
from raio_x.portfolio import Portfolio
from raio_x.provedores_ia import ConfigIA
from raio_x.qualificacao import HistoricoDeQualificacoes, Icp
from raio_x.web.app import criar_app
from raio_x.web.exportacoes import ExportacoesDaWeb

pytestmark = pytest.mark.integracao

PREFIXO = "/api/icp/historico"
TESTE = PREFIXO + "/teste"
UM = PREFIXO + "/{historico_id}"
DA_BASE, DO_CATALOGO = cnpj_sintetico(1), cnpj_sintetico(2)
MARCA = "marca7q2"
NOME, FONE = "Fulana Sintetica Marcadora", "(11) 90000-7777"
MIB = 1024 * 1024
LISTA = "lista-1"


@pytest.fixture(autouse=True)
def sem_chave_de_ia(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def raiz(tmp_path):
    raiz = tmp_path / "catalogo"
    catalogo.publicar(
        raiz,
        estabelecimentos=(estabelecimento(1), estabelecimento(2)),
        fonte_estabelecimentos=FONTE_RFB,
    )
    return raiz


@pytest.fixture
def saida(tmp_path):
    return tmp_path / "saida"


def montar(saida, **rotas):
    return criar_app(saida, dist=saida / "dist", **rotas)


@pytest.fixture
def cliente(saida, raiz):
    ligado = cli.ligar_historico(saida, catalogo=str(raiz))
    with TestClient(montar(saida, historico_icp=ligado)) as c:
        yield c


def enviar(c, *linhas, corpo=None, tipo="text/csv", substitui=None):
    return c.post(
        PREFIXO,
        content=csv(*linhas) if corpo is None else corpo,
        headers={"content-type": tipo},
        params={} if substitui is None else {"substitui": substitui},
    )


def gravar_icp(saida):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        historico = HistoricoDeQualificacoes(
            arm.qualificacoes,
            lambda *_: None,  # só grava a versão; não qualifica
            agora=lambda: datetime(2026, 12, 1, tzinfo=UTC),
        )
        historico.gravar_icp(Icp(WS, "icp", 1, ("uf:um_de:SP",)))


class _Falha:
    """Um serviço que falha em toda operação."""

    def __init__(self, erro):
        self.erro = erro

    def ler(self):
        raise self.erro

    def enviar(self, conteudo, substitui):
        raise self.erro

    def remover(self, historico_id):
        raise self.erro

    def testar(self, versao, oferta):
        raise self.erro


def as_quatro(c):
    return (
        ("get", PREFIXO, c.get(PREFIXO)),
        ("post", PREFIXO, enviar(c, f"{DA_BASE},,ganho,,")),
        ("delete", UM, c.delete(f"{PREFIXO}/h-1")),
        ("get", TESTE, c.get(TESTE, params={"versao": 1})),
    )


# ------------------------------------------------------------------ contrato
def conferir(spec, resposta, metodo, modelo, vistos):
    codigo = str(resposta.status_code)
    respostas = spec["paths"][modelo][metodo]["responses"]
    assert codigo in respostas, f"{metodo} {modelo}: {codigo} fora do OpenAPI"
    if codigo == "204":
        assert not resposta.content
    else:
        esquema = respostas[codigo]["content"]["application/json"]["schema"]
        jsonschema.validate(
            resposta.json(), {**esquema, "components": spec["components"]}
        )
    vistos.setdefault((metodo, modelo), set()).add(codigo)


def test_issue_543_cada_rota_responde_o_que_o_openapi_declara(saida, cliente, tmp_path):
    spec = cliente.app.openapi()
    assert list(spec["paths"][PREFIXO]["post"]["requestBody"]["content"]) == [
        "text/csv"
    ]
    vistos = {}

    def ver(metodo, modelo, resposta, codigo):
        assert resposta.status_code == codigo, resposta.text
        conferir(spec, resposta, metodo, modelo, vistos)
        return resposta

    vazio = ver("get", PREFIXO, cliente.get(PREFIXO), 200).json()
    assert vazio["historico"] is None
    linhas = (f"{DA_BASE},,ganho,,", f"{DO_CATALOGO},,perdido,,", "123,,ganho,,")
    resposta = ver("post", PREFIXO, enviar(cliente, *linhas), 201)
    primeiro = resposta.json()["historico"]
    assert (primeiro["total"], primeiro["aceitos"]) == (3, 2)
    ver("get", PREFIXO, cliente.get(PREFIXO), 200)
    ver("post", PREFIXO, enviar(cliente, f"{DA_BASE},,ganho,,"), 409)
    ver("post", PREFIXO, enviar(cliente, "x", tipo="text/plain"), 415)
    ver("post", PREFIXO, enviar(cliente, corpo=b"z" * (5 * MIB + 1)), 413)
    ver("post", PREFIXO, enviar(cliente, corpo=b"nome\nx"), 422)

    gravar_icp(saida)
    teste = ver("get", TESTE, cliente.get(TESTE, params={"versao": 1}), 200).json()
    assert (teste["historico_id"], teste["icp_versao"]) == (primeiro["id"], 1)
    assert (teste["ranking"], teste["motivo_sem_ranking"]) == (None, "sem_oferta")
    assert (teste["ganhos"]["total"], teste["perdidos"]["total"]) == (1, 1)
    ver("get", TESTE, cliente.get(TESTE, params={"versao": 9}), 404)
    ver("get", TESTE, cliente.get(TESTE, params={"versao": "x"}), 422)

    troca = enviar(cliente, f"{DA_BASE},,ganho,,", substitui=primeiro["id"])
    segundo = ver("post", PREFIXO, troca, 201).json()["historico"]
    assert segundo["id"] != primeiro["id"]
    ver("delete", UM, cliente.delete(f"{PREFIXO}/{primeiro['id']}"), 404)
    ver("delete", UM, cliente.delete(f"{PREFIXO}/{segundo['id']}"), 204)
    assert ver("get", PREFIXO, cliente.get(PREFIXO), 200).json()["historico"] is None
    ver("get", TESTE, cliente.get(TESTE, params={"versao": 1}), 404)

    for base in (None, _Falha(ErroPersistencia("x")), _Falha(BancoOcupado("x"))):
        app = montar(tmp_path / "sem-banco", historico_icp=base)
        with TestClient(app) as c:
            for metodo, modelo, r in as_quatro(c):
                conferir(spec, r, metodo, modelo, vistos)

    declarados = {
        (metodo, modelo): set(operacao["responses"])
        for modelo, operacoes in spec["paths"].items()
        # As rotas de proposta (#544) têm o mesmo teste em `test_icp_historico_proposta_web`.
        if modelo.startswith(PREFIXO) and modelo != PREFIXO + "/proposta"
        for metodo, operacao in operacoes.items()
    }
    # O id é texto livre: o 422 do DELETE só existe no lugar do formato padrão do FastAPI.
    declarados["delete", UM] -= {"422"}
    assert vistos == declarados


# ------------------------------------------------------------------ recusas
def gravado(c):
    resposta = enviar(c, f"{DA_BASE},,ganho,,")
    assert resposta.status_code == 201, resposta.text
    return c


RECUSAS = {
    "csv_vazio": (422, None, lambda c: enviar(c, corpo=b" \n ")),
    "csv_invalido": (
        422,
        2,
        lambda c: enviar(c, corpo=f'cnpj,resultado\n"{MARCA},ganho'.encode()),
    ),
    "sem_registros": (
        422,
        None,
        lambda c: enviar(c, corpo=f"cnpj,resultado,{MARCA}".encode()),
    ),
    "cabecalho_invalido": (
        422,
        1,
        lambda c: enviar(c, corpo=f"{MARCA},valor\n1,2".encode()),
    ),
    "coluna_duplicada": (
        422,
        1,
        lambda c: enviar(
            c, corpo=f"cnpj,cnpj,resultado\n{MARCA},{MARCA},ganho".encode()
        ),
    ),
    "separador_ambiguo": (
        422,
        1,
        lambda c: enviar(
            c,
            corpo=(
                "Site;Resultado;Cliente,Site,Status\n"
                f"{MARCA}.example.org;ganho;dado,example.com,perdido"
            ).encode(),
        ),
    ),
    "historico_grande": (422, None, lambda c: enviar(c, *[f"{MARCA},,ganho,,"] * 2001)),
    "csv_grande": (
        413,
        None,
        lambda c: enviar(c, corpo=MARCA.encode() * (5 * MIB // len(MARCA) + 1)),
    ),
    "tipo_invalido": (
        415,
        None,
        lambda c: enviar(
            c,
            corpo=f"cnpj={MARCA}".encode(),
            tipo="application/x-www-form-urlencoded",
        ),
    ),
    "historico_ja_existe": (
        409,
        None,
        lambda c: enviar(gravado(c), f"{DA_BASE},,ganho,,", substitui=MARCA),
    ),
    "historico_inexistente": (404, None, lambda c: c.delete(f"{PREFIXO}/{MARCA}")),
    "versao_inexistente": (
        404,
        None,
        lambda c: gravado(c).get(TESTE, params={"versao": 987654321}),
    ),
    "oferta_inexistente": (
        404,
        None,
        lambda c: gravado(c).get(TESTE, params={"versao": 1, "oferta": MARCA}),
    ),
    "pedido_invalido": (422, None, lambda c: c.get(TESTE, params={"versao": MARCA})),
}


@pytest.mark.parametrize("codigo", RECUSAS)
def test_issue_543_cada_recusa_tem_codigo_e_nao_repete_o_valor(saida, cliente, codigo):
    status, linha, pedir = RECUSAS[codigo]
    gravar_icp(saida)
    resposta = pedir(cliente)
    assert resposta.status_code == status, resposta.text
    detalhe = resposta.json()["detail"]
    assert detalhe["codigo"] == codigo
    assert detalhe.get("linha") == linha
    assert set(detalhe) <= {"codigo", "mensagem", "linha"}
    assert MARCA not in resposta.text and "987654321" not in resposta.text


def test_issue_543_oferta_vazia_e_um_valor_que_o_arquivo_nao_tem(saida, cliente):
    gravar_icp(saida)
    r = gravado(cliente).get(TESTE, params={"versao": 1, "oferta": ""})
    assert (r.status_code, r.json()["detail"]["codigo"]) == (404, "oferta_inexistente")


@pytest.mark.parametrize(
    ("base", "status", "codigo"),
    [
        (None, 503, "historico_indisponivel"),
        (_Falha(BancoOcupado(MARCA)), 503, "banco_ocupado"),
        (_Falha(ErroPersistencia(MARCA)), 500, "historico_falhou"),
        (_Falha(ValueError(MARCA)), 500, "historico_falhou"),
    ],
)
def test_issue_543_falha_do_banco_sai_sem_o_motivo_interno(saida, base, status, codigo):
    with TestClient(montar(saida, historico_icp=base)) as c:
        for _, _, r in as_quatro(c):
            assert (r.status_code, r.json()["detail"]["codigo"]) == (status, codigo)
            assert MARCA not in r.text


def test_issue_543_catalogo_que_nao_abre_recusa_sem_gravar(saida, tmp_path, cliente):
    sem_catalogo = cli.ligar_historico(saida, catalogo=str(tmp_path / MARCA))
    with TestClient(montar(saida, historico_icp=sem_catalogo)) as c:
        for r in (c.get(PREFIXO), enviar(c, f"{DA_BASE},,ganho,,")):
            assert r.status_code == 503
            assert r.json()["detail"]["codigo"] == "fonte_indisponivel"
            assert MARCA not in r.text
    assert cliente.get(PREFIXO).json()["historico"] is None


# ------------------------------------------------------------------ envio em partes
def pelo_asgi(app, partes, tipo):
    """Manda o corpo em partes direto ao app e conta quantas ele pediu até começar a resposta."""
    fila, pedidas, respostas = list(partes), 0, []

    async def receive():
        nonlocal pedidas
        if not fila:
            return {"type": "http.disconnect"}
        pedidas += 1
        corpo = fila.pop(0)
        return {"type": "http.request", "body": corpo, "more_body": bool(fila)}

    async def send(mensagem):
        if mensagem["type"] == "http.response.start":
            respostas.append((mensagem["status"], pedidas))

    cabecalhos = [(b"host", b"testserver")]
    if tipo is not None:
        cabecalhos.append((b"content-type", tipo.encode()))
    escopo = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": PREFIXO,
        "raw_path": PREFIXO.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": cabecalhos,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    asyncio.run(app(escopo, receive, send))
    return respostas[0]


@pytest.mark.parametrize(
    "tipo",
    [
        None,
        "application/json",
        "multipart/form-data; boundary=x",
        "application/x-www-form-urlencoded",
        "text/plain",
        "text/csvx",
    ],
)
def test_issue_543_outro_content_type_recusa_antes_de_ler_o_corpo(cliente, tipo):
    partes = [b"cnpj,resultado\n", f"{DA_BASE},ganho".encode()]
    assert pelo_asgi(cliente.app, partes, tipo) == (415, 0)
    assert cliente.get(PREFIXO).json()["historico"] is None


def test_issue_543_acima_de_5_mib_a_leitura_para_no_limite(cliente):
    partes = [b"z" * MIB] * 20
    assert pelo_asgi(cliente.app, partes, "text/csv") == (413, 6)
    assert cliente.get(PREFIXO).json()["historico"] is None


def test_issue_543_exatamente_5_mib_e_lido_inteiro(cliente):
    inicio = f"cnpj,resultado,observacoes\n{DA_BASE},ganho,".encode()
    corpo = inicio.ljust(5 * MIB, b"z")
    partes = [corpo[i : i + MIB] for i in range(0, len(corpo), MIB)]
    assert pelo_asgi(cliente.app, partes, "Text/CSV; charset=utf-8") == (201, 5)
    assert cliente.get(PREFIXO).json()["historico"]["aceitos"] == 1


# ------------------------------------------------------------------ privacidade
def test_issue_543_coluna_a_mais_nao_chega_ao_banco_a_resposta_nem_ao_log(
    saida, cliente, caplog
):
    caplog.set_level(logging.DEBUG, logger="sift")
    gravar_icp(saida)
    extras = f"{NOME},{FONE}"
    corpo = csv(
        f"{DA_BASE},,ganho,,,{extras}",
        f"123,,ganho,,,{extras}",
        f",,perdido,,,{extras}",
        f"{DO_CATALOGO},,{MARCA},,,{extras}",
        f"{DO_CATALOGO},,ganho,,{MARCA},{extras}",
        f"{DO_CATALOGO},,ganho,,,{extras},{MARCA}",
        cabecalho="cnpj,site,resultado,oferta,data,nome,telefone",
    )
    respostas = [
        enviar(cliente, corpo=corpo),
        cliente.get(PREFIXO),
        cliente.get(TESTE, params={"versao": 1}),
    ]
    assert [r.status_code for r in respostas] == [201, 200, 200]
    assert respostas[0].json()["historico"]["total"] == 6
    assert respostas[0].json()["historico"]["aceitos"] == 1

    arquivos = [p for p in saida.rglob("*") if p.is_file()]
    no_disco = b"".join(p.read_bytes() for p in arquivos)
    assert DA_BASE.encode() in no_disco  # a referência aceita é guardada
    registros = " ".join(str(r.__dict__) for r in caplog.records)
    assert "requisicao" in registros and "/api/icp/historico" in registros
    saidas = "".join(r.text for r in respostas) + registros
    for valor in (NOME, FONE, "90000-7777", MARCA):
        assert valor.encode() not in no_disco
        assert valor not in saidas
    assert DA_BASE not in saidas


# ------------------------------------------------------------------ exportações
class _Acionavel:
    estado = "actionable"


def _lista_para_exportar(saida):
    """Um Lead acionável numa lista, como em `test_web_exportacoes.py`."""
    banco = Banco(pasta_do_banco(saida))
    alvo = banco.semear(WS, "a", dominio="a.example.com")
    listas = cli.ligar_listas(
        saida,
        qualificacao=lambda arm: (
            lambda ws, alvo, oferta: _Acionavel(),
            lambda ws, alvo: (None, ContatosDoAlvo()),
        ),
    )
    usos = count(1)

    @contextmanager
    def abrir():
        lido = Banco(pasta_do_banco(saida), f"rota-{next(usos)}")
        lido.agora = banco.agora
        try:
            yield lido.exportacoes
        finally:
            lido.arm.fechar()

    banco.listas.criar_lista(WS, LISTA, OFERTA, "Lista sintética")
    banco.listas.incluir_varios(
        WS, LISTA, [(alvo, "geral")], motivo=MotivoDoHistorico.SELECAO
    )
    banco.arm.fechar()
    return listas, ExportacoesDaWeb(listas, abrir)


def _fila_gravada(saida):
    (saida / "md").mkdir(parents=True, exist_ok=True)
    (saida / "md" / "001.md").write_text(
        "# Exemplo\nLigue (11) 5555-0101\n", encoding="utf-8"
    )
    registro = {
        "id": "1",
        "url_bruta": "https://a.example.com/",
        "url_limpa": "https://a.example.com/",
        "status_coleta": "ok",
        "evidencia": {"fonte": "https://a.example.com/", "arquivo": "md/001.md"},
        "coletado_em": "2026-12-01T10:05:00+00:00",
    }
    (saida / "resultado.json").write_text(json.dumps([registro]), encoding="utf-8")


def _exportar(c):
    """CSV da lista, CSV da fila e texto da loja."""
    previa = c.post("/api/exportacoes/previa", json={"list_id": LISTA, "leads": None})
    campos = ("alvo_tipo", "alvo_id", "oferta_id", "assinatura")
    pedido = {
        "list_id": LISTA,
        "finalidade": "prospeccao_comercial",
        "confirmado": True,
        "marcar_entregue": False,
        "leads": [{k: i[k] for k in campos} for i in previa.json()["itens"]],
    }
    gerado = c.post("/api/exportacoes", json=pedido)
    assert gerado.status_code == 200, gerado.text
    fila, loja = c.get("/api/fila/exportar.csv"), c.get("/api/lojas/1/markdown")
    assert (fila.status_code, loja.status_code) == (200, 200)
    return gerado.json()["arquivo"]["conteudo"], fila.text, loja.text


def test_issue_543_nenhuma_exportacao_leva_dado_do_historico(saida):
    listas, exportacoes = _lista_para_exportar(saida)
    _fila_gravada(saida)
    app = montar(
        saida,
        listas=listas,
        exportacoes=exportacoes,
        historico_icp=cli.ligar_historico(saida),
    )
    with TestClient(app) as c:
        antes = _exportar(c)
        r = enviar(
            c,
            f",a.example.com,ganho,{MARCA},2019-03-17",
            f",{MARCA}.example.net,perdido,{MARCA},2019-03-17",
        )
        historico = r.json()["historico"]
        assert historico["aceitos"] == 1  # o domínio do Lead ligou a ele
        assert historico["ofertas"][0]["oferta"] == MARCA
        depois = _exportar(c)
    assert depois == antes
    assert "Padaria Sintética" in depois[0]
    for arquivo in depois:
        assert MARCA not in arquivo
        assert "2019-03-17" not in arquivo and "17/03/2019" not in arquivo


# ------------------------------------------------------------------ `raio-x web`
@pytest.fixture
def servido(saida, tmp_path, monkeypatch):
    """O app que `raio-x web` entrega ao servidor, com a subida do servidor trocada por captura."""
    import uvicorn

    apps = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **_: apps.append(app))
    monkeypatch.delenv("SIFT_CATALOGO_RAIZ", raising=False)
    monkeypatch.setenv("RAIO_X_WEB_DIST", str(tmp_path / "sem-dist"))

    def abrir(*extras):
        assert cli.main(["web", "--saida", str(saida), *extras]) == 0
        return TestClient(apps[-1])

    return abrir


def test_issue_543_raio_x_web_liga_o_historico_ao_banco_da_saida(
    saida, raiz, servido, monkeypatch
):
    with servido("--catalogo", str(raiz)) as c:
        gravar_icp(saida)
        antes = c.get(PREFIXO).json()
        assert (antes["historico"], antes["catalogo_ligado"]) == (None, True)
        assert antes["ia_configurada"] is False
        oferta = Portfolio(saida).listar()[0]["nome"]  # as ofertas vêm do Portfólio
        linhas = (f"{DA_BASE},,ganho,{oferta},", f"{DO_CATALOGO},,perdido,,")
        assert enviar(c, *linhas).json()["historico"]["aceitos"] == 2
        teste = c.get(TESTE, params={"versao": 1})
        assert teste.status_code == 200 and teste.json()["versao_catalogo"]
        da_oferta = c.get(TESTE, params={"versao": 1, "oferta": oferta}).json()
        assert da_oferta["motivo_sem_ranking"] == "sem_ranking"
        monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-falsa-sintetica")
        depois = c.get(PREFIXO)
        assert depois.json()["ia_configurada"] is True
        assert "chave-falsa" not in depois.text
        # Só a Anthropic serve à proposta: outro provedor pronto não conta.
        ConfigIA(saida).atualizar(provedor_ativo="openai")
        monkeypatch.setenv("OPENAI_API_KEY", "chave-falsa-sintetica")
        assert c.get(PREFIXO).json()["ia_configurada"] is False
    # Sem catálogo, os CNPJs que só o catálogo tinha deixam de resolver.
    with servido() as c:
        lido = c.get(PREFIXO).json()
    assert (lido["catalogo_ligado"], lido["historico"]["aceitos"]) == (False, 0)
