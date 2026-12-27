"""Gates, cobertura, contato bloqueado e consultas só da empresa aberta (#431). Dados inventados."""

import sys
from pathlib import Path

import pytest
from base_sintetica import AGORA, OUTRO_WS, WS
from dossie_sintetico import Dossie, semear_completa
from fastapi.testclient import TestClient

_TESTES = Path(__file__).resolve().parent.parent
sys.path[:0] = [
    str(_TESTES / p) for p in ("investigacao", "execucao", "site", "orquestracao")
]

from duravel_sintetico import INICIO, WS as WS_DA_ANALISE  # noqa: E402
from test_analise_duravel import OFERTAS  # noqa: E402
from test_qualificacao_servico import Cenario  # noqa: E402

from raio_x import cli  # noqa: E402
from raio_x.db import sqlite as banco  # noqa: E402
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco  # noqa: E402
from raio_x.empresas import Alvo  # noqa: E402
from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio  # noqa: E402
from raio_x.listas.bloqueio import Bloqueio  # noqa: E402
from raio_x.listas.servico import ListasGravadas  # noqa: E402
from raio_x.web import empresas as rotas  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.empresas_contatos import ContatosBloqueados  # noqa: E402

pytestmark = pytest.mark.integracao

FICHA = "/api/empresas/empresa-dossie"
DOSSIE = f"{FICHA}/dossie"
BLOQUEADO, LIVRE = "(11) 5555-0101", "(21) 5555-0102"
EMAIL_LIVRE, EMAIL_BLOQUEADO = "contato@example.com", "vendas@example.org"
OCULTO = "Texto oculto: contém contato bloqueado."
NOMES_DOS_GATES = 8


def cliente(tmp_path, monkeypatch, ws=WS, agora=AGORA):
    monkeypatch.setattr(rotas, "_agora", lambda: agora)
    empresas = cli.ligar_empresas(tmp_path / "saida", ws)
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", empresas=empresas)
    return TestClient(app)


def ler(api, rota):
    r = api.get(rota)
    assert r.status_code == 200, r.text
    return r.json(), r.text


# ---------------------------------------------------------------- contato bloqueado


def semear_contatos(saida: Path) -> None:
    semear_completa(saida)
    d = Dossie(saida, prefixo="c")
    try:
        run = d.investigacao()
        for campo, valor in (
            ("telefone", BLOQUEADO),
            ("telefone", LIVRE),
            ("email", EMAIL_LIVRE),
            ("email", EMAIL_BLOQUEADO),
        ):
            d.ler_contato("empresa-dossie", campo, valor)
            d.afirmar("empresa-dossie", campo, valor, run=run)
        d.analisar(
            "empresa-dossie",
            [d.afirmar("empresa-dossie", "agenda", "sem agenda", run=run)],
            hipotese="Ligar para +55 11 5555-0101 resolve?",
            pergunta=f"Falam por {EMAIL_LIVRE}?",
        )
    finally:
        d.fechar()


def bloquear(saida: Path, tipo, valor, ws: str = WS) -> None:
    arm = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    try:
        ListasGravadas(
            arm.listas, vigente=lambda *_: None, contatos=lambda *_: None
        ).bloquear(ws, tipo, valor, MotivoDoBloqueio.PEDIDO_DO_CONTATO, autor="pessoa")
    finally:
        arm.fechar()


@pytest.fixture
def contatos(tmp_path):
    semear_contatos(tmp_path / "saida")
    return tmp_path / "saida"


