"""#489: em provedor compartilhado, o bloqueio vale pela empresa e pela página dela.

O agregador e o construtor de site são domínios reservados postos no lugar dos reais. Só dado
sintético.
"""

import json
from datetime import UTC, datetime

import pytest
from exportacao_suporte import OFERTA, WS_A, WS_B, Banco
from test_bloqueio_dominio_do_site import baixar, bloquear, empresa, ler_site, unidade

from raio_x import coleta
from raio_x.empresas import Alvo
from raio_x.exportar import Exportacoes, Unidade, aplicar_bloqueios, fila
from raio_x.listas.bloqueio import Bloqueio, MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.lista import MotivoDoHistorico
from raio_x.listas.servico import ListasGravadas
from raio_x.migracao_beta import WORKSPACE_BETA, migrar
from raio_x.site import extracao

pytestmark = pytest.mark.integracao

SOCIAL, AGREGADOR, CONSTRUTOR = "instagram.com", "example.net", "example.org"
PAGINAS = {
    "rede": (f"https://{SOCIAL}/loja-a", f"https://{SOCIAL}/loja-b"),
    "agregador": (f"https://{AGREGADOR}/loja-a", f"https://{AGREGADOR}/loja-b"),
    "construtor": (f"https://loja-a.{CONSTRUTOR}/", f"https://loja-b.{CONSTRUTOR}/"),
}
CLIENTE = f"loja-a.{CONSTRUTOR}"
EMAILS = ("um@cliente-um.test", "dois@cliente-dois.test")


@pytest.fixture(autouse=True)
def provedores(monkeypatch):
    monkeypatch.setattr(extracao, "_AGREGADORES", (AGREGADOR,))
    monkeypatch.setattr(coleta, "CONSTRUTORES_DE_SITE", {CONSTRUTOR})
    monkeypatch.setitem(fila._FORMAS, AGREGADOR, ((),))


def _loja(n, url, email):
    return {
        "id": str(n),
        "url_bruta": url,
        "url_limpa": url,
        "status_coleta": "ok",
        "status": "coletada",
        "decisao_guardrail": "LIBERADA",
        "evidencia": {"fonte": url, "arquivo": f"{n}.md"},
        "coletado_em": "2026-12-01T10:05:00+00:00",
        "contatos": {"telefones": [], "emails": [{"email": email}]},
    }


def _saida(tmp_path, urls):
    pasta = tmp_path / "saida"
    pasta.mkdir()
    lojas = []
    for n, (url, email) in enumerate(zip(urls, EMAILS, strict=True), 1):
        lojas.append(_loja(n, url, email))
        (pasta / f"{n}.md").write_text("# Loja sintética\n", encoding="utf-8")
    (pasta / "resultado.json").write_text(json.dumps(lojas), encoding="utf-8")
    return pasta


def _preparar(tmp_path, urls, origem):
    """Duas empresas, uma por endereço. Devolve a pasta, o Workspace e os alvos."""
    saida = _saida(tmp_path, urls)
    if origem == "migrada":
        migrar(saida, backup=tmp_path / "antes.tar.gz")
        banco = Banco(saida / "banco")
        donas = dict(
            banco.arm.tx.execute("SELECT id_legado, company_id FROM migracao_lead")
        )
        alvos = [Alvo("company", donas[n]) for n in ("1", "2")]
        ws = WORKSPACE_BETA
    else:
        banco, ws = Banco(saida / "banco"), WS_A
        alvos = [empresa(banco, "emp-a"), empresa(banco, "emp-b")]
        for alvo, url in zip(alvos, urls, strict=True):
            ler_site(banco, alvo, _recurso(url), pagina=url)
    banco.arm.fechar()
    return saida, ws, alvos


def _recurso(url):
    """O domínio gravado é o registrável: no construtor, sem o subdomínio do cliente."""
    host = url.split("/")[2]
    return CONSTRUTOR if host.endswith(f".{CONSTRUTOR}") else host


