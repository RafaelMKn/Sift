"""Captura das páginas: o que é gravado, o que não é, e o resultado igual ao do conector (#350)."""

from datetime import datetime, timedelta

import httpx
import pytest
from captura_sintetica import (
    DOMINIO,
    LIMITES,
    RUN,
    WS,
    Cenario,
    acao,
    cenario,
    resposta,
)
from orquestracao_sinteticas import montar
from site_conector import CNPJ, SITE, formatado, html, site_completo
from transporte_falso import pagina, redirect

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_disjuntor import DisjuntorSqlite
from raio_x.execucao.captura import conteudo_para_snapshot
from raio_x.orquestracao import CalibracaoDoDisjuntor, Disjuntor, chave_da_fonte
from raio_x.pistas import EvidenciaRef, FalhaDaFonte, Node
from raio_x.site.conector import ConectorSite, _id_da_evidencia
from raio_x.site.extracao import extrair
from raio_x.site.manifesto import FONTE_SITES, MANIFESTO
from raio_x.site.transporte import Motivo, Pagina
from raio_x.verificacao_evidencia import _textos_pagina, trecho_na_pagina

SEM_ROBOTS = b"User-agent: *\nDisallow: /contato\n"
PAGINAS = [
    f"{SITE}/",
    f"{SITE}/sobre",
    f"{SITE}/servicos",
    f"{SITE}/contato",
    f"{SITE}/agendamento",
]


def evidencias(url: str, texto: str) -> set[EvidenciaRef]:
    """As referências que a extração produz a partir do conteúdo guardado."""
    return {
        EvidenciaRef(_id_da_evidencia(campo)) for campo in extrair(url, texto).cnpjs
    }


# ------------------------------------------------------------------- o que é gravado
def test_cada_pagina_lida_tem_uma_ocorrencia_e_um_snapshot(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)
    c.leitor().executar(acao())
    ocorrencias = c.ocorrencias()
    assert sorted(o["referencia_de_origem"] for o in ocorrencias) == sorted(PAGINAS)
    # A inicial vem primeiro, e a ordem é a da leitura.
    lidas = [u for u in c.site.servidor.urls() if not u.endswith("/robots.txt")]
    assert [o["referencia_de_origem"] for o in ocorrencias] == lidas
    assert lidas[0] == f"{SITE}/"
    assert [url for url, _ in c.conteudos()] == lidas
    for o in ocorrencias:
        assert (o["recurso_tipo"], o["recurso_valor"]) == ("dominio", DOMINIO)
        assert (o["fonte"], o["politica_fonte"]) == (FONTE_SITES, MANIFESTO.politica)
        assert o["execucao"] == RUN


def test_o_snapshot_contem_o_trecho_usado_na_aresta(arm: ArmazenamentoSqlite) -> None:
    c = cenario(arm)
    resultado = c.leitor().executar(acao())
    (aresta,) = resultado.arestas
    assert aresta.para == Node("cnpj", CNPJ)
    guardado = dict(c.conteudos())
    # A referência da aresta sai igual quando se extrai do conteúdo guardado: é o mesmo trecho.
    achadas = {
        url for url, t in guardado.items() if aresta.evidencia in evidencias(url, t)
    }
    assert achadas == {f"{SITE}/"}
    (campo,) = extrair(f"{SITE}/", guardado[f"{SITE}/"]).cnpjs
    assert trecho_na_pagina(
        campo.origem.trecho, _textos_pagina(guardado[campo.origem.url])
    )


def test_o_que_nao_e_pagina_html_lida_nao_cria_snapshot(
    arm: ArmazenamentoSqlite,
) -> None:
    rotas = site_completo()
    rotas[f"{SITE}/robots.txt"] = resposta(SEM_ROBOTS, "text/plain")  # /contato
    rotas[f"{SITE}/servicos"] = resposta(b"%PDF-1.7", "application/pdf")
    rotas[f"{SITE}/agendamento"] = resposta(b"erro", status=503)
    del rotas[f"{SITE}/sobre"]  # 404
    c = cenario(arm, rotas)
    c.leitor().executar(acao())
    pedidas = set(c.site.servidor.urls())
    assert {f"{SITE}/servicos", f"{SITE}/sobre", f"{SITE}/agendamento"} <= pedidas
    assert f"{SITE}/contato" not in pedidas
    assert [url for url, _ in c.conteudos()] == [f"{SITE}/"]
    assert len(c.ocorrencias()) == 1


