"""#530: fila, loja, conteúdo coletado e matriz de fit não entregam contato bloqueado.

Todo teste de ausência mostra antes que o dado está na resposta. Só dado sintético.
"""

import json
from contextlib import contextmanager
from itertools import count
from urllib.parse import urlsplit

import pytest
from exportacao_suporte import WS_A, WS_B, Banco
from fastapi.testclient import TestClient
from test_bloqueio_dominio_do_site import empresa, ler_site, unidade
from test_pipeline import VerificadorFalso, ok
from test_web import _esperar

from raio_x.arquivos import ler_json_resultado
from raio_x.cli import ligar_listas
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas
from raio_x.portfolio import Portfolio
from raio_x.provedores_ia import ConfigIA
from raio_x.web.app import criar_app
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO
from raio_x.web.tarefas import Tarefas

pytestmark = pytest.mark.integracao

SITE_A, SITE_B = "example-a.com.br", "example-b.com.br"
OUTRO_SITE_DE_A = "example-c.com.br"
NUMERO, NUMERO_SO_NO_ZAP = "(11) 5555-0101", "(11) 95555-0404"
OUTRO_NUMERO = "(11) 5555-0202"
TEXTO, COMUM = f"Fale pelo {NUMERO}", "Atende de segunda a sexta"
SEM_CONTATO = {"telefones": [], "emails": []}
ROTAS = ("/api/fila", "/api/lojas/1", "/api/lojas/1/markdown", "/api/fit")


def telefone(numero, e164, zap=None):
    link = None if zap is None else f"https://wa.me/{zap}"
    return {"numero": numero, "e164": e164, "whatsapp": link, "celular": False}


def correio(email):
    return {"email": email, "mailto": f"mailto:{email}"}


FONE_1 = telefone(NUMERO, "551155550101", "551155550101")
FONE_2 = telefone("(11) 5555-0303", "551155550303", "5511955550404")
MAIL_1, MAIL_2 = correio("contato@example.com"), correio("vendas@example.org")
CONTATOS_A = {"telefones": [FONE_1, FONE_2], "emails": [MAIL_1, MAIL_2]}
_SERIE = count(1)


def registro(id_, dominio, contatos=None, **extra):
    return {"id": id_, "url_bruta": f"https://{dominio}/", "contatos": contatos} | extra


def gravar(pasta, registros, paginas=None):
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "resultado.json").write_text(json.dumps(registros), encoding="utf-8")
    for nome, texto in (paginas or {}).items():
        (pasta / nome).write_text(texto, encoding="utf-8")
    return pasta


def celular(numero, e164):
    return telefone(numero, e164, e164) | {"celular": True}


#: Os sites sintéticos do Lote e o que a leitura de contatos tira de cada um.
PAGINAS = {
    SITE_A: f"# Loja A\n\nLigue {NUMERO} ou (11) 5555-0303.\n\n"
    "[Fale no WhatsApp](https://wa.me/5511955550404)\n\n"
    "Escreva para contato@example-correio.com.br ou vendas@example-outro.com.br\n",
    SITE_B: f"# Loja B\n\nLigue {OUTRO_NUMERO}.\n\noi@example-terceiro.com.br\n",
}
FIXO_1 = telefone(NUMERO, "551155550101", "551155550101")
FIXO_2 = telefone("(11) 5555-0303", "551155550303", "551155550303")
ZAP = celular(NUMERO_SO_NO_ZAP, "5511955550404")
EMAIL_1 = correio("contato@example-correio.com.br")
EMAIL_2 = correio("vendas@example-outro.com.br")
LIDOS_A = {"telefones": [FIXO_1, FIXO_2, ZAP], "emails": [EMAIL_1, EMAIL_2]}
LIDOS_B = {
    "telefones": [telefone(OUTRO_NUMERO, "551155550202", "551155550202")],
    "emails": [correio("oi@example-terceiro.com.br")],
}
ESTADOS = ("verificada", "so_coletada")


@contextmanager
def _sites_sinteticos():
    yield lambda url: ok(url, PAGINAS[urlsplit(url).hostname])


