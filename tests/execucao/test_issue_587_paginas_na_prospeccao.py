"""#587: a resposta por critério e as páginas, na Fila e na Prospecção. Dado e IA sintéticos."""

import json
from collections import Counter
from dataclasses import replace
from datetime import timedelta

import pytest
from analise_sintetica import AGORA, OFERTA, TRECHO, WS, criar, pagina

from raio_x import analise
from raio_x.execucao import analise_passos
from raio_x.execucao.analise_modelo import CodigoDaAnalise
from raio_x.oportunidades import OfertaAnalisada

pytestmark = pytest.mark.contrato

TELEFONE = "Fale pelo telefone (00) 0000-0000 agora"
SOBRE = "Fundada por uma equipe de oficina"
PRAZO = "Orçamento de manutenção feito em até dois dias"


def oferta(nome="Oferta", criterios=3, oid="oferta"):
    return OfertaAnalisada(
        WS,
        oid,
        nome,
        "",
        "Ordenar pedidos",
        tuple(f"Critério {n}" for n in range(1, criterios + 1)),
        "v1",
    )


def responder(nome, *criterios, elegibilidade="avaliado", evidencias=()):
    """Cada critério é `(numero, situacao, trecho)`."""
    return {
        "produto": nome,
        "elegibilidade": elegibilidade,
        "motivo": "Motivo sintético",
        "evidencias": [{"trecho": t} for t in evidencias],
        "criterios": [
            {"numero": n, "situacao": s, "trecho": t, "motivo": "Motivo sintético"}
            for n, s, t in criterios
        ],
    }


def corpo(*fits):
    return json.dumps(
        {
            "tipo_negocio": "saas",
            "potencial": {"nota": 30, "justificativa": "Equipe sintética"},
            "segmento_porte": {
                "segmento": "Teste",
                "porte": "micro",
                "justificativa": "Exemplo",
                "trecho": TRECHO,
            },
            "fit": list(fits),
        }
    )


def cenario(*textos, ofertas=(OFERTA,), fits=(), nota_minima=5):
    p = criar(*(pagina(t) for t in textos))
    p.arm.dados = replace(p.arm.dados, ofertas=ofertas)
    pedidos = []

    def fit(sistema, usuario):
        pedidos.append(usuario)
        return corpo(*fits)

    return replace(
        p, ia=replace(p.ia, cliente_fit=fit), nota_minima=nota_minima
    ), pedidos


def avaliar(p):
    assert p.preparar_analise().resultado.estado == "concluido"
    item = p.avaliar_fit()
    assert item.resultado.estado == "concluido"
    return item.conteudo


def pela_fila(textos, ofertas, fits):
    entrada = {
        "paginas": [
            {"fonte": f"https://empresa.example/{i}", "markdown": t}
            for i, t in enumerate(textos)
        ],
        "markdown": textos[0],
        "produtos": [{"nome": o.nome, "criterios": list(o.criterios)} for o in ofertas],
    }
    saida = analise.analisar(entrada, cliente=lambda s, u: corpo(*fits))
    return [
        (f["estado"], f["nota"], [c["situacao"] for c in f["criterios"]])
        for f in saida["fit"]
    ]


def pela_prospeccao(textos, ofertas, fits):
    p, _ = cenario(*textos, ofertas=ofertas, fits=fits)
    return [
        (c.fit.estado, c.fit.nota, [r.situacao for r in c.fit.criterios])
        for c in avaliar(p)
    ]


caminhos = pytest.mark.parametrize("caminho", [pela_fila, pela_prospeccao])
SI = "sem_informacao"


@caminhos
@pytest.mark.parametrize("situacao", ["atende", "nao_atende"])
@pytest.mark.parametrize(
    ("trecho", "vale"),
    [
        (TRECHO, True),
        ("oficina", False),
        ("Frase que não está em página nenhuma", False),
        (TELEFONE, False),
        (None, False),
    ],
    ids=["valido", "curto", "inexistente", "alterado", "nulo"],
)
def test_matriz_do_trecho(caminho, situacao, trecho, vale):
    oferta_ = oferta(criterios=1)
    texto = f"{TRECHO}\n{SOBRE}\n{TELEFONE}"
    (resultado,) = caminho(
        (texto,), (oferta_,), (responder("Oferta", (1, situacao, trecho)),)
    )
    nota = 10 if situacao == "atende" else 0
    esperado = ("pontuado", nota, [situacao]) if vale else ("sem_dados", None, [SI])
    assert resultado == esperado