@pytest.mark.parametrize("origem", ["migrada", "lida"])
@pytest.mark.parametrize("tipo", PAGINAS)
@pytest.mark.parametrize("qual", [0, 1], ids=["bloqueia-a", "bloqueia-b"])
def test_issue_489_bloquear_uma_empresa_tira_so_o_contato_dela(
    tmp_path, origem, tipo, qual
):
    saida, ws, alvos = _preparar(tmp_path, PAGINAS[tipo], origem)
    bloquear(saida, alvos[qual], ws)

    resposta = baixar(saida, ws)

    assert EMAILS[qual] not in resposta.text
    assert EMAILS[1 - qual] in resposta.text
    assert resposta.headers["X-Sift-Contatos-Bloqueados"] == "1"


def test_issue_489_bloqueio_da_unidade_vale_pela_pagina_da_empresa(tmp_path):
    saida, ws, (a, _) = _preparar(tmp_path, PAGINAS["rede"], "lida")
    banco = Banco(saida / "banco")
    loja = unidade(banco, a)
    banco.arm.fechar()
    bloquear(saida, loja, ws)

    resposta = baixar(saida, ws)

    assert EMAILS[0] not in resposta.text and EMAILS[1] in resposta.text


@pytest.mark.parametrize("origem", ["migrada", "lida"])
def test_issue_489_bloqueio_explicito_do_provedor_tira_todas_as_linhas_dele(
    tmp_path, origem
):
    saida, ws, _ = _preparar(tmp_path, PAGINAS["rede"], origem)
    banco = Banco(saida / "banco")
    banco.listas.bloquear(
        ws, TipoDeBloqueio.DOMINIO, SOCIAL, MotivoDoBloqueio.RECLAMACAO, autor="P"
    )
    banco.arm.fechar()

    resposta = baixar(saida, ws)

    assert not [e for e in EMAILS if e in resposta.text]


def test_issue_489_bloqueio_de_outro_workspace_nao_tira_nada(tmp_path):
    saida, ws, (a, _) = _preparar(tmp_path, PAGINAS["rede"], "lida")
    banco = Banco(saida / "banco")
    empresa(banco, a.id, WS_B)
    ler_site(banco, a, SOCIAL, ws=WS_B, pagina=PAGINAS["rede"][1])
    banco.arm.fechar()
    bloquear(saida, a, WS_B)

    resposta = baixar(saida, ws)

    assert all(e in resposta.text for e in EMAILS)


@pytest.mark.parametrize("origem", ["site lido", "recurso"])
def test_issue_489_paginas_de_outro_workspace_nao_entram(tmp_path, origem):
    banco = Banco(tmp_path)
    for ws, pagina in ((WS_A, PAGINAS["rede"][0]), (WS_B, PAGINAS["rede"][1])):
        if origem == "recurso":
            banco.semear(ws, dominio=SOCIAL, pagina=pagina)
            id_ = banco.alvo(ws).id
        else:
            ler_site(banco, empresa(banco, "emp-a", ws), SOCIAL, ws=ws, pagina=pagina)
            id_ = "emp-a"
        if ws == WS_A:
            meu = id_

    achadas = banco.arm.empresas.paginas_para_bloqueio(WS_A, [meu])

    assert list(achadas) == [meu]
    assert {(d, e) for d, e, _ in achadas[meu]} == {(SOCIAL, PAGINAS["rede"][0])}