@pytest.fixture
def sem_chave_de_ia(monkeypatch):
    """Sem provedor configurado, e a chamada à IA reprova o teste."""

    def chamada(*_a, **_k):
        pytest.fail("Lote sem chave de IA não chama a IA")

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr("raio_x.provedores_ia.load_dotenv", lambda: None)
    monkeypatch.setattr("raio_x.verificacao_evidencia.executar_estruturado", chamada)
    monkeypatch.setattr("raio_x.analise.executar_estruturado", chamada)


def criar_lote(saida, estado):
    """Um Lote ativo pela rota de envio, verificado ou só coletado, com as duas lojas."""
    verificar = VerificadorFalso() if estado == "verificada" else None
    if verificar is None:
        ConfigIA(saida).atualizar(provedor_ativo="openrouter")
    tarefas = Tarefas(saida, fabrica_buscador=_sites_sinteticos, verificar_fn=verificar)
    csv = "url\n" + "".join(f"https://{site}/\n" for site in PAGINAS)
    with TestClient(
        criar_app(saida, dist=saida / "sem-dist", tarefas=tarefas)
    ) as cliente_:
        enviado = cliente_.post(
            "/api/tarefas/lote/upload", files={"arquivo": ("leads.csv", csv.encode())}
        )
        tarefa = _esperar(cliente_, enviado.json()["id"])
    assert tarefa["estado"] == "concluida", tarefa
    pasta = saida / "lotes" / tarefa["lote_id"]
    registros = ler_json_resultado(pasta / "resultado.json")
    # Só a verificada grava os contatos no registro; a outra os lê da página salva.
    gravados = [r.get("contatos") for r in registros]
    assert gravados == ([LIDOS_A, LIDOS_B] if verificar else [None, None])
    return [r["id"] for r in registros]


def cliente(saida, ws=WS_A):
    """O app com o serviço de listas ligado, como o produto o liga."""
    listas = ligar_listas(saida, ws)
    return TestClient(criar_app(saida, dist=saida / "sem-dist", listas=listas))


def bloquear(saida, tipo, valor, ws=WS_A):
    banco = Banco(saida / "banco", f"b{next(_SERIE)}")
    feito = banco.listas.bloquear(
        ws,
        TipoDeBloqueio(tipo),
        valor,
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )
    banco.arm.fechar()
    return feito


def ligar_empresa(saida):
    """A Company de A, com o site dela e mais um lidos pela fila, e uma unidade."""
    banco = Banco(saida / "banco")
    dona = empresa(banco, "emp-a")
    ler_site(banco, dona, SITE_A)
    ler_site(banco, dona, OUTRO_SITE_DE_A)
    unidade(banco, dona)
    banco.arm.fechar()


def loja(cliente_, id_="1"):
    return cliente_.get(f"/api/lojas/{id_}").json()


def pagina(cliente_, id_="1"):
    return cliente_.get(f"/api/lojas/{id_}/markdown").text


# ---------------------------------------------------------------- contatos da loja
@pytest.mark.parametrize("estado", ESTADOS)
@pytest.mark.parametrize(
    "tipo,valor,de_a",
    [
        ("telefone", NUMERO, LIDOS_A | {"telefones": [FIXO_2, ZAP]}),
        ("telefone", NUMERO_SO_NO_ZAP, LIDOS_A | {"telefones": [FIXO_1, FIXO_2]}),
        ("email", EMAIL_1["email"], LIDOS_A | {"emails": [EMAIL_2]}),
        ("dominio", "example-outro.com.br", LIDOS_A | {"emails": [EMAIL_1]}),
        ("dominio", SITE_A, SEM_CONTATO),
        ("dominio", OUTRO_SITE_DE_A, SEM_CONTATO),
        ("company", "emp-a", SEM_CONTATO),
        ("establishment", "loja-1", SEM_CONTATO),
    ],
    ids=[
        "telefone",
        "whatsapp",
        "email",
        "dominio-do-email",
        "dominio-do-site",
        "outro-site-da-empresa",
        "empresa",
        "unidade",
    ],
)
def test_issue_530_loja_tira_so_o_contato_bloqueado(
    tmp_path, sem_chave_de_ia, estado, tipo, valor, de_a
):
    a, b = criar_lote(tmp_path, estado)
    ligar_empresa(tmp_path)
    c = cliente(tmp_path)
    antes = [loja(c, a), loja(c, b)]
    assert [x["contatos"] for x in antes] == [LIDOS_A, LIDOS_B]

    bloquear(tmp_path, tipo, valor)

    assert loja(c, a) == antes[0] | {"contatos": de_a}
    assert loja(c, b) == antes[1]