@caminhos
def test_numero_que_falta_repetido_e_fora_da_lista(caminho):
    fits = (
        responder(
            "Oferta",
            (1, "atende", TRECHO),
            (2, "atende", TRECHO),
            (2, "atende", TRECHO),
            (0, "atende", TRECHO),
            (5, "atende", TRECHO),
            (-1, "atende", TRECHO),
            (999, "atende", TRECHO),
        ),
    )
    (resultado,) = caminho((TRECHO,), (oferta(criterios=4),), fits)
    # 1 de 4 é 2,5: meio ponto sobe.
    assert resultado == ("pontuado", 3, ["atende", SI, SI, SI])


@caminhos
@pytest.mark.parametrize(
    ("elegibilidade", "evidencias", "estado", "nota"),
    [
        ("proibido", (TRECHO,), "proibido", 0),
        ("proibido", (), "revisao", None),
        ("revisao", (TRECHO,), "revisao", None),
    ],
)
def test_proibido_e_revisao_descartam_os_criterios(
    caminho, elegibilidade, evidencias, estado, nota
):
    fits = (
        responder(
            "Oferta",
            (1, "atende", TRECHO),
            elegibilidade=elegibilidade,
            evidencias=evidencias,
        ),
    )
    (resultado,) = caminho((TRECHO,), (oferta(criterios=2),), fits)
    assert resultado[:2] == (estado, nota)
    assert set(resultado[2]) <= {SI}


@caminhos
def test_trecho_repartido_entre_duas_paginas_nao_vale(caminho):
    fits = (responder("Oferta", (1, "atende", f"{TRECHO} {SOBRE}")),)
    (resultado,) = caminho((TRECHO, SOBRE), (oferta(criterios=1),), fits)
    assert resultado == ("sem_dados", None, [SI])


def test_trecho_da_terceira_pagina_leva_o_endereco_e_o_snapshot_dela():
    textos = (TRECHO, SOBRE, PRAZO)
    fits = (responder("Oferta", (1, "atende", PRAZO)),)
    fila = analise.analisar(
        {
            "markdown": textos[0],
            "paginas": [
                {"fonte": f"https://empresa.example/{i}", "markdown": t}
                for i, t in enumerate(textos)
            ],
            "produtos": [{"nome": "Oferta", "criterios": ["Prazo"]}],
        },
        cliente=lambda s, u: corpo(*fits),
    )
    assert fila["fit"][0]["criterios"][0]["fonte"] == "https://empresa.example/2"

    p, pedidos = cenario(*textos, ofertas=(oferta(criterios=1),), fits=fits)
    (calculo,) = avaliar(p)
    (eid,) = calculo.registro_do_fit.evidence_ids
    evidencia = p.evidencias.obter_evidencia(WS, eid)
    assert evidencia.snapshot_id == p.arm.dados.snapshot_ids[2]
    assert evidencia.url_origem == "https://empresa.example/2"
    assert calculo.fit.criterios[0].evidence_id == eid
    # Na retomada, a prova de uma página extra continua valendo.
    assert p.avaliar_fit().conteudo == (calculo,)
    # A IA só vê o número de cada página.
    assert "empresa.example/2" not in pedidos[0]


def test_um_trecho_em_dois_criterios_vira_uma_evidencia_e_cada_pagina_e_lida_uma_vez(
    monkeypatch,
):
    lidas = []
    real = analise._textos_pagina
    monkeypatch.setattr(analise, "_textos_pagina", lambda t: lidas.append(t) or real(t))
    p, pedidos = cenario(
        TRECHO,
        SOBRE,
        PRAZO,
        fits=(responder(OFERTA.nome, (1, "atende", PRAZO), (2, "atende", PRAZO)),),
    )
    (calculo,) = avaliar(p)
    assert len(calculo.registro_do_fit.evidence_ids) == 1
    assert calculo.fit.nota == 10 and len(pedidos) == 1 and len(lidas) == 3