@pytest.mark.parametrize(
    "inicial",
    [
        resposta(b"nada", status=404),
        resposta(b"", status=200),
        resposta(b"\x00\x01", "application/octet-stream"),
    ],
    ids=["404", "vazia", "binario"],
)
def test_site_sem_pagina_legivel_nao_grava_nem_ocorrencia(
    arm: ArmazenamentoSqlite, inicial: object
) -> None:
    c = cenario(arm, {f"{SITE}/": inicial})  # type: ignore[dict-item]
    assert c.leitor().executar(acao()).arestas == ()
    assert (c.ocorrencias(), c.snapshots()) == ([], [])


def test_redirect_no_mesmo_dominio_grava_o_dominio_da_acao(
    arm: ArmazenamentoSqlite,
) -> None:
    destino = "https://www.example.com/inicio"
    c = cenario(
        arm,
        {
            f"{SITE}/": redirect(destino),
            destino: pagina(html("<h1>Clínica Teste</h1>")),
        },
    )
    c.leitor().executar(acao())
    (ocorrencia,) = c.ocorrencias()
    assert ocorrencia["referencia_de_origem"] == destino
    assert ocorrencia["recurso_valor"] == DOMINIO


# ------------------------------------------------------------------------ codificação
def test_pagina_iso_8859_1_tem_o_trecho_com_acento_no_snapshot(
    arm: ArmazenamentoSqlite,
) -> None:
    texto = f"<p>Clínica São João - CNPJ {formatado(CNPJ)}</p>"
    corpo = f"<html><body>{texto}</body></html>".encode("iso-8859-1")
    c = cenario(arm, {f"{SITE}/": resposta(corpo, "text/html; charset=ISO-8859-1")})
    (aresta,) = c.leitor().executar(acao()).arestas
    ((url, guardado),) = c.conteudos()
    assert "Clínica São João" in guardado
    (campo,) = extrair(url, guardado).cnpjs
    assert EvidenciaRef(_id_da_evidencia(campo)) == aresta.evidencia
    assert "São João" in campo.origem.trecho
    assert trecho_na_pagina(campo.origem.trecho, _textos_pagina(guardado))
    # Par oposto: com os bytes crus, a mesma conferência falha.
    cru = corpo.decode("utf-8", errors="replace")
    assert not trecho_na_pagina(campo.origem.trecho, _textos_pagina(cru))


@pytest.mark.parametrize(
    ("tipo", "corpo", "esperado"),
    [
        ("text/html", "ação".encode(), "ação"),
        ("text/html; charset=utf-8", b"a\xff", "a\ufffd"),
        ("text/html; charset=nao-existe", "ação".encode(), "ação"),
        ('text/html; charset="windows-1252"', b"\x93a\xe7\x94", "“aç”"),
        ("text/html; charset=unicode_escape", b"a\\ud800b", "a?b"),
    ],
    ids=["sem-charset", "byte-invalido", "desconhecido", "windows-1252", "substituto"],
)
def test_o_conteudo_do_snapshot_e_sempre_utf_8(
    tipo: str, corpo: bytes, esperado: str
) -> None:
    lida = Pagina(f"{SITE}/", 200, tipo, len(corpo), None, corpo=corpo)
    assert conteudo_para_snapshot(lida) == esperado.encode("utf-8")


# -------------------------------------------------------------------------- repetição
def test_ler_duas_vezes_a_mesma_pagina_na_execucao_nao_duplica(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm)
    leitor = c.leitor()
    primeiro = leitor.executar(acao())
    antes = (c.ocorrencias(), c.snapshots())
    assert leitor.executar(acao()) == primeiro
    assert c.leitor().executar(acao()) == primeiro  # outro leitor, mesma execução
    assert (c.ocorrencias(), c.snapshots()) == antes
    assert len(antes[1]) == len(PAGINAS)