@pytest.mark.parametrize("rota", [FICHA, DOSSIE])
def test_contato_bloqueado_nao_sai_e_o_livre_continua(
    contatos, tmp_path, monkeypatch, rota
):
    with cliente(tmp_path, monkeypatch) as api:
        _, antes = ler(api, rota)
    assert "5555-0101" in antes and EMAIL_BLOQUEADO in antes

    bloquear(contatos, TipoDeBloqueio.TELEFONE, BLOQUEADO)
    bloquear(contatos, TipoDeBloqueio.EMAIL, EMAIL_BLOQUEADO)
    with cliente(tmp_path, monkeypatch) as api:
        corpo, texto = ler(api, rota)

    assert "5555-0101" not in texto and "55550101" not in texto
    assert EMAIL_BLOQUEADO not in texto
    assert LIVRE in texto and EMAIL_LIVRE in texto
    if rota == FICHA:
        ocultos = [c for c in corpo["contatos"] if c["bloqueado"]]
        assert {c["campo"] for c in ocultos} == {"telefone", "email"}
        assert all(c["leitura"]["valor"] is None for c in ocultos)
    else:
        ocultas = [a for a in corpo["afirmacoes"] if a["contato_bloqueado"]]
        assert {a["campo"] for a in ocultas} == {"telefone", "email"}
        assert all(a["valor"] is None for a in ocultas)
        assert OCULTO in texto


@pytest.mark.parametrize("rota", [FICHA, DOSSIE])
@pytest.mark.parametrize(
    ("tipo", "valor"),
    [
        (TipoDeBloqueio.COMPANY, "empresa-dossie"),
        (TipoDeBloqueio.DOMINIO, "example.com"),
    ],
)
def test_empresa_bloqueada_nao_mostra_contato_nenhum(
    contatos, tmp_path, monkeypatch, rota, tipo, valor
):
    d = Dossie(contatos, prefixo="dom")
    d.ler_nome("empresa-dossie", "Dossiê Exemplo", "https://example.com/")
    d.fechar()
    bloquear(contatos, tipo, valor)
    with cliente(tmp_path, monkeypatch) as api:
        _, texto = ler(api, rota)
    for contato in ("5555-0101", "5555-0102", EMAIL_BLOQUEADO):
        assert contato not in texto


@pytest.mark.parametrize("rota", [FICHA, DOSSIE])
def test_bloqueio_de_outro_workspace_nao_vale_aqui(
    contatos, tmp_path, monkeypatch, rota
):
    bloquear(contatos, TipoDeBloqueio.TELEFONE, BLOQUEADO, ws=OUTRO_WS)
    with cliente(tmp_path, monkeypatch) as api:
        _, texto = ler(api, rota)
    assert "5555-0101" in texto


@pytest.mark.parametrize(("bloqueio", "oculto"), [(None, False), (BLOQUEADO, True)])
def test_telefone_ilegivel_so_fica_oculto_com_bloqueio_ativo(
    contatos, tmp_path, monkeypatch, bloqueio, oculto
):
    d = Dossie(contatos, prefixo="il")
    d.ler_contato("empresa-dossie", "telefone", "ramal interno")
    d.fechar()
    if bloqueio:
        bloquear(contatos, TipoDeBloqueio.TELEFONE, bloqueio)
    with cliente(tmp_path, monkeypatch) as api:
        _, texto = ler(api, FICHA)
    assert ("ramal interno" not in texto) is oculto