def _quebrar(p, indice):
    sid = p.arm.dados.snapshot_ids[indice]
    sha = p.arm.snapshots[WS, sid]["sha256"]
    p.arm.bytes[WS, sha] = b"outro conteudo"


def _envelhecer(p, indice):
    sid = p.arm.dados.snapshot_ids[indice]
    antigo = (AGORA - timedelta(days=400)).isoformat()
    p.arm.snapshots[WS, sid]["capturado_em"] = antigo


def _restringir(p, indice):
    sid = p.arm.dados.snapshot_ids[indice]
    ocorrencia = p.arm.snapshots[WS, sid]["occurrence_id"]
    p.arm.fontes[WS, ocorrencia]["politica_fonte"] = "restrita"


@pytest.mark.parametrize("estrago", [_quebrar, _envelhecer, _restringir])
def test_pagina_extra_que_falha_fica_de_fora_sem_derrubar_a_analise(estrago):
    p, pedidos = cenario(
        TRECHO,
        SOBRE,
        PRAZO,
        fits=(responder(OFERTA.nome, (1, "atende", PRAZO), (2, "atende", SOBRE)),),
    )
    assert p.preparar_analise().resultado.estado == "concluido"
    estrago(p, 1)
    (calculo,) = p.avaliar_fit().conteudo
    assert SOBRE not in pedidos[0] and PRAZO in pedidos[0]
    assert [c.situacao for c in calculo.fit.criterios] == ["atende", SI]


def test_pagina_que_nao_cabe_nao_e_limpa_nem_enviada(monkeypatch):
    grande = "Texto de oficina que passa do teto. " * 20
    teto = sum(len(t.encode()) for t in (TRECHO, SOBRE, PRAZO))
    monkeypatch.setattr(
        analise,
        "LIMITES",
        analise.LIMITES.model_copy(update={"bytes_texto_das_paginas": teto}),
    )
    p, pedidos = cenario(
        TRECHO,
        grande,
        SOBRE,
        PRAZO,
        fits=(responder(OFERTA.nome, (1, "atende", PRAZO), (2, "atende", SOBRE)),),
    )
    assert p.preparar_analise().resultado.estado == "concluido"
    lidas, limpas, normalizadas = [], [], []
    ler, limpar, normalizar = (
        p.arm.ler_conteudo,
        analise_passos._preparar_extra,
        analise._textos_pagina,
    )
    monkeypatch.setattr(
        p.arm, "ler_conteudo", lambda ws, sha: lidas.append(sha) or ler(ws, sha)
    )
    monkeypatch.setattr(
        analise_passos,
        "_preparar_extra",
        lambda t: limpas.append(t) or limpar(t),
    )
    monkeypatch.setattr(
        analise, "_textos_pagina", lambda t: normalizadas.append(t) or normalizar(t)
    )
    assert p.avaliar_fit().resultado.estado == "concluido"
    assert limpas == [SOBRE, PRAZO]
    assert normalizadas == [TRECHO, SOBRE, PRAZO]
    assert len(pedidos) == 1 and "passa do teto" not in pedidos[0]
    assert [e for e, _ in p.tokens.eventos] == ["reservar", "confirmar"]
    # Cada página é lida uma vez; as duas citadas, mais uma ao gravar a evidência.
    assert sorted(Counter(lidas).values()) == [1, 1, 2, 2]