def test_link_que_volta_para_a_inicial_nao_duplica(arm: ArmazenamentoSqlite) -> None:
    rotas = site_completo()
    rotas[f"{SITE}/sobre"] = redirect(f"{SITE}/")
    c = cenario(arm, rotas)
    c.leitor().executar(acao())
    assert c.site.servidor.urls().count(f"{SITE}/") == 2
    assert sorted(url for url, _ in c.conteudos()) == sorted(
        u for u in PAGINAS if not u.endswith("/sobre")
    )


def test_pagina_que_mudou_tem_dois_snapshots_na_mesma_ocorrencia(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm, {f"{SITE}/": pagina(html("<p>Primeira versão da página</p>"))})
    leitor = c.leitor()
    leitor.executar(acao())
    c.site.servidor.rotas[f"{SITE}/"] = pagina(html("<p>Segunda versão da página</p>"))
    leitor.executar(acao())
    assert len(c.ocorrencias()) == 1
    primeiro, segundo = (texto for _, texto in c.conteudos())
    assert "Primeira" in primeiro
    assert "Segunda" in segundo


def test_outra_execucao_e_outro_workspace_tem_os_proprios_registros(
    arm: ArmazenamentoSqlite,
) -> None:
    c = cenario(arm, {f"{SITE}/": pagina(html("<h1>Clínica Teste</h1>"))})
    c.leitor().executar(acao())
    c.leitor(execucao="run-2").executar(acao())
    c.leitor(ws="ws-outro").executar(acao())
    assert [o["execucao"] for o in c.ocorrencias()] == [RUN, "run-2"]
    assert len(c.snapshots()) == 2
    assert len(c.snapshots("ws-outro")) == 1
    alheio = c.snapshots("ws-outro")[0]["snapshot_id"]
    assert c.observacoes.ler_conteudo(WS, alheio) is None