def test_issue_530_numero_do_link_do_whatsapp_sai_do_campo(tmp_path):
    gravar(tmp_path, [registro("1", SITE_A, CONTATOS_A)])
    c = cliente(tmp_path)
    antes = loja(c)
    assert antes["contatos"] == CONTATOS_A

    bloquear(tmp_path, "telefone", NUMERO_SO_NO_ZAP)

    sem_o_link = {"telefones": [FONE_1, FONE_2 | {"whatsapp": None}]}
    assert loja(c) == antes | {"contatos": CONTATOS_A | sem_o_link}


def test_issue_530_consulta_avulsa_segue_a_mesma_regra(tmp_path):
    texto = f"# Loja\n\n{TEXTO}\n"
    avulso = registro("avulsa-1", SITE_A, CONTATOS_A, evidencia={"arquivo": "p.md"})
    gravar(tmp_path / "consultas" / "avulsa-1", [avulso], {"p.md": texto})
    c = cliente(tmp_path)
    assert loja(c, "avulsa-1")["contatos"] == CONTATOS_A
    assert pagina(c, "avulsa-1") == texto

    bloquear(tmp_path, "telefone", NUMERO)

    assert loja(c, "avulsa-1")["contatos"] == CONTATOS_A | {"telefones": [FONE_2]}
    assert pagina(c, "avulsa-1") == TEXTO_BLOQUEADO


def test_issue_530_contato_lido_da_pagina_tambem_sai(tmp_path):
    loja_sem_contato_gravado = registro("1", SITE_A, evidencia={"arquivo": "1.md"})
    gravar(tmp_path, [loja_sem_contato_gravado], {"1.md": f"{TEXTO}\n"})
    c = cliente(tmp_path)
    assert [t["numero"] for t in loja(c)["contatos"]["telefones"]] == [NUMERO]

    bloquear(tmp_path, "telefone", NUMERO)

    assert loja(c)["contatos"] == SEM_CONTATO


@pytest.mark.parametrize("estado", ESTADOS)
def test_issue_530_fila_sai_sem_contato(tmp_path, sem_chave_de_ia, estado):
    ids = criar_lote(tmp_path, estado)
    sem_listas = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist"))
    for c in (cliente(tmp_path), sem_listas):
        assert [loja(c, n)["contatos"] for n in ids] == [LIDOS_A, LIDOS_B]

        fila = c.get("/api/fila").json()["lojas"]

        assert {(x["id"], x["contatos"]) for x in fila} == {(n, None) for n in ids}


# ---------------------------------------------------------------- texto livre
def _dimensao(**avaliacao):
    return {"verificacao": {"dimensoes": {"comercial": avaliacao}}}


def _analise(**analise):
    return {"analise": analise}


def _nota(campo, texto):
    return {"fit": [{campo: texto}]}