def test_issue_489_csv_lista_previa_e_entrega_concordam(tmp_path):
    saida = _saida(tmp_path, PAGINAS["rede"])
    banco = Banco(saida / "banco")
    alvos = [
        banco.semear(
            WS_A,
            nome,
            dominio=SOCIAL,
            pagina=pagina,
            valores={"email": email, "telefone": telefone},
        )
        for nome, pagina, email, telefone in zip(
            ("uma", "outra"),
            PAGINAS["rede"],
            EMAILS,
            ("(11) 5555-0101", "(11) 5555-0202"),
            strict=True,
        )
    ]
    for alvo in alvos:
        banco.qualificar(WS_A, alvo)
    banco.listas.criar_lista(WS_A, "lista", OFERTA, "Lista")
    banco.listas.incluir_varios(
        WS_A,
        "lista",
        [(a, "geral") for a in alvos],
        motivo=MotivoDoHistorico.SELECAO,
    )
    banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.COMPANY,
        alvos[0].id,
        MotivoDoBloqueio.RECLAMACAO,
        autor="P",
    )
    unidades = [Unidade(a, OFERTA) for a in alvos]

    # A porta de contatos do suporte é vazia; a lista lê os contatos gravados, como na web.
    listas = ListasGravadas(banco.arm.listas, vigente=banco.qualificacoes.vigente)
    lista = listas.pesquisa(WS_A, "lista", limite=10)
    previa = banco.exportacoes.previa(WS_A, unidades)
    entrega = banco.gerar(*unidades)
    banco.arm.fechar()
    csv = baixar(saida).text

    assert {m.vinculo.chave.alvo: m.motivo_do_bloqueio for m in lista.itens}[
        alvos[1]
    ] is None
    assert [m.motivo_do_bloqueio is not None for m in lista.itens].count(True) == 1
    assert [m.motivo and m.motivo.value for m in previa.membros] == ["bloqueado", None]
    assert EMAILS[0] not in entrega.arquivo and EMAILS[1] in entrega.arquivo
    assert EMAILS[0] not in csv and EMAILS[1] in csv


# ------------------------------------------------------------------ a regra da página
def _sai(url, paginas, *, dominio=SOCIAL, email="x@cliente.test", url_final=None):
    loja = {
        "dominio": dominio,
        "url_bruta": url,
        "url_final": url_final,
        "contatos": {"telefones": [], "emails": [{"email": email}]},
    }
    (limpa,), _ = aplicar_bloqueios([loja], [], WS_A, paginas)
    return bool(limpa["contatos"]["emails"])


@pytest.mark.parametrize(
    "url",
    [
        "https://instagram.com/loja-a",
        "instagram.com/loja-a",
        "http://WWW.Instagram.COM/Loja-A",
        "https://m.instagram.com/loja-a",
        "https://instagram.com./loja-a/",
        "https://instagram.com//loja-a",
        "https://instagram.com/loja-a?igshid=1",
        "https://instagram.com/loja-a#contato",
        "https://instagram.com/loja%2Da",
        "https://instagram.com/@loja-a",
        "https://instagram.com/loja-a/reels",
        "https://usuario@instagram.com:443/loja-a",
    ],
)
def test_issue_489_a_pagina_bloqueada_escrita_de_outra_forma_nao_sai(url):
    assert not _sai(url, {SOCIAL: {"loja-a"}})


@pytest.mark.parametrize(
    "url",
    [
        "https://instagram.com/",
        "instagram.com",
        "https://instagram.com/p/AbC",
        "https://instagram.com/accounts/login",
        "https://instagram.com/profile.php?id=1",
        "https://instagram.com/loja-b/../loja-a",
        "https://ajuda.instagram.com/loja-b",
        "https://[instagram.com/loja-b",
        "",
    ],
)
def test_issue_489_na_duvida_sobre_a_pagina_bloqueia(url):
    assert not _sai(url, {SOCIAL: {"loja-a"}})


def test_issue_489_a_linha_so_sai_se_os_dois_enderecos_forem_de_outra_pagina():
    paginas = {SOCIAL: {"loja-a"}}
    a, b = PAGINAS["rede"]

    assert _sai(b, paginas, url_final=b)
    assert _sai(a, {}, url_final=b)
    assert not _sai(a, paginas, url_final=b)
    assert not _sai(b, paginas, url_final=a)
    assert not _sai(b, paginas, url_final=f"https://{SOCIAL}/")
    assert _sai(b, paginas, url_final="https://example.com/")
    assert _sai("https://example.com/", paginas, dominio="example.com")
    assert not _sai(b, paginas, url_final="https://[ilegivel")