# --------------------------------------------------------------------------- resultado
def _sem_conexao(_pedido: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("falha sintética")


def _matriz() -> dict[str, dict[str, object]]:
    completo = site_completo()
    sem_sobre = {u: r for u, r in completo.items() if not u.endswith("/sobre")}
    duas = html(f"<p>CNPJ {formatado(CNPJ)}</p><p>CNPJ {formatado(CNPJ)}</p>")
    return {
        "completo": dict(completo),
        "com-404": dict(sem_sobre),
        "robots": {
            **completo,
            f"{SITE}/robots.txt": resposta(SEM_ROBOTS, "text/plain"),
        },
        "robots-nega-tudo": {
            **completo,
            f"{SITE}/robots.txt": resposta(b"User-agent: *\nDisallow: /", "text/plain"),
        },
        "inicial-404": {f"{SITE}/": resposta(b"nada", status=404)},
        "inicial-503": {f"{SITE}/": resposta(b"erro", status=503)},
        "inicial-429": {f"{SITE}/": resposta(b"espere", status=429)},
        "inicial-sem-conexao": {f"{SITE}/": _sem_conexao},
        "nao-html": {f"{SITE}/": resposta(b"%PDF", "application/pdf")},
        "sem-pista": {f"{SITE}/": pagina(html("<h1>Clínica Teste</h1>"))},
        "charset-hex": {f"{SITE}/": resposta(duas, "text/html; charset=hex")},
        "charset-undefined": {
            f"{SITE}/": resposta(duas, "text/html; charset=undefined")
        },
        "repetido": {f"{SITE}/": pagina(duas)},
        "vazio": {},
    }


# Situações da matriz em que o site não respondeu (#275); em todas as outras, respondeu.
FORA_DO_AR = {
    "inicial-503": FalhaDaFonte.ERRO_DO_SERVIDOR,
    "inicial-429": FalhaDaFonte.LIMITE_DE_REQUISICOES,
    "inicial-sem-conexao": FalhaDaFonte.CONEXAO_RECUSADA,
}


@pytest.mark.parametrize("caso", list(_matriz()))
def test_resultado_e_pedidos_iguais_aos_do_conector(
    arm: ArmazenamentoSqlite, caso: str
) -> None:
    com_captura = cenario(arm, _matriz()[caso])  # type: ignore[arg-type]
    original = cenario(arm, _matriz()[caso])  # type: ignore[arg-type]
    esperado = ConectorSite(original.abrir(LIMITES)).executar(acao())
    # Igualdade do `Result` inteiro: um campo novo nele também passa a ser comparado aqui.
    resultado = com_captura.leitor().executar(acao())
    assert resultado == esperado
    assert com_captura.site.servidor.urls() == original.site.servidor.urls()
    # Site fora do ar traz a `falha` e não grava nada; o que respondeu, mesmo sem pista, não a traz.
    assert resultado.falha is FORA_DO_AR.get(caso)
    if caso in FORA_DO_AR:
        assert (com_captura.ocorrencias(), com_captura.snapshots()) == ([], [])
    if caso == "sem-pista":
        assert resultado.arestas == () and len(com_captura.snapshots()) == 1


def _disjuntor(c: Cenario) -> Disjuntor:
    banco = DisjuntorSqlite(c.arm, workspace_id=WS, relogio=c.duravel.relogio)
    return Disjuntor(banco, CalibracaoDoDisjuntor(3, 100.0, 30.0))


@pytest.mark.parametrize("captura", [False, True], ids=["conector", "captura"])
@pytest.mark.parametrize(
    ("robots", "falha"),
    [
        (redirect("/robots.txt"), None),
        (httpx.Response(302), None),
        (httpx.Response(503), FalhaDaFonte.ERRO_DO_SERVIDOR),
    ],
    ids=["laco-302", "302-sem-destino", "503"],
)
def test_issue_275_robots_encerrado_preserva_a_contagem_nos_dois_leitores(
    arm: ArmazenamentoSqlite,
    captura: bool,
    robots: httpx.Response,
    falha: FalhaDaFonte | None,
) -> None:
    url = f"{SITE}/robots.txt"
    c = cenario(arm, {url: robots})
    leitor = c.leitor() if captura else ConectorSite(c.abrir(LIMITES))
    disjuntor = _disjuntor(c)
    dominio = acao().recurso
    chave = chave_da_fonte(MANIFESTO, dominio)
    pedidos = LIMITES.max_redirects + 1 if "location" in robots.headers else 1
    for tentativa in (1, 2):
        # A captura reabre o transporte, mas ambos os leitores mantêm o domínio encerrado.
        retrato = montar([leitor], disjuntor=disjuntor).executar([dominio])
        assert c.estado.encerrados[DOMINIO] is Motivo.ROBOTS_INACESSIVEL
        assert c.site.servidor.urls() == [url] * pedidos
        contagens = dict(arm.tx.execute("SELECT fonte, falhas FROM disjuntor_fonte"))
        assert ([p.falha for p in retrato.passos], contagens) == (
            [falha],
            {} if falha is None else {chave: tentativa},
        )
    assert (c.ocorrencias(), c.snapshots()) == ([], [])


@pytest.mark.parametrize("captura", [False, True], ids=["conector", "captura"])
@pytest.mark.parametrize(
    ("charset", "codificacao"), [("bz2", "utf-8"), ("utf-16", "utf-16")]
)
def test_issue_275_charset_preserva_a_pista_e_nao_soma_falha(
    arm: ArmazenamentoSqlite, captura: bool, charset: str, codificacao: str
) -> None:
    texto = (
        f"<html><body><p>Clínica São João - CNPJ {formatado(CNPJ)}</p></body></html>"
    )
    inicial = resposta(texto.encode(codificacao), f"text/html; charset={charset}")
    c = cenario(arm, {f"{SITE}/": inicial})
    leitor = c.leitor() if captura else ConectorSite(c.abrir(LIMITES))
    retrato = montar([leitor], disjuntor=_disjuntor(c)).executar([acao().recurso])
    assert [p.falha for p in retrato.passos] == [None]
    assert [a.para for a in retrato.roteamento.arestas] == [Node("cnpj", CNPJ)]
    assert arm.tx.execute("SELECT falhas FROM disjuntor_fonte").fetchall() == []
    if captura:
        assert c.conteudos() == [(f"{SITE}/", texto)]


def test_a_data_da_captura_e_a_do_comeco_da_leitura(arm: ArmazenamentoSqlite) -> None:
    c = cenario(arm)
    inicio = c.duravel.relogio.agora
    c.leitor().executar(acao())
    datas = {datetime.fromisoformat(s["capturado_em"]) for s in c.snapshots()}
    assert datas == {inicio}
    # Par oposto: o relógio andou durante a gravação, e a data de captura não acompanhou.
    assert c.duravel.relogio.agora > inicio + timedelta(milliseconds=1)