#: campo da regra -> (como o registro o grava, como a resposta o mostra)
CAMPOS = {
    "motivo_status": (
        lambda t: {"status_coleta": "aguardando_revisao", "pendencia": t},
        lambda x: x["motivo_status"],
    ),
    "motivo_da_dimensao": (
        lambda t: _dimensao(motivo=t),
        lambda x: x["dimensoes"]["comercial"]["motivo"],
    ),
    "trecho": (
        lambda t: _dimensao(evidencias=[{"trecho": t}]),
        lambda x: x["dimensoes"]["comercial"]["evidencias"][0]["trecho"],
    ),
    "trecho_original": (
        lambda t: _dimensao(evidencias=[{"trecho": t}]),
        lambda x: x["dimensoes"]["comercial"]["evidencias"][0]["trecho_original"],
    ),
    "alerta": (
        lambda t: {"guardrail_motivos": t},
        lambda x: x["alertas"][0]["texto"],
    ),
    "trecho_do_alerta": (
        lambda t: {"guardrails_crawl": {"injecao_detectada": [t]}},
        lambda x: x["alertas"][0]["trecho"],
    ),
    "pendencia": (
        lambda t: {"pendencias": [{"dimensao": "cs", "motivo": t}]},
        lambda x: x["pendencias"][0]["motivo"],
    ),
    "potencial_justificativa": (
        lambda t: _analise(potencial={"nota": 40, "justificativa": t}),
        lambda x: x["potencial_justificativa"],
    ),
    "segmento_porte_justificativa": (
        lambda t: _analise(segmento_porte={"justificativa": t}),
        lambda x: x["segmento_porte_justificativa"],
    ),
    "segmento_porte_trecho": (
        lambda t: _analise(segmento_porte={"trecho": t}),
        lambda x: x["segmento_porte_trecho"],
    ),
    "fit_criterio": (
        lambda t: _nota("criterio_alcancado", t),
        lambda x: x["fit"][0]["criterio_alcancado"],
    ),
    "fit_por_que": (
        lambda t: _nota("por_que", t),
        lambda x: x["fit"][0]["por_que"],
    ),
    "fit_por_que_nao": (
        lambda t: _nota("por_que_nao", t),
        lambda x: x["fit"][0]["por_que_nao"],
    ),
    "fit_o_que_falta": (
        lambda t: _nota("o_que_falta", t),
        lambda x: x["fit"][0]["o_que_falta"],
    ),
    "fit_evidencia": (
        lambda t: _nota("evidencias", [{"trecho": t, "fonte": "planilha"}]),
        lambda x: x["fit"][0]["evidencias"][0]["trecho"],
    ),
}


@pytest.mark.parametrize("campo", CAMPOS)
def test_issue_530_texto_com_contato_bloqueado_sai_oculto(tmp_path, campo):
    gravado, mostrado = CAMPOS[campo]
    produto = Portfolio(tmp_path).produtos_ativos()[0]["nome"]
    lojas = []
    for id_, site, texto in (("1", SITE_A, TEXTO), ("2", SITE_B, COMUM)):
        extra = gravado(texto)
        for nota in extra.get("fit", []):
            nota["produto"] = produto
        lojas.append(registro(id_, site, **extra))
    gravar(tmp_path, lojas)
    c = cliente(tmp_path)

    def lidos():
        fila = {x["id"]: mostrado(x) for x in c.get("/api/fila").json()["lojas"]}
        vistos = {"fila": fila, "loja": {n: mostrado(loja(c, n)) for n in "12"}}
        if campo.startswith("fit_"):
            linhas = c.get("/api/fit").json()["linhas"]
            vistos["matriz"] = {
                x["id"]: mostrado({"fit": [x["celulas"][produto]]}) for x in linhas
            }
        return vistos

    antes = lidos()
    assert all(v == {"1": TEXTO, "2": COMUM} for v in antes.values())

    bloquear(tmp_path, "telefone", NUMERO)

    esperado = {"1": TEXTO_BLOQUEADO, "2": COMUM}
    assert lidos() == dict.fromkeys(antes, esperado)


