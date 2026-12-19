"""Policy Gate (#151) ligado ao roteador da parte 1: uma fonte ou URL negada não paralisa o resto.

Adaptadores falsos, DNS falso e nenhum acesso à rede. O mesmo cenário roda com o avaliador
sintético da parte 1, que aprova tudo, para provar que sem o gate as pistas inseguras viram
Action (prova vermelho/verde do critério 1 da #151).
"""

from collections.abc import Iterable

from pistas_sinteticas import (
    CNPJ,
    MANIFESTO_AGREGADOR,
    MANIFESTO_RFB,
    OUTRO_SITE,
    PERFIL,
    SITE,
    AdaptadorFalso,
    AvaliadorSintetico,
    aresta,
)
from politica_sintetica import (
    FONTE_SITES,
    INTERNO,
    ResolvedorFalso,
    montar_gate,
    url,
)

from raio_x.pistas import (
    Action,
    Descarte,
    Edge,
    Manifesto,
    Motivo,
    Node,
    Relacao,
    Roteador,
    Roteamento,
)
from raio_x.pistas.politica import DIREITOS_PADRAO, Direitos, MotivoNegacao, PolicyGate

TIPOS_QUE_O_SITE_EMITE = ("cnpj", "perfil_plataforma", "url_canonica", "dominio")
CONTATO = url("https://www.example.com/contato")
PRIVADA = url("https://10.0.0.5/admin")
INTERNA = url("https://interno.example.com/painel")


def manifesto_de_sites(nome: str, tipo: str, capacidade: str) -> Manifesto:
    return Manifesto(
        nome=nome,
        accepts=(tipo,),
        emits=TIPOS_QUE_O_SITE_EMITE,
        capabilities=(capacidade,),
        custo=2,
        limite=20,
        politica=FONTE_SITES,
    )


M_SITE = manifesto_de_sites("leitor_site", "dominio", "ler_site")
M_PAGINA = manifesto_de_sites("leitor_pagina", "url_canonica", "ler_pagina")
M_LINKEDIN = Manifesto(
    nome="leitor_linkedin",
    accepts=("dominio",),
    emits=("dominio",),
    capabilities=("ler_perfil",),
    custo=1,
    limite=10,
    politica="LinkedIn",
)