@pytest.mark.parametrize(
    ("url", "sai"),
    [
        (f"https://loja-a.{CONSTRUTOR}/produtos?x=1", False),
        (f"HTTPS://Loja-A.{CONSTRUTOR.upper()}/", False),
        (f"https://www.{CLIENTE}", False),
        (f"loja-a.{CONSTRUTOR}", False),
        (f"https://{CONSTRUTOR}/loja-b", False),
        (f"https://blog.{CONSTRUTOR}/", False),
        (f"https://loja-b.{CONSTRUTOR}/", True),
    ],
)
def test_issue_489_no_construtor_a_pagina_e_o_host(url, sai):
    paginas = {CONSTRUTOR: {f"loja-a.{CONSTRUTOR}"}}

    assert _sai(url, paginas, dominio=CONSTRUTOR) is sai


@pytest.mark.parametrize(
    ("email", "sai"),
    [
        (f"a@loja-a.{CONSTRUTOR}", False),
        (f"a@x.loja-a.{CONSTRUTOR}", False),
        (f"a@{CONSTRUTOR}", False),
        (f"a@loja-b.{CONSTRUTOR}", True),
        ("a@proprio.test", True),
    ],
)
def test_issue_489_email_no_dominio_do_provedor(email, sai):
    paginas = {CONSTRUTOR: {f"loja-a.{CONSTRUTOR}"}}

    assert (
        _sai("https://example.com/", paginas, dominio="example.com", email=email) is sai
    )


def test_issue_489_email_no_provedor_de_caminho_continua_fora():
    assert not _sai(
        "https://example.com/",
        {SOCIAL: {"loja-a"}},
        dominio="example.com",
        email=f"a@loja.{SOCIAL}",
    )


def test_issue_489_texto_com_email_da_pagina_bloqueada_sai_vazio():
    loja = {"dominio": "proprio.test", "motivo_status": f"a@loja-a.{CONSTRUTOR}"}
    paginas = {CONSTRUTOR: {f"loja-a.{CONSTRUTOR}"}}

    (limpa,), fora = aplicar_bloqueios([loja], [], WS_A, paginas)

    assert (limpa["motivo_status"], fora) == ("", 1)


def _separar(dominios, enderecos):
    enderecos = [(*e, False)[:3] for e in enderecos]
    return fila.separar_por_pagina(dominios, enderecos, Exportacoes.de_plataforma)


@pytest.mark.parametrize(
    "paginas",
    [
        [],
        [None],
        [f"https://{SOCIAL}/"],
        [f"https://{SOCIAL}/p/AbC"],
        ["https://outro.test/loja-a"],
        [f"https://{SOCIAL}/loja-a", f"https://{SOCIAL}/p/AbC"],
        [f"https://{SOCIAL}/loja-a", None],
    ],
)
def test_issue_489_provedor_sem_pagina_certa_vale_inteiro(paginas):
    assert _separar([SOCIAL], [(SOCIAL, p) for p in paginas]) == ((SOCIAL,), {})


def test_issue_489_provedor_sem_formato_conhecido_vale_inteiro(monkeypatch):
    monkeypatch.delitem(fila._FORMAS, AGREGADOR)

    assert _separar([AGREGADOR], [(AGREGADOR, f"https://{AGREGADOR}/loja-a")]) == (
        (AGREGADOR,),
        {},
    )


def test_issue_489_dominio_proprio_vale_inteiro_e_o_provedor_pela_pagina():
    enderecos = [
        ("proprio.test", "https://proprio.test/x"),
        (SOCIAL, PAGINAS["rede"][0]),
    ]

    assert _separar(["proprio.test", SOCIAL], enderecos) == (
        ("proprio.test",),
        {SOCIAL: {"loja-a"}},
    )


def test_issue_489_site_de_terceiro_sem_identificacao_vale_so_sem_identificacao():
    lido = (SOCIAL, f"https://{SOCIAL}/p/AbC", True)

    assert _separar([], [lido]) == ((), {SOCIAL: set()})


def test_issue_489_bloqueio_explicito_vale_mais_que_a_pagina():
    bloqueio = Bloqueio(
        WS_A,
        "b-1",
        TipoDeBloqueio.DOMINIO,
        SOCIAL,
        MotivoDoBloqueio.RECLAMACAO,
        datetime(2026, 12, 1, tzinfo=UTC),
    )
    loja = {
        "url_bruta": PAGINAS["rede"][1],
        "dominio": SOCIAL,
        "contatos": {"emails": [{"email": EMAILS[1]}]},
    }

    (limpa,), _ = aplicar_bloqueios([loja], [bloqueio], WS_A, {SOCIAL: {"loja-a"}})

    assert limpa["contatos"]["emails"] == []