def test_issue_530_loja_bloqueada_esconde_qualquer_contato_no_texto(tmp_path):
    cita_o_site = f"Veja https://{SITE_A}/contato"
    pendencias = [
        {"dimensao": "cs", "motivo": f"Ligar no {OUTRO_NUMERO}"},
        {"dimensao": "suporte", "motivo": COMUM},
    ]
    a = registro("1", SITE_A, pendencias=pendencias) | _dimensao(
        aprovada=True,
        motivo=f"Página {SITE_A} instável",
        evidencias=[{"trecho": cita_o_site}],
    )
    gravar(tmp_path, [a, registro("2", SITE_B, pendencias=pendencias)])
    c = cliente(tmp_path)
    antes = [loja(c, "1"), loja(c, "2")]
    assert antes[0]["pendencias"] == pendencias

    bloquear(tmp_path, "dominio", SITE_A)

    depois = loja(c, "1")
    assert depois["pendencias"] == [
        {"dimensao": "cs", "motivo": TEXTO_BLOQUEADO},
        {"dimensao": "suporte", "motivo": COMUM},
    ]
    comercial = depois["dimensoes"]["comercial"]
    assert comercial["motivo"] == TEXTO_BLOQUEADO
    # O trecho cita o próprio site, e o endereço continua identificando o registro.
    assert comercial["evidencias"][0]["trecho"] == cita_o_site
    assert (depois["url_bruta"], depois["dominio"]) == (f"https://{SITE_A}/", SITE_A)
    assert loja(c, "2") == antes[1]


# ---------------------------------------------------------------- conteúdo coletado
def _lojas_com_pagina(*paginas, site=SITE_A):
    return [
        registro(str(n), site, evidencia={"arquivo": f"{n}.md"})
        for n in range(1, len(paginas) + 1)
    ], {f"{n}.md": texto for n, texto in enumerate(paginas, 1)}


def test_issue_530_pagina_com_contato_bloqueado_sai_trocada(tmp_path):
    com, sem = f"# Loja A\n\n{TEXTO}\n", f"# Loja B\n\nLigue {OUTRO_NUMERO}\n"
    gravar(tmp_path, *_lojas_com_pagina(com, sem))
    c = cliente(tmp_path)
    assert [pagina(c, "1"), pagina(c, "2")] == [com, sem]

    bloquear(tmp_path, "telefone", NUMERO)

    assert [pagina(c, "1"), pagina(c, "2")] == [TEXTO_BLOQUEADO, sem]


def test_issue_530_pagina_de_loja_bloqueada(tmp_path):
    so_o_site = f"# Loja\n\nVeja https://{SITE_A}/contato\n"
    com_telefone = f"# Loja\n\nLigue {OUTRO_NUMERO}\n"
    gravar(tmp_path, *_lojas_com_pagina(so_o_site, com_telefone))
    c = cliente(tmp_path)
    assert [pagina(c, "1"), pagina(c, "2")] == [so_o_site, com_telefone]

    bloquear(tmp_path, "dominio", SITE_A)

    assert [pagina(c, "1"), pagina(c, "2")] == [so_o_site, TEXTO_BLOQUEADO]