@pytest.mark.parametrize("no_teto", [False, True], ids=["com_espaco", "no_teto"])
def test_cada_pagina_e_lida_uma_vez_e_preparada_antes_da_proxima(monkeypatch, no_teto):
    if no_teto:
        monkeypatch.setattr(
            analise,
            "LIMITES",
            analise.LIMITES.model_copy(
                update={"bytes_texto_das_paginas": len(TRECHO.encode())}
            ),
        )
    p, _ = cenario(TRECHO, SOBRE, PRAZO)
    assert p.preparar_analise().resultado.estado == "concluido"
    passos = []
    ler, preparar = analise_passos.ler_pagina, analise_passos._preparar_texto
    monkeypatch.setattr(
        analise_passos,
        "ler_pagina",
        lambda url, html: passos.append(("ler", url[-1])) or ler(url, html),
    )
    monkeypatch.setattr(
        analise_passos,
        "_preparar_texto",
        lambda t: passos.append(("preparar", t)) or preparar(t),
    )
    assert p.avaliar_fit().resultado.estado == "concluido"
    esperado = [("ler", "0"), ("preparar", TRECHO)]
    if not no_teto:
        esperado += [("ler", "1"), ("preparar", SOBRE)]
        esperado += [("ler", "2"), ("preparar", PRAZO)]
    assert passos == esperado


def test_a_mesma_entrada_gera_a_mesma_chave_de_fit(monkeypatch):
    p, _ = cenario(TRECHO, SOBRE, PRAZO)
    p.preparar_analise()
    plano = p._plano()

    def chave(plano=plano, o=OFERTA):
        return analise_passos._chave_fit(p, plano, o, ())

    base = chave()
    assert chave() == base
    a, b, c = plano.snapshot_ids
    assert chave(replace(plano, snapshot_ids=(a, c, b))) != base
    assert chave(replace(plano, snapshot_ids=(a, b))) != base
    assert chave(o=replace(OFERTA, criterios=OFERTA.criterios[::-1])) != base
    monkeypatch.setattr(
        analise,
        "LIMITES",
        analise.LIMITES.model_copy(update={"bytes_texto_das_paginas": 59_999}),
    )
    assert chave() != base


def _muitas(quantas, criterios):
    return tuple(
        oferta(f"Oferta {i}", criterios, f"oferta-{i:02}") for i in range(quantas)
    )


@pytest.mark.parametrize(
    "ofertas",
    [_muitas(12, 10) + (oferta(criterios=1),), _muitas(31, 1)],
    ids=["121_criterios", "31_ofertas"],
)
def test_acima_do_limite_nao_chama_nem_reserva(ofertas):
    p, pedidos = cenario(TRECHO, ofertas=ofertas)
    avaliados = avaliar(p)
    assert pedidos == [] and p.tokens.eventos == []
    assert {c.registro_do_fit.codigo for c in avaliados} == {
        CodigoDaAnalise.CRITERIOS_DEMAIS
    }
    assert {c.fit.nota for c in avaliados} == {None}


def test_no_limite_faz_uma_chamada_e_uma_reserva():
    p, pedidos = cenario(TRECHO, ofertas=_muitas(12, 10))
    assert len(avaliar(p)) == 12
    assert len(pedidos) == 1
    assert [e for e, _ in p.tokens.eventos] == ["reservar", "confirmar"]


@pytest.mark.parametrize(
    ("minima", "atendidos", "roda"),
    [(5, 4, False), (5, 5, True), (7, 6, False), (7, 7, True)],
)
def test_a_proposta_roda_a_partir_da_nota_minima(minima, atendidos, roda):
    criterios = (
        (n, "atende" if n <= atendidos else "nao_atende", TRECHO) for n in range(1, 11)
    )
    p, _ = cenario(
        TRECHO,
        ofertas=(oferta(criterios=10),),
        fits=(responder("Oferta", *criterios),),
        nota_minima=minima,
    )
    avaliar(p)
    (sid,) = p.arm.dados.snapshot_ids
    p.registrar_cadastro()
    p.registrar_claims(sid)
    p.avaliar_cobertura()
    montagem = p.montar_oportunidade("oferta").conteudo
    assert montagem.entrada.fit.nota == atendidos
    propostas = [t for t, _ in p.tokens.pedidos if t == "proposta"]
    assert bool(propostas) is roda
    esperado = "proposta" if roda else CodigoDaAnalise.ABAIXO
    assert montagem.leitura.codigo_da_ia == esperado