@pytest.mark.parametrize(
    ("provedor", "caminho", "nome"),
    [
        ("facebook", "pages/Loja-A/123", None),
        ("facebook", "loja-a", "loja-a"),
        ("facebook", "profile.php", None),
        ("facebook", "groups/loja-a", None),
        ("shopee", "loja-a", "loja-a"),
        ("shopee", "Produto-i.123.456", None),
        ("mercadolivre", "loja/loja-a", "loja-a"),
        ("mercadolivre", "produto-qualquer", None),
        ("amazon", "shops/loja-a", "loja-a"),
        ("olx", "perfil/loja-a", "loja-a"),
        ("google", "maps/place/Loja-A/@1.5,2.5,17z/data=x", "loja-a"),
        ("google", "maps", None),
        ("instagram", "explore", None),
    ],
)
def test_issue_489_formato_da_pagina_por_provedor(monkeypatch, provedor, caminho, nome):
    """O formato de cada provedor da tabela, posto num domínio reservado."""
    formato = next(f for h, f in fila._FORMAS.items() if h.startswith(f"{provedor}."))
    monkeypatch.setitem(fila._FORMAS, AGREGADOR, formato)
    url = f"https://pt-br.{AGREGADOR}/{caminho}"

    assert fila.pagina_do_provedor(url, AGREGADOR) == nome


SEM_PERFIL = {
    "rede-raiz": (f"https://{SOCIAL}/", PAGINAS["rede"][1]),
    "rede-php": (f"https://{SOCIAL}/profile.php?id=1", PAGINAS["rede"][1]),
    "agregador-raiz": (f"https://{AGREGADOR}/", PAGINAS["agregador"][1]),
    "construtor-raiz": (f"https://{CONSTRUTOR}/", PAGINAS["construtor"][1]),
}


@pytest.mark.parametrize("forma", SEM_PERFIL)
def test_issue_489_lida_sem_identificacao_nao_sai_e_a_identificada_fica(
    tmp_path, forma
):
    saida, ws, (a, _) = _preparar(tmp_path, SEM_PERFIL[forma], "lida")
    bloquear(saida, a, ws)

    resposta = baixar(saida, ws)

    assert EMAILS[0] not in resposta.text
    assert EMAILS[1] in resposta.text
    assert resposta.headers["X-Sift-Contatos-Bloqueados"] == "1"


def test_issue_489_duas_sem_identificacao_continuam_se_bloqueando(tmp_path):
    urls = (f"https://{SOCIAL}/", f"https://{SOCIAL}/profile.php?id=2")
    saida, ws, (a, _) = _preparar(tmp_path, urls, "lida")
    bloquear(saida, a, ws)

    resposta = baixar(saida, ws)

    assert not any(email in resposta.text for email in EMAILS)


@pytest.mark.parametrize("campo", ["url_bruta", "url_final"])
def test_issue_489_um_endereco_sem_identificacao_basta_para_a_linha_nao_sair(
    tmp_path, campo
):
    saida, ws, (a, _) = _preparar(tmp_path, SEM_PERFIL["rede-raiz"], "lida")
    arquivo = saida / "resultado.json"
    lojas = json.loads(arquivo.read_text(encoding="utf-8"))
    # No CSV, `url_final` é a fonte da evidência.
    destino = lojas[1]["evidencia"] if campo == "url_final" else lojas[1]
    destino["fonte" if campo == "url_final" else campo] = f"https://{SOCIAL}/"
    arquivo.write_text(json.dumps(lojas), encoding="utf-8")
    bloquear(saida, a, ws)

    resposta = baixar(saida, ws)

    assert [e for e in EMAILS if e in resposta.text] == [], resposta.text