def site_com_links_inseguros(acao: Action) -> Iterable[Edge]:
    """O site declara um CNPJ e aponta para um agregador, uma página sua e duas URLs internas."""
    if acao.recurso != SITE:
        return
    yield aresta(acao, M_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-1")
    yield aresta(acao, M_SITE, Relacao.LINKS_TO, SITE, PERFIL, "ev-2")
    for indice, destino in enumerate((CONTATO, PRIVADA, INTERNA), start=3):
        yield aresta(acao, M_SITE, Relacao.LINKS_TO, SITE, destino, f"ev-{indice}")


def adaptadores(*, com_linkedin: bool = False) -> dict[str, AdaptadorFalso]:
    conjunto = {
        "site": AdaptadorFalso(M_SITE, site_com_links_inseguros),
        "pagina": AdaptadorFalso(M_PAGINA),
        "rfb": AdaptadorFalso(MANIFESTO_RFB),
        "agregador": AdaptadorFalso(MANIFESTO_AGREGADOR),
    }
    if com_linkedin:
        conjunto["linkedin"] = AdaptadorFalso(M_LINKEDIN)
    return conjunto


def rotear(
    avaliador: object, sementes: Iterable[Node], conjunto: dict[str, AdaptadorFalso]
) -> Roteamento:
    roteador = Roteador(
        alvo="alvo_exemplo",
        adaptadores=list(conjunto.values()),
        avaliador=avaliador,  # type: ignore[arg-type]
        limite_de_acoes=50,
    )
    return roteador.executar(list(sementes))


def gate() -> PolicyGate:
    return montar_gate(ResolvedorFalso({"interno.example.com": [INTERNO]}))


def negadas(roteamento: Roteamento) -> dict[Node, str]:
    return {
        d.recurso: d.detalhe
        for d in roteamento.descartes
        if d.motivo == Motivo.POLITICA_NEGADA
    }


def test_url_insegura_e_fonte_restrita_nao_viram_action_e_o_resto_segue() -> None:
    conjunto = adaptadores()
    roteamento = rotear(gate(), [SITE], conjunto)

    assert {(a.acao, a.recurso) for a in roteamento.acoes} == {
        ("ler_site", SITE),
        ("consultar_cnpj", CNPJ),
        ("ler_pagina", CONTATO),
    }
    assert negadas(roteamento) == {
        PERFIL: MotivoNegacao.DESTINO_SEM_DIREITO,
        PRIVADA: MotivoNegacao.HOST_PRIVADO,
        INTERNA: MotivoNegacao.DNS_INTERNO,
    }
    # Quem foi negado nem chega ao adaptador; quem foi aprovado roda.
    assert conjunto["agregador"].chamadas == []
    assert [a.recurso for a in conjunto["pagina"].chamadas] == [CONTATO]
    assert [a.recurso for a in conjunto["rfb"].chamadas] == [CNPJ]
    assert roteamento.completo is True
    # A pista negada continua como aresta no grafo; só não vira Action.
    assert {a.para for a in roteamento.arestas} >= {PERFIL, PRIVADA, INTERNA}


def test_sem_o_gate_as_mesmas_pistas_viram_action() -> None:
    """Controle negativo: com o avaliador que aprova tudo, o cenário acima emite as Actions."""
    roteamento = rotear(AvaliadorSintetico(), [SITE], adaptadores())
    recursos = {a.recurso for a in roteamento.acoes}
    assert {PRIVADA, INTERNA, PERFIL} <= recursos
    assert negadas(roteamento) == {}


def test_fonte_bloqueada_na_semente_nao_paralisa_as_outras_capacidades() -> None:
    conjunto = adaptadores(com_linkedin=True)
    roteamento = rotear(gate(), [SITE], conjunto)
    # O LinkedIn aceita o mesmo tipo de nó que o leitor de sites, e é proibido.
    assert conjunto["linkedin"].chamadas == []
    assert negadas(roteamento)[SITE] == MotivoNegacao.DESTINO_SEM_DIREITO
    assert [a.acao for a in roteamento.acoes if a.recurso == SITE] == ["ler_site"]


def test_origem_sem_direito_nega_o_que_dela_vem_sem_parar_as_outras_fontes() -> None:
    tabela = {
        **DIREITOS_PADRAO,
        FONTE_SITES: Direitos("permitido", executar=True, repassar=False),
    }
    conjunto = adaptadores()
    # A RFB aponta outro site (OUTRO_SITE): esse caminho tem de seguir.
    conjunto["rfb"] = AdaptadorFalso(
        MANIFESTO_RFB,
        lambda acao: [aresta(acao, MANIFESTO_RFB, Relacao.DECLARA, CNPJ, OUTRO_SITE)],
    )
    roteamento = rotear(
        montar_gate(ResolvedorFalso({"interno.example.com": [INTERNO]}), tabela),
        [SITE, CNPJ],
        conjunto,
    )
    acoes = {(a.acao, a.recurso) for a in roteamento.acoes}
    assert ("ler_site", SITE) in acoes  # a semente é consultada
    assert ("consultar_cnpj", CNPJ) in acoes
    assert ("ler_site", OUTRO_SITE) in acoes  # o que a RFB apontou segue
    # Tudo o que o site apontou para outras fontes é negado pela origem.
    assert set(negadas(roteamento).values()) == {MotivoNegacao.ORIGEM_SEM_DIREITO}
    assert {PERFIL, PRIVADA, INTERNA, CONTATO} <= set(negadas(roteamento))


# -------------------------------------------------------------------- redirect
PAGINA_QUE_REDIRECIONA = url("https://example.com/saiba-mais")
SALTOS = {"https://example.com/saiba-mais": "https://example.com.br/oferta"}
SALTOS_INTERNOS = {"https://example.com/saiba-mais": "https://10.0.0.5/oferta"}


class Conector:
    """Conector falso: segue os redirects de uma tabela, com o aval do gate a cada salto."""

    def __init__(self, politica: PolicyGate | None, saltos: dict[str, str]) -> None:
        self.politica = politica
        self.saltos = saltos
        self.negacoes: list[str] = []

    def seguir(self, inicio: str) -> str | None:
        atual = inicio
        while atual in self.saltos:
            if self.politica is not None:
                decisao = self.politica.avaliar_redirect(atual, self.saltos[atual])
                if not decisao.aprovada:
                    self.negacoes.append(decisao.motivo)
                    return None
            atual = self.saltos[atual]
        return atual


def leitor_com_redirect(conector: Conector) -> AdaptadorFalso:
    def roteiro(acao: Action) -> Iterable[Edge]:
        final = conector.seguir(acao.recurso.valor)
        if final is not None and final != acao.recurso.valor:
            yield aresta(
                acao,
                M_PAGINA,
                Relacao.LINKS_TO,
                acao.recurso,
                url(final),
                "ev-redirect",
            )

    return AdaptadorFalso(M_PAGINA, roteiro)


def rotear_pagina(conector: Conector, avaliador: object) -> Roteamento:
    return rotear(
        avaliador,
        [PAGINA_QUE_REDIRECIONA],
        {"pagina": leitor_com_redirect(conector)},
    )


def test_redirect_para_outro_dominio_nao_vira_action_com_o_aval_do_conector() -> None:
    conector = Conector(gate(), SALTOS)
    roteamento = rotear_pagina(conector, gate())
    assert conector.negacoes == [MotivoNegacao.REDIRECT_PARA_FORA]
    assert [a.recurso for a in roteamento.acoes] == [PAGINA_QUE_REDIRECIONA]
    assert roteamento.arestas == ()


def test_redirect_para_endereco_interno_nao_vira_action_com_ou_sem_o_aval() -> None:
    # Com o aval no salto: o conector para.
    seguro = Conector(gate(), SALTOS_INTERNOS)
    roteamento = rotear_pagina(seguro, gate())
    assert seguro.negacoes == [MotivoNegacao.HOST_PRIVADO]
    assert len(roteamento.acoes) == 1
    # Sem o aval no salto: o conector reporta a URL final e o gate nega a pista (2ª barreira).
    ingenuo = Conector(None, SALTOS_INTERNOS)
    roteamento = rotear_pagina(ingenuo, gate())
    assert [a.recurso for a in roteamento.acoes] == [PAGINA_QUE_REDIRECIONA]
    assert negadas(roteamento) == {
        url("https://10.0.0.5/oferta"): MotivoNegacao.HOST_PRIVADO
    }


def test_sem_o_aval_do_salto_outro_dominio_vira_pista_nova() -> None:
    # Limite documentado: sem `avaliar_redirect` o roteador só vê a URL final, e um destino
    # público de outro domínio passa como pista nova, avaliada pelos direitos dele.
    ingenuo = Conector(None, SALTOS)
    roteamento = rotear_pagina(ingenuo, gate())
    assert url("https://example.com.br/oferta") in {a.recurso for a in roteamento.acoes}


def test_sem_o_gate_o_redirect_para_endereco_interno_vira_action() -> None:
    roteamento = rotear_pagina(Conector(None, SALTOS_INTERNOS), AvaliadorSintetico())
    assert url("https://10.0.0.5/oferta") in {a.recurso for a in roteamento.acoes}


def test_o_descarte_traz_o_motivo_do_gate_para_log_e_run_event() -> None:
    roteamento = rotear(gate(), [SITE], adaptadores())
    descarte = next(d for d in roteamento.descartes if d.recurso == PRIVADA)
    assert descarte == Descarte(
        Motivo.POLITICA_NEGADA, PRIVADA, MotivoNegacao.HOST_PRIVADO.value
    )


def test_mesma_entrada_mesma_saida() -> None:
    primeiro = rotear(gate(), [SITE], adaptadores())
    segundo = rotear(gate(), [SITE], adaptadores())
    assert primeiro == segundo