@pytest.mark.parametrize("rota", [FICHA, DOSSIE])
def test_unidade_bloqueada_oculta_o_contato_dela_e_nao_o_da_empresa(
    tmp_path, monkeypatch, rota
):
    saida = tmp_path / "saida"
    semear_completa(saida)
    d = Dossie(saida, prefixo="u")
    try:
        unidade = d.empresas.registrar_estabelecimento(
            WS, "empresa-dossie"
        ).entidade.establishment_id
        run = d.investigacao()
        for alvo, numero in (
            (Alvo("establishment", unidade), BLOQUEADO),
            (None, LIVRE),
        ):
            d.ler_contato("empresa-dossie", "telefone", numero, alvo=alvo)
            d.afirmar("empresa-dossie", "telefone", numero, run=run, alvo=alvo)
    finally:
        d.fechar()
    with cliente(tmp_path, monkeypatch) as api:
        _, antes = ler(api, rota)
    assert "5555-0101" in antes and LIVRE in antes

    bloquear(saida, TipoDeBloqueio.ESTABLISHMENT, unidade)
    with cliente(tmp_path, monkeypatch) as api:
        corpo, texto = ler(api, rota)

    assert "5555-0101" not in texto
    if rota == FICHA:
        lidos = [c for c in corpo["contatos"] if c["campo"] == "telefone"]
        livres = [c["leitura"]["valor"] for c in lidos if not c["bloqueado"]]
        assert [v for v in livres if v] == [LIVRE]
        assert [c["establishment_id"] for c in lidos if c["bloqueado"]] == [unidade]
    else:
        lidas = [a for a in corpo["afirmacoes"] if a["valor"] == LIVRE]
        assert len(lidas) == 1 and not lidas[0]["contato_bloqueado"]


#: Escritas do contato bloqueado que só a regra do CSV pegava, e o par livre de cada uma.
ESCRITAS = [
    ("11 5555\u20130101", "21 5555\u20130102"),
    ("5555-0101", "5555-0102"),
    ("11\u20115555\u20110101", "21\u20115555\u20110102"),
    (f"\u201c{EMAIL_BLOQUEADO}\u201d", f"\u201c{EMAIL_LIVRE}\u201d"),
    (f"\u2022{EMAIL_BLOQUEADO}", f"\u2022{EMAIL_LIVRE}"),
    (f"**{EMAIL_BLOQUEADO}**", f"**{EMAIL_LIVRE}**"),
    (f"'{EMAIL_BLOQUEADO}'", f"'{EMAIL_LIVRE}'"),
    ("mailto:vendas%40example.org", "mailto:contato%40example.com"),
]
#: O lugar de cada texto em cada rota.
LUGARES = {FICHA: ("canal",), DOSSIE: ("valor", "hipotese", "condicao")}


def escrever(saida: Path, escrita: str, lugares: tuple[str, ...]) -> None:
    d = Dossie(saida, prefixo="t")
    try:
        texto = {lugar: f"{lugar} {escrita}" for lugar in lugares}
        if "canal" in texto:
            d.ler_contato("empresa-dossie", "canal_de_atendimento", texto["canal"])
            return
        run = d.investigacao()
        d.afirmar("empresa-dossie", "atendimento_online", texto["valor"], run=run)
        # A análise não pode repetir o valor do Claim que a apoia.
        d.analisar(
            "empresa-dossie",
            [d.afirmar("empresa-dossie", "agenda", "sem agenda", run=run)],
            hipotese=texto["hipotese"],
            condicoes=(texto["condicao"],),
        )
    finally:
        d.fechar()


@pytest.mark.parametrize("rota", [FICHA, DOSSIE])
@pytest.mark.parametrize(("bloqueada", "livre"), ESCRITAS)
def test_contato_bloqueado_em_texto_livre_nao_sai_em_nenhuma_escrita(
    tmp_path, monkeypatch, rota, bloqueada, livre
):
    saida = tmp_path / "saida"
    semear_completa(saida)
    escrever(saida, bloqueada, LUGARES[rota])
    with cliente(tmp_path, monkeypatch) as api:
        _, antes = ler(api, rota)
    bloquear(saida, TipoDeBloqueio.TELEFONE, BLOQUEADO)
    bloquear(saida, TipoDeBloqueio.EMAIL, EMAIL_BLOQUEADO)
    with cliente(tmp_path, monkeypatch) as api:
        _, depois = ler(api, rota)
    for lugar in LUGARES[rota]:
        assert f"{lugar} {bloqueada}" in antes
        assert f"{lugar} {bloqueada}" not in depois

    escrever_livre = tmp_path / "livre" / "saida"
    semear_completa(escrever_livre)
    escrever(escrever_livre, livre, LUGARES[rota])
    bloquear(escrever_livre, TipoDeBloqueio.TELEFONE, BLOQUEADO)
    bloquear(escrever_livre, TipoDeBloqueio.EMAIL, EMAIL_BLOQUEADO)
    with cliente(tmp_path / "livre", monkeypatch) as api:
        _, texto = ler(api, rota)
    for lugar in LUGARES[rota]:
        assert f"{lugar} {livre}" in texto