def test_issue_489_fonte_de_catalogo_sem_identificacao_nao_bloqueia(tmp_path):
    saida = _saida(tmp_path, (f"https://{SOCIAL}/", PAGINAS["rede"][1]))
    banco = Banco(saida / "banco")
    a = empresa(banco, "emp-a")
    ler_site(banco, a, SOCIAL, fonte="catalogo sintetico", pagina=f"https://{SOCIAL}/")
    banco.arm.fechar()
    bloquear(saida, a)

    resposta = baixar(saida)

    assert all(email in resposta.text for email in EMAILS)


def test_issue_489_pagina_de_outro_dominio_nao_poe_o_dominio_proprio_na_regra():
    lido = ("proprio.test", f"https://{SOCIAL}/", True)

    assert _separar([], [lido]) == ((), {})


def test_issue_489_dado_migrado_sem_identificacao_continua_valendo_o_provedor(tmp_path):
    saida, ws, (a, _) = _preparar(tmp_path, SEM_PERFIL["rede-raiz"], "migrada")
    bloquear(saida, a, ws)

    resposta = baixar(saida, ws)

    assert [e for e in EMAILS if e in resposta.text] == []


def _no_reservado(monkeypatch, provedor):
    """Põe as regras do provedor, achado pelo rótulo, no domínio reservado."""
    real = next(h for h in fila._FORMAS if h.startswith(f"{provedor}."))
    monkeypatch.setitem(fila._FORMAS, AGREGADOR, fila._FORMAS[real])
    for regra in ("_SO_COM_ARROBA", "_SEM_PONTO_NO_NOME"):
        if real in getattr(fila, regra):
            monkeypatch.setattr(fila, regra, frozenset([AGREGADOR]))


# Só o formato que prova o cliente conta como página: o resto é dúvida (L-177).
@pytest.mark.parametrize(
    ("provedor", "caminho"),
    [
        ("shopee", "shop/123"),
        ("shopee", "shop"),
        ("shopee", "m/oferta"),
        ("shopee", "universal-link/loja-a"),
        ("shopee", "123456"),
        ("shopee", "loja-b/loja-a"),
        ("g", "r/CxYz"),
        ("facebook", "pg/loja.a"),
        ("facebook", "photo/?fbid=1"),
        ("facebook", "photo"),
        ("facebook", "media/x"),
        ("facebook", "p/Loja-A-100"),
        ("facebook", "pages/Loja-A/123"),
        ("facebook", "100000000000001"),
        ("instagram", "invites/x"),
        ("instagram", "loja-a;x"),
        ("instagram", "loja-a."),
        ("instagram", "loja-a%20"),
        ("tiktok", "t/ZT"),
        ("tiktok", "discover/x"),
        ("tiktok", "tag/x"),
        ("tiktok", "loja.a"),
        ("x", "i/x"),
        ("linktr", "s/loja-a"),
        ("google", "maps/place/Loja+A,+Rua+B"),
        ("google", "maps/place/-23.55,-46.63"),
        ("google", "maps/place/23%C2%B033'S+46%C2%B037'W"),
        ("google", "maps/place/Loja+A/reviews"),
        ("google", "maps/place/Loja%252520A"),
        ("mercadolivre", "perfil/123456"),
        ("olx", "perfil/123456"),
    ],
)
def test_issue_489_formato_que_nao_prova_o_cliente_e_duvida(
    monkeypatch, provedor, caminho
):
    _no_reservado(monkeypatch, provedor)
    url = f"https://{AGREGADOR}/{caminho}"

    assert fila.pagina_do_provedor(url, AGREGADOR) is None


@pytest.mark.parametrize(
    "endereco",
    [
        "wa.me/c/5511955550101",
        "wa.me/channel/abc",
        "wa.me/loja-a",
        "wa.me/11955550101",
        f"loja.{CONSTRUTOR}",
    ],
)
def test_issue_489_host_ou_numero_que_nao_prova_o_cliente_e_duvida(endereco):
    dominio = fila._dominio_do_endereco(endereco)

    assert fila.pagina_do_provedor(f"https://{endereco}", dominio) is None


@pytest.mark.parametrize("sub", ["files", "pt", "my"])
def test_issue_489_subdominio_do_provedor_no_meio_e_duvida(sub):
    url = f"https://loja-a.{sub}.{CONSTRUTOR}/"

    assert fila.pagina_do_provedor(url, CONSTRUTOR) is None