#: No segundo caso, o número começa antes do limite da página e termina depois.
@pytest.mark.parametrize("antes_do_contato", [100_000, 299_984])
def test_issue_530_pagina_longa_e_conferida_ate_o_fim_do_que_sai(
    tmp_path, antes_do_contato
):
    longa = "x " * (antes_do_contato // 2) + f"{TEXTO} " + "y " * 1_000
    gravar(tmp_path, *_lojas_com_pagina(longa))
    c = cliente(tmp_path)
    assert pagina(c) == longa[:300_000]

    bloquear(tmp_path, "telefone", NUMERO)

    assert pagina(c) == TEXTO_BLOQUEADO


@pytest.mark.parametrize("contato", [NUMERO, "contato@example.com"])
def test_issue_530_contato_em_qualquer_ponto_da_pagina_e_achado(tmp_path, contato):
    """A página é conferida em pedaços: nenhuma emenda pode partir o contato."""
    paginas = [
        "a," * (p // 2) + f",{contato}," + "b," * 500 for p in range(600, 2100, 23)
    ]
    gravar(tmp_path, *_lojas_com_pagina(*paginas))
    c = cliente(tmp_path)
    tipo = "email" if "@" in contato else "telefone"
    assert contato in pagina(c, "1")

    bloquear(tmp_path, tipo, contato)

    ids = range(1, len(paginas) + 1)
    assert {pagina(c, str(n)) for n in ids} == {TEXTO_BLOQUEADO}


# ---------------------------------------------------------------- limites
def test_issue_530_contato_ilegivel_nao_vale_como_livre(tmp_path):
    ilegiveis = {"telefones": [telefone("12", "12")], "emails": [correio("sem-arroba")]}
    gravar(tmp_path, [registro("1", SITE_A, ilegiveis)])
    c = cliente(tmp_path)
    assert loja(c)["contatos"] == ilegiveis

    bloquear(tmp_path, "email", "outro@example.org")

    assert loja(c)["contatos"] == SEM_CONTATO


def test_issue_530_bloqueio_desfeito_devolve_o_contato(tmp_path):
    # O ilegível só fica oculto enquanto há bloqueio ativo: ele também tem de voltar.
    contatos = {
        "telefones": [*CONTATOS_A["telefones"], telefone("12", "12")],
        "emails": [*CONTATOS_A["emails"], correio("sem-arroba")],
    }
    gravar(tmp_path, [registro("1", SITE_A, contatos)])
    c = cliente(tmp_path)
    antes = loja(c)
    assert antes["contatos"] == contatos
    bloqueio = bloquear(tmp_path, "dominio", SITE_A)
    assert loja(c)["contatos"] == SEM_CONTATO

    banco = Banco(tmp_path / "banco", "desfaz")
    banco.listas.desfazer(WS_A, bloqueio.bloqueio_id, autor="Pessoa")
    banco.arm.fechar()

    assert loja(c) == antes


def test_issue_530_bloqueio_de_outro_workspace_nao_esconde(tmp_path):
    pendencias = [{"dimensao": "cs", "motivo": TEXTO}]
    a = registro(
        "1", SITE_A, CONTATOS_A, pendencias=pendencias, evidencia={"arquivo": "1.md"}
    )
    gravar(tmp_path, [a], {"1.md": TEXTO})
    c = cliente(tmp_path, WS_A)
    antes = [c.get(rota).text for rota in ROTAS]

    bloquear(tmp_path, "telefone", NUMERO, ws=WS_B)
    bloquear(tmp_path, "dominio", SITE_A, ws=WS_B)

    assert [c.get(rota).text for rota in ROTAS] == antes


def _com_contato_em_toda_rota(pasta):
    a = registro("1", SITE_A, CONTATOS_A, evidencia={"arquivo": "1.md"})
    a["pendencias"] = [{"dimensao": "cs", "motivo": TEXTO}]
    a["fit"] = [{"produto": "Oferta fora do portfólio", "por_que": TEXTO}]
    a["fit"].append(
        {"produto": Portfolio(pasta).produtos_ativos()[0]["nome"], "por_que": TEXTO}
    )
    gravar(pasta, [a], {"1.md": TEXTO})


@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize(
    "erro,status,codigo",
    [
        (BancoOcupado("detalhe interno"), 503, "banco_ocupado"),
        (ErroPersistencia("detalhe interno"), 500, "leitura_falhou"),
    ],
    ids=["ocupado", "falhou"],
)
def test_issue_530_falha_na_leitura_dos_bloqueios_nao_entrega_o_contato(
    tmp_path, monkeypatch, rota, erro, status, codigo
):
    _com_contato_em_toda_rota(tmp_path)
    c = cliente(tmp_path)
    assert NUMERO in c.get(rota).text

    def falha(*_a, **_k):
        raise erro

    monkeypatch.setattr(ListasGravadas, "historico_de_bloqueios", falha)
    resposta = c.get(rota)

    assert (resposta.status_code, resposta.json()["detail"]["codigo"]) == (
        status,
        codigo,
    )
    assert NUMERO not in resposta.text and "detalhe interno" not in resposta.text
    declaradas = c.app.openapi()["paths"][rota.replace("/1", "/{id_}")]["get"]
    assert str(status) in declaradas["responses"]


def test_issue_530_banco_que_nao_abre_nao_entrega_o_contato(tmp_path):
    _com_contato_em_toda_rota(tmp_path)
    (tmp_path / "banco").write_text("no lugar da pasta", encoding="utf-8")
    c = cliente(tmp_path)

    for rota in ROTAS:
        resposta = c.get(rota)

        assert resposta.status_code == 500, rota
        assert resposta.json()["detail"]["codigo"] == "leitura_falhou"
        assert NUMERO not in resposta.text


# ---------------------------------------------------------------- sem base, custo, o que não muda
def test_issue_530_sem_o_servico_de_listas_as_rotas_respondem_como_antes(tmp_path):
    _com_contato_em_toda_rota(tmp_path)
    bloquear(tmp_path, "telefone", NUMERO)
    c = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist"))

    assert loja(c)["contatos"] == CONTATOS_A
    assert loja(c)["pendencias"][0]["motivo"] == TEXTO
    assert pagina(c) == TEXTO
    na_fila = c.get("/api/fila").json()["lojas"][0]
    assert (na_fila["contatos"], na_fila["pendencias"][0]["motivo"]) == (None, TEXTO)
    assert TEXTO in c.get("/api/fit").text


@pytest.mark.parametrize("rota", ROTAS)
def test_issue_530_uma_leitura_de_bloqueios_por_pedido(tmp_path, monkeypatch, rota):
    ligar_empresa(tmp_path)
    bloquear(tmp_path, "company", "emp-a")
    bloquear(tmp_path, "establishment", "loja-1")
    bloquear(tmp_path, "telefone", NUMERO)
    leituras, consultas = [], []
    ler, abrir = ListasGravadas.historico_de_bloqueios, ArmazenamentoSqlite.abrir

    def contada(self, ws):
        leituras.append(ws)
        return ler(self, ws)

    def rastreada(*args, **kwargs):
        armazenamento = abrir(*args, **kwargs)
        armazenamento.tx.set_trace_callback(consultas.append)
        return armazenamento

    monkeypatch.setattr(ListasGravadas, "historico_de_bloqueios", contada)
    monkeypatch.setattr(ArmazenamentoSqlite, "abrir", rastreada)

    def medir(quantas):
        lojas = [
            registro(str(n), SITE_A, CONTATOS_A, evidencia={"arquivo": "p.md"})
            for n in range(1, quantas + 1)
        ]
        gravar(tmp_path, lojas, {"p.md": TEXTO})
        c = cliente(tmp_path)
        leituras.clear()
        consultas.clear()
        resposta = c.get(rota)
        assert resposta.status_code == 200
        if rota == "/api/fila":
            assert len(resposta.json()["lojas"]) == quantas
        return len(leituras), len(consultas)

    uma, cinquenta = medir(1), medir(50)

    assert uma == cinquenta
    assert uma[0] == 1 and uma[1] > 1


def test_issue_530_resumo_posicoes_e_csv_nao_mudam(tmp_path):
    def liberada(n, site):
        return registro(
            n,
            site,
            CONTATOS_A,
            liberacao={"liberadas": ["comercial"]},
            guardrail_motivos=TEXTO,
        ) | _dimensao(aprovada=True, motivo=TEXTO)

    gravar(tmp_path, [liberada("1", SITE_A), liberada("2", SITE_B)])
    c = cliente(tmp_path)
    antes, csv = c.get("/api/fila").json(), c.get("/api/fila/exportar.csv").content

    bloquear(tmp_path, "telefone", NUMERO)

    depois = c.get("/api/fila").json()
    assert depois["resumo"] == antes["resumo"] and depois["resumo"]["com_alerta"] == 2
    posicoes = [(x["id"], x["posicao"], x["status"]) for x in depois["lojas"]]
    assert posicoes == [("1", 1, "liberada"), ("2", 2, "liberada")]
    assert [x["alertas"][0]["texto"] for x in depois["lojas"]] == [TEXTO_BLOQUEADO] * 2
    assert c.get("/api/fila/exportar.csv").content == csv
    assert loja(c, "2")["posicao"] == 2