@pytest.mark.parametrize("rota", [FICHA, DOSSIE])
@pytest.mark.parametrize(
    "escrita",
    [
        "4004-0101",
        "11 7555\u20130101",
        "+351 21 555 0100",
    ],
)
def test_empresa_bloqueada_oculta_qualquer_numero_do_texto(
    tmp_path, monkeypatch, rota, escrita
):
    saida = tmp_path / "saida"
    semear_completa(saida)
    escrever(saida, escrita, LUGARES[rota])
    with cliente(tmp_path, monkeypatch) as api:
        _, antes = ler(api, rota)
    bloquear(saida, TipoDeBloqueio.COMPANY, "empresa-dossie")
    with cliente(tmp_path, monkeypatch) as api:
        _, depois = ler(api, rota)
    for lugar in LUGARES[rota]:
        assert f"{lugar} {escrita}" in antes
        assert f"{lugar} {escrita}" not in depois


@pytest.mark.parametrize(
    "escrita",
    [
        "11/5555-0101",
        "Whats 11 95555-0101",
        "ramal 1155550101",
        "Whats/11 95555-0101",
        "tel=1155550101",
    ],
)
def test_escrita_que_a_resposta_nao_publica_tambem_conta_como_contato(escrita):
    """A página já esconde estas formas por outra regra: a prova é na própria regra."""
    empresa = Bloqueio(
        WS,
        "b-1",
        TipoDeBloqueio.COMPANY,
        "empresa-dossie",
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        AGORA,
    )
    regra = ContatosBloqueados(WS, "empresa-dossie", (empresa,))
    assert regra.no_texto(escrita)
    assert not ContatosBloqueados(WS, "empresa-dossie", ()).no_texto(escrita)


# ---------------------------------------------------------------- gates e cobertura


def analisada(tmp_path: Path, monkeypatch) -> tuple[str, list[dict]]:
    """Uma análise real com site e IA simulados, qualificada; devolve a empresa e os gates."""
    arm = ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "saida"))
    try:
        c = Cenario(arm)
        c.ativar_icp()
        c.qualificar()
        assert c.alvo.tipo == "establishment"
        esperado = c.servico.leitura(c.alvo)["ofertas"]
        company = arm.tx.execute(
            "SELECT company_id FROM establishment WHERE establishment_id = ?",
            (c.alvo.id,),
        ).fetchone()[0]
    finally:
        arm.fechar()
    monkeypatch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: list(OFERTAS))
    return company, esperado


def da_analise(tmp_path, monkeypatch):
    api = cliente(tmp_path, monkeypatch, WS_DA_ANALISE, INICIO)
    return api


def test_os_oito_gates_da_qualificacao_vigente_chegam_com_o_motivo(
    tmp_path, monkeypatch
):
    company, esperado = analisada(tmp_path, monkeypatch)
    with da_analise(tmp_path, monkeypatch) as api:
        corpo, _ = ler(api, f"/api/empresas/{company}/dossie")

    (oferta,) = corpo["gates"]
    assert len(oferta["gates"]) == NOMES_DOS_GATES
    assert oferta["gates"] == esperado[0]["gates"]
    assert oferta["estado"] == esperado[0]["estado"] == "actionable"
    assert {g["resultado"] for g in oferta["gates"]} == {"passou"}
    (cobertura,) = corpo["cobertura"]
    assert cobertura["tipo_negocio"] is not None
    assert any(g["aplicaveis"] for g in cobertura["grupos"])