def test_issue_489_link_curto_e_endereco_so_com_id_nao_tem_formato_de_pagina():
    assert not [h for h in fila._FORMAS if h.startswith(("maps.", "yelp."))]


@pytest.mark.parametrize(
    ("provedor", "um", "outro"),
    [
        ("facebook", "loja.a", "lojaa"),
        ("google", "maps/place/Loja+A/", "maps/place/Loja%20A/"),
        ("tiktok", "@loja.a", "@Loja.A/"),
    ],
)
def test_issue_489_o_mesmo_dono_escrito_de_outra_forma_tem_a_mesma_pagina(
    monkeypatch, provedor, um, outro
):
    _no_reservado(monkeypatch, provedor)
    paginas = [
        fila.pagina_do_provedor(f"https://{AGREGADOR}/{caminho}", AGREGADOR)
        for caminho in (um, outro)
    ]

    assert paginas[0] is not None and paginas[0] == paginas[1]


@pytest.mark.parametrize(
    ("um", "outro"),
    [
        (f"loja-a.{CONSTRUTOR}", f"shop.loja-a.{CONSTRUTOR}"),
        ("wa.me/5511955550101", "wa.me/+5511955550101"),
        ("wa.me/5511955550101", "wa.me/551155550101"),
    ],
)
def test_issue_489_o_mesmo_dono_em_outro_host_ou_numero_tem_a_mesma_pagina(um, outro):
    dominio = fila._dominio_do_endereco(um)
    paginas = [fila.pagina_do_provedor(f"https://{e}", dominio) for e in (um, outro)]

    assert paginas[0] is not None and paginas[0] == paginas[1]


# (provedor, página gravada da bloqueada, a mesma loja em outro endereço, outra loja)
FAMILIAS = {
    "shopee-id": ("shopee", "loja-a", "shop/123", "loja-b"),
    "shopee-id-inverso": ("shopee", "shop/123", "loja-a", None),
    "maps-mais": ("google", "maps/place/Loja+A/", "maps/place/Loja%20A/", None),
    "g-page": ("g", "loja-a", "r/CxYz", None),
    "facebook-pg": ("facebook", "loja.a", "pg/loja.a", "loja.b"),
    "facebook-foto": ("facebook", "loja.a", "photo/?fbid=1", "loja.b"),
    "tiktok-curto": ("tiktok", "@loja.a", "t/ZT", "@loja.b"),
}


@pytest.mark.parametrize("familia", FAMILIAS)
def test_issue_489_o_mesmo_registro_relido_em_outro_endereco_nao_sai(
    tmp_path, monkeypatch, familia
):
    provedor, gravada, relida, outra = FAMILIAS[familia]
    _no_reservado(monkeypatch, provedor)
    urls = (
        f"https://{AGREGADOR}/{gravada}",
        f"https://{AGREGADOR}/{outra}" if outra else PAGINAS["rede"][1],
    )
    saida, ws, (a, _) = _preparar(tmp_path, urls, "migrada")
    arquivo = saida / "resultado.json"
    lojas = json.loads(arquivo.read_text(encoding="utf-8"))
    lojas[0]["evidencia"]["fonte"] = f"https://{AGREGADOR}/{relida}"
    arquivo.write_text(json.dumps(lojas), encoding="utf-8")
    bloquear(saida, a, ws)

    resposta = baixar(saida, ws)

    assert EMAILS[0] not in resposta.text
    assert EMAILS[1] in resposta.text


def test_issue_489_duas_bloqueadas_no_mesmo_provedor_somam_as_paginas(tmp_path):
    saida, ws, alvos = _preparar(tmp_path, PAGINAS["rede"], "migrada")
    banco = Banco(saida / "banco")
    for alvo in alvos:
        banco.listas.bloquear(
            ws,
            TipoDeBloqueio.COMPANY,
            alvo.id,
            MotivoDoBloqueio.RECLAMACAO,
            autor="P",
        )
    banco.arm.fechar()

    resposta = baixar(saida, ws)

    assert not any(email in resposta.text for email in EMAILS)