def test_bloqueio_depois_da_qualificacao_muda_a_situacao_e_nao_o_gate(
    tmp_path, monkeypatch
):
    """A premissa da tela: o gate gravado segue `passou` até o bloqueio ser desfeito."""
    company, _ = analisada(tmp_path, monkeypatch)
    rota = f"/api/empresas/{company}/dossie"

    def lido() -> tuple[str, str]:
        with da_analise(tmp_path, monkeypatch) as api:
            (oferta,) = ler(api, rota)[0]["gates"]
        gate = next(g for g in oferta["gates"] if g["gate"] == "bloqueios")
        return oferta["estado"], gate["resultado"]

    bloquear(tmp_path / "saida", TipoDeBloqueio.COMPANY, company, ws=WS_DA_ANALISE)
    assert lido() == ("blocked", "passou")

    arm = ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "saida"))
    try:
        listas = ListasGravadas(
            arm.listas, vigente=lambda *_: None, contatos=lambda *_: None
        )
        (gravado,) = listas.historico_de_bloqueios(WS_DA_ANALISE)
        listas.desfazer(WS_DA_ANALISE, gravado.bloqueio.bloqueio_id, autor="pessoa")
    finally:
        arm.fechar()
    assert lido() == ("actionable", "passou")


def test_outro_workspace_nao_aparece_nos_gates(tmp_path, monkeypatch):
    company, _ = analisada(tmp_path, monkeypatch)
    d = Dossie(tmp_path / "saida")
    d.empresa("Homônima Exemplo", company)
    d.fechar()
    with cliente(tmp_path, monkeypatch, WS, INICIO) as api:
        corpo, _ = ler(api, f"/api/empresas/{company}/dossie")
    assert corpo["gates"] == [] and corpo["cobertura"] == []


def test_sem_tipo_de_negocio_a_cobertura_fica_indisponivel_e_nao_zero(
    tmp_path, monkeypatch
):
    semear_completa(tmp_path / "saida")
    with cliente(tmp_path, monkeypatch) as api:
        corpo, _ = ler(api, DOSSIE)
    (cobertura,) = corpo["cobertura"]
    assert cobertura["tipo_negocio"] is None
    assert cobertura["grupos"]
    assert all(g["cobertos"] is g["aplicaveis"] is None for g in cobertura["grupos"])


# ---------------------------------------------------------------- só a empresa aberta


def linhas_lidas(tmp_path, monkeypatch, rota) -> int:
    lidas = [0]
    abrir = banco.abrir_conexao

    def contando(*args, **kwargs):
        conexao = abrir(*args, **kwargs)
        fabrica = conexao.row_factory

        def contar(cursor, linha):
            lidas[0] += 1
            return linha if fabrica is None else fabrica(cursor, linha)

        conexao.row_factory = contar
        return conexao

    with da_analise(tmp_path, monkeypatch) as api, monkeypatch.context() as m:
        m.setattr(banco, "abrir_conexao", contando)
        ler(api, rota)
    return lidas[0]


def test_o_dossie_le_as_mesmas_linhas_com_uma_ou_varias_empresas(tmp_path, monkeypatch):
    company, _ = analisada(tmp_path, monkeypatch)
    rota = f"/api/empresas/{company}/dossie"
    sozinha = linhas_lidas(tmp_path, monkeypatch, rota)

    d = Dossie(tmp_path / "saida", ws=WS_DA_ANALISE, prefixo="o")
    try:
        run = d.investigacao()
        for n in range(5):
            outra = d.empresa(f"Outra {n} Exemplo", f"outra-{n}")
            claim = d.afirmar(outra, "canal_de_atendimento", "por telefone", run=run)
            d.analisar(outra, [claim])
    finally:
        d.fechar()

    assert sozinha > 0
    assert linhas_lidas(tmp_path, monkeypatch, rota) == sozinha
