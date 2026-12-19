"""Planner: catálogo sintético publicado no teste, resolução, escopo, paginação (#153)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from catalogo_sintetico import (
    FONTE_OSM,
    FONTE_RFB,
    arvore,
    cnpj_sintetico,
    estabelecimento,
    ponto_osm,
    todas_as_paginas,
)
from discovery_sintetico import (
    SITE_A,
    WS,
    AdaptadorFalso,
    ArmazenamentoFalso,
    candidato,
    pagina,
    plano,
)

from raio_x.catalogo import ParametroInvalido, VersaoCatalogo, abrir, publicar
from raio_x.discovery import (
    AdaptadorCatalogo,
    AdaptadorInvalido,
    CursorInvalido,
    Descoberta,
    Descobridor,
    FonteNaoAutorizada,
    ResolvedorDeEmpresas,
)
from raio_x.discovery import descoberta as modulo

N_RFB = 30
OSM_RJ = [
    n for n in range(1, 15) if n % 5
]  # `ponto_osm` deixa sem UF os múltiplos de 5


@pytest.fixture(scope="module")
def raiz(tmp_path_factory: pytest.TempPathFactory) -> Path:
    pasta = tmp_path_factory.mktemp("catalogo") / "catalogo"
    publicar(
        pasta,
        estabelecimentos=[
            estabelecimento(n, cnpj=cnpj_sintetico(n)) for n in range(1, N_RFB + 1)
        ],
        fonte_estabelecimentos=FONTE_RFB,
        pontos_osm=[
            ponto_osm(
                n, etiquetas={"amenity": "clinic"} if n % 2 == 0 else {"shop": "books"}
            )
            for n in range(1, 15)
        ],
        fonte_pontos_osm=FONTE_OSM,
    )
    return pasta


@pytest.fixture
def catalogo(raiz: Path) -> Iterator[VersaoCatalogo]:
    with abrir(raiz) as aberto:
        yield aberto


def _descobridor(
    catalogo: VersaoCatalogo,
    arm: ArmazenamentoFalso | None = None,
    *extras: AdaptadorFalso,
) -> Descobridor:
    resolvedor = ResolvedorDeEmpresas(arm or ArmazenamentoFalso(), WS)  # type: ignore[arg-type]
    return Descobridor([AdaptadorCatalogo(catalogo), *extras], resolvedor)  # type: ignore[list-item]


def _identidades(descoberta: object) -> list[str]:
    return [c.candidato.identidade for c in descoberta.candidatos]  # type: ignore[attr-defined]


def _essencial(d: Descoberta) -> tuple[object, ...]:
    """O resultado sem `lidos`: o lote muda quantas linhas o catálogo relê entre consultas."""
    return (d.candidatos, d.ambiguos, d.versoes, d.avisos, d.orcamento_esgotado)


def _rfb_direto(catalogo: VersaoCatalogo, **filtros: str) -> list[str]:
    itens = todas_as_paginas(catalogo.estabelecimentos, **filtros)
    return [f"cnpj:{e.cnpj}" for e in itens]


# ------------------------------------------------------------------ ponta a ponta
def test_issue_153_descobre_rfb_e_osm_do_catalogo_em_ordem_estavel(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
    rfb = [c for c in d.candidatos if c.candidato.fonte == "rfb"]
    osm = [c for c in d.candidatos if c.candidato.fonte == "osm"]
    assert len(rfb) == N_RFB
    assert len(osm) == len(OSM_RJ)
    assert d.candidatos == (*rfb, *osm)
    assert [c.candidato.cnpj for c in rfb] == sorted(c.candidato.cnpj for c in rfb)
    assert [c.candidato.chave for c in osm] == sorted(
        (c.candidato.chave for c in osm),
        key=lambda k: (k.split(":")[0], int(k.split(":")[1])),
    )
    assert d.versoes == (("catalogo", catalogo.versao),)
    assert d.contagens.lidos == N_RFB + len(OSM_RJ)
    assert (d.ambiguos, d.recusas, d.avisos, d.orcamento_esgotado) == (
        (),
        (),
        (),
        False,
    )
    assert all(c.resolucao.situacao == "nova" for c in d.candidatos)


def test_issue_153_empresa_sem_site_continua_candidata(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
    assert len(d.candidatos) == N_RFB + len(OSM_RJ)
    assert all(c.candidato.dominio is None for c in d.candidatos)


def test_issue_153_mesmo_plano_mesmo_hash_e_mesma_resposta(
    catalogo: VersaoCatalogo,
) -> None:
    primeiro = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
    outro_plano = plano(ufs=["RJ", "RJ"], meta=1000, orcamento=5000, texto="")
    segundo = _descobridor(catalogo).descobrir(outro_plano)
    assert plano(meta=1000, orcamento=5000).sha256 == outro_plano.sha256
    assert primeiro == segundo
    assert primeiro.plano_sha256 == outro_plano.sha256


# ------------------------------------------------------------------ filtros
def test_issue_153_filtro_de_cnae_so_traz_rfb_e_avisa_do_osm(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(cnaes=["4751201"]))
    assert _identidades(d) == _rfb_direto(catalogo, cnae="4751201")
    assert d.candidatos
    assert d.avisos == ("catalogo:osm_nao_consultado_com_cnae",)


def test_issue_153_varios_cnaes_sao_a_uniao_sem_repeticao(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(cnaes=["8630504", "4751201", "4751201"]))
    primeiro = _rfb_direto(catalogo, cnae="4751201")
    segundo = _rfb_direto(catalogo, cnae="8630504")
    esperado = primeiro + [c for c in segundo if c not in primeiro]
    assert _identidades(d) == esperado  # por combinação, na ordem do plano; CNPJ dentro
    assert len(set(esperado)) == len(esperado) == 12


def test_issue_153_municipio_e_tipo_valem_para_rfb_e_osm(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(
        plano(municipios=["9001"], tipos_negocio=["clinica"], meta=500)
    )
    rfb = _rfb_direto(catalogo, municipio_codigo="9001", tipo_negocio="clinica")
    osm = [
        f"osm:{p.tipo_objeto}:{p.osm_id}"
        for p in todas_as_paginas(catalogo.pontos_osm, municipio_codigo="9001")
        if p.etiquetas.get("amenity") == "clinic"
    ]
    assert rfb and osm
    assert _identidades(d) == rfb + sorted(
        osm, key=lambda k: (k.split(":")[1], int(k.split(":")[2]))
    )


def test_issue_153_texto_nao_e_aplicado_e_o_resultado_avisa(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(texto="qualquer coisa"))
    assert d.avisos == ("catalogo:filtro_nao_aplicado:texto",)
    assert d.candidatos


@pytest.mark.parametrize(
    ("mudanca", "motivo"),
    [
        ({"cnaes": ["1234567"]}, "CNAE"),
        ({"ufs": [" "]}, "uf"),
    ],
)
def test_issue_153_recusa_do_catalogo_chega_com_o_motivo(
    catalogo: VersaoCatalogo, mudanca: dict[str, list[str]], motivo: str
) -> None:
    with pytest.raises((ParametroInvalido, Exception), match=motivo):
        _descobridor(catalogo).descobrir(plano(**mudanca))


# ------------------------------------------------------------------ resolução e escopo
def _empresas_conhecidas() -> ArmazenamentoFalso:
    arm = ArmazenamentoFalso()
    arm.com_unidade(WS, cnpj_sintetico(2), "co-2", "es-2")  # CNPJ igual
    arm.com_company(
        WS, "co-3a", "Norte", cnpj_sintetico(3)[:8]
    )  # raiz com duas Companies
    arm.com_company(WS, "co-3b", "Sul", cnpj_sintetico(3)[:8])
    arm.com_company(WS, "co-4", "Outro nome", cnpj_sintetico(4)[:8])  # raiz com uma
    return arm


def test_issue_153_ambiguo_nao_e_promovido_em_nenhum_escopo(
    catalogo: VersaoCatalogo,
) -> None:
    for escopo in ("novas", "conhecidas", "ambas"):
        d = _descobridor(catalogo, _empresas_conhecidas()).descobrir(
            plano(cnaes=[], ufs=["RJ"], escopo=escopo, meta=1000, orcamento=5000)
        )
        assert f"cnpj:{cnpj_sintetico(3)}" not in _identidades(d)
        (ambiguo,) = d.ambiguos
        assert ambiguo.candidato.cnpj == cnpj_sintetico(3)
        assert ambiguo.resolucao.company_ids == ("co-3a", "co-3b")


def test_issue_153_escopo_separa_novas_de_conhecidas(
    catalogo: VersaoCatalogo,
) -> None:
    def descobrir(escopo: str) -> object:
        return _descobridor(catalogo, _empresas_conhecidas()).descobrir(
            plano(escopo=escopo, meta=1000, orcamento=5000)
        )

    conhecidas = _identidades(descobrir("conhecidas"))
    novas = _identidades(descobrir("novas"))
    ambas = _identidades(descobrir("ambas"))
    assert conhecidas == [f"cnpj:{cnpj_sintetico(2)}", f"cnpj:{cnpj_sintetico(4)}"]
    assert set(novas) | set(conhecidas) == set(ambas)
    assert not set(novas) & set(conhecidas)
    assert len(ambas) == N_RFB - 1 + len(OSM_RJ)  # só o ambíguo fica de fora
    d = descobrir("novas")
    assert d.contagens.fora_do_escopo == 2  # type: ignore[attr-defined]


def test_issue_153_conhecida_traz_company_e_unidade(catalogo: VersaoCatalogo) -> None:
    d = _descobridor(catalogo, _empresas_conhecidas()).descobrir(
        plano(escopo="conhecidas")
    )
    igual, raiz = d.candidatos
    assert (igual.resolucao.company_ids, igual.resolucao.establishment_id) == (
        ("co-2",),
        "es-2",
    )
    assert (raiz.resolucao.company_ids, raiz.resolucao.establishment_id) == (
        ("co-4",),
        None,
    )


def test_issue_153_exclusoes_do_plano_sao_descartadas(catalogo: VersaoCatalogo) -> None:
    sem = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
    excluidos = [f"cnpj:{cnpj_sintetico(1)}", "osm:way:5001"]
    d = _descobridor(catalogo).descobrir(
        plano(meta=1000, orcamento=5000, exclusoes=excluidos)
    )
    assert d.contagens.excluidos == 2
    assert set(_identidades(sem)) - set(_identidades(d)) == set(excluidos)


# ------------------------------------------------------------------ deduplicação entre fontes
def test_issue_153_mesmo_cnpj_em_duas_fontes_vira_um_candidato(
    catalogo: VersaoCatalogo,
) -> None:
    outra = candidato(
        2, fonte="osm", chave="node:77", dominio=SITE_A, nome="Outro nome"
    )
    extra = AdaptadorFalso("fonte_b", ("osm",), [pagina(outra)])
    d = _descobridor(catalogo, None, extra).descobrir(plano(meta=1000, orcamento=5000))
    unico = [c.candidato for c in d.candidatos if c.candidato.cnpj == cnpj_sintetico(2)]
    assert len(unico) == 1
    assert unico[0].dominio == "example.com"
    assert unico[0].fonte == "rfb"
    assert [o.fonte for o in unico[0].origens] == ["osm", "rfb"]
    assert d.contagens.duplicados == 1
    assert len(d.candidatos) == N_RFB + len(OSM_RJ)


def test_issue_153_nome_ou_dominio_iguais_nao_fundem() -> None:
    a = candidato(1, nome="Igual", dominio=SITE_A)
    b = candidato(2, nome="Igual", dominio=SITE_A)
    sem_cnpj = candidato(
        3, cnpj=None, fonte="osm", chave="node:1", nome="Igual", dominio=SITE_A
    )
    adaptador = AdaptadorFalso("so_fake", ("rfb", "osm"), [pagina(a, b, sem_cnpj)])
    arm = ArmazenamentoFalso()
    arm.com_company(WS, "co-igual", "Igual", None)
    d = Descobridor([adaptador], ResolvedorDeEmpresas(arm, WS)).descobrir(
        plano(texto="x")
    )  # type: ignore[list-item,arg-type]
    assert len(d.candidatos) == 3
    assert {c.resolucao.situacao for c in d.candidatos} == {"nova"}
    assert d.contagens.duplicados == 0


# ------------------------------------------------------------------ fonte restrita
def test_issue_153_fonte_restrita_nao_e_consultada(catalogo: VersaoCatalogo) -> None:
    restrita = AdaptadorFalso("busca", ("busca_brave",), falha_se_chamado=True)
    bom = AdaptadorFalso("outro", ("osm",), [pagina(candidato(1, fonte="osm"))])
    resolvedor = ResolvedorDeEmpresas(ArmazenamentoFalso(), WS)  # type: ignore[arg-type]
    descobridor = Descobridor([bom, restrita], resolvedor)  # type: ignore[list-item]
    with pytest.raises(FonteNaoAutorizada, match="busca_brave"):
        descobridor.descobrir(plano(texto="x"))
    assert bom.chamadas == []  # nenhum adaptador é consultado quando um é recusado


def test_issue_153_candidato_de_fonte_fora_da_politica_do_adaptador() -> None:
    adaptador = AdaptadorFalso("so_osm", ("osm",), [pagina(candidato(1, fonte="rfb"))])
    resolvedor = ResolvedorDeEmpresas(ArmazenamentoFalso(), WS)  # type: ignore[arg-type]
    with pytest.raises(FonteNaoAutorizada, match="source_policy"):
        Descobridor([adaptador], resolvedor).descobrir(plano(texto="x"))  # type: ignore[list-item]


# ------------------------------------------------------------------ paginação e idempotência
def test_issue_153_paginas_cobrem_o_resultado_sem_repetir(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
    itens, apos, paginas = [], None, 0
    while True:
        p = d.pagina(5, apos)
        assert len(p.itens) <= 5
        assert p.total == len(d.candidatos)
        itens.extend(p.itens)
        paginas += 1
        apos = p.proximo
        if apos is None:
            break
    assert tuple(itens) == d.candidatos
    assert paginas == -(-len(d.candidatos) // 5)


def test_issue_153_mesmas_paginas_para_o_mesmo_plano_e_a_mesma_versao(
    catalogo: VersaoCatalogo,
) -> None:
    def paginas() -> list[object]:
        d = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
        saida, apos = [], None
        while True:
            p = d.pagina(7, apos)
            saida.append(p)
            apos = p.proximo
            if apos is None:
                return saida

    assert paginas() == paginas()


def test_issue_153_lote_pequeno_do_adaptador_da_o_mesmo_resultado(
    catalogo: VersaoCatalogo, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = plano(cnaes=["4751201", "8630504"], meta=1000, orcamento=5000)
    grande = _descobridor(catalogo).descobrir(p)
    monkeypatch.setattr(modulo, "TAMANHO_LOTE", 3)
    pequeno = _descobridor(catalogo).descobrir(p)
    assert _essencial(pequeno) == _essencial(grande)
    sem_cnae = plano(meta=1000, orcamento=5000)
    assert _descobridor(catalogo).descobrir(sem_cnae).candidatos
    monkeypatch.setattr(modulo, "TAMANHO_LOTE", 200)
    assert _descobridor(catalogo).descobrir(sem_cnae) == _descobridor(
        catalogo
    ).descobrir(sem_cnae)


def test_issue_153_lote_pequeno_percorre_rfb_e_osm_sem_perder_nem_repetir(
    catalogo: VersaoCatalogo, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = plano(tipos_negocio=["clinica", "ecommerce"], meta=1000, orcamento=5000)
    grande = _descobridor(catalogo).descobrir(p)
    monkeypatch.setattr(modulo, "TAMANHO_LOTE", 4)
    assert _essencial(_descobridor(catalogo).descobrir(p)) == _essencial(grande)
    assert len(grande.candidatos) > 4 * 3


def test_issue_153_descobrir_nao_grava_no_workspace_nem_no_catalogo(
    catalogo: VersaoCatalogo, raiz: Path
) -> None:
    arm = _empresas_conhecidas()
    antes = (dict(arm.estabelecimentos), list(arm.companies), arvore(raiz))
    p = plano(meta=1000, orcamento=5000)
    primeiro = _descobridor(catalogo, arm).descobrir(p)
    segundo = _descobridor(catalogo, arm).descobrir(p)
    assert primeiro == segundo
    assert (dict(arm.estabelecimentos), list(arm.companies), arvore(raiz)) == antes
    assert set(arm.chamadas) == {
        "obter_estabelecimento_por_cnpj",
        "listar_companies_da_raiz",
    }


def test_issue_153_cursor_de_outro_plano_ou_de_outro_estado_e_recusado(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
    outro = _descobridor(catalogo).descobrir(
        plano(tipos_negocio=["saas"], meta=1000, orcamento=5000)
    )
    cursor = d.pagina(3).proximo
    assert cursor is not None
    with pytest.raises(CursorInvalido, match="outro plano"):
        outro.pagina(3, cursor)
    arm = ArmazenamentoFalso()
    p = plano(escopo="novas", meta=1000, orcamento=5000)
    antes = _descobridor(catalogo, arm).descobrir(p)
    cursor_antes = antes.pagina(3).proximo
    arm.com_unidade(WS, cnpj_sintetico(1), "co-1", "es-1")  # o Workspace mudou
    depois = _descobridor(catalogo, arm).descobrir(p)
    with pytest.raises(CursorInvalido, match="estado do Workspace"):
        depois.pagina(3, cursor_antes)


@pytest.mark.parametrize(
    "cursor",
    ["", "x", "1.2", "0123456789abcdef", "0123456789abcdef.", "0123456789abcdef.-1", 5],
)
def test_issue_153_cursor_malformado_e_recusado(
    catalogo: VersaoCatalogo, cursor: object
) -> None:
    d = _descobridor(catalogo).descobrir(plano())
    with pytest.raises(CursorInvalido, match="malformado"):
        d.pagina(3, cursor)  # type: ignore[arg-type]


def test_issue_153_cursor_alem_do_fim_e_tamanho_invalido(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano())
    with pytest.raises(CursorInvalido, match="além do fim"):
        d.pagina(3, f"{d.impressao}.{len(d.candidatos) + 1}")
    assert d.pagina(3, f"{d.impressao}.{len(d.candidatos)}").itens == ()
    for tamanho in (0, -1, 1001, True, 1.5, "3"):
        with pytest.raises(CursorInvalido, match="tamanho"):
            d.pagina(tamanho)  # type: ignore[arg-type]


# ------------------------------------------------------------------ meta e orçamento
def test_issue_153_meta_para_a_leitura_e_mantem_o_prefixo(
    catalogo: VersaoCatalogo,
) -> None:
    completo = _descobridor(catalogo).descobrir(plano(meta=1000, orcamento=5000))
    curto = _descobridor(catalogo).descobrir(plano(meta=5, orcamento=5000))
    assert curto.candidatos == completo.candidatos[:5]
    assert curto.orcamento_esgotado is False


def test_issue_153_orcamento_esgotado_e_declarado(catalogo: VersaoCatalogo) -> None:
    excluidos = [f"cnpj:{cnpj_sintetico(n)}" for n in (1, 2, 3)]
    d = _descobridor(catalogo).descobrir(
        plano(meta=40, orcamento=40, exclusoes=excluidos)
    )
    assert d.orcamento_esgotado is True
    assert d.contagens.lidos == 40
    assert d.contagens.excluidos == 3
    assert len(d.candidatos) < 40


def test_issue_153_orcamento_gasto_pelo_primeiro_adaptador_nao_consulta_o_segundo() -> (
    None
):
    primeiro = AdaptadorFalso(
        "a_primeiro", ("rfb",), [pagina(candidato(1), candidato(2), candidato(1))]
    )
    segundo = AdaptadorFalso("b_segundo", ("osm",), [pagina(candidato(3, fonte="osm"))])
    resolvedor = ResolvedorDeEmpresas(ArmazenamentoFalso(), WS)  # type: ignore[arg-type]
    d = Descobridor([segundo, primeiro], resolvedor).descobrir(  # type: ignore[list-item]
        plano(texto="x", meta=3, orcamento=3)
    )
    assert d.orcamento_esgotado is True
    assert segundo.chamadas == []
    assert len(d.candidatos) == 2
    assert d.contagens.duplicados == 1


def test_issue_153_orcamento_vale_para_o_total_das_consultas(
    catalogo: VersaoCatalogo,
) -> None:
    dois = ["9001", "9002"]
    d = _descobridor(catalogo).descobrir(plano(municipios=dois, meta=1, orcamento=1))
    assert (d.contagens.lidos, len(d.candidatos), d.orcamento_esgotado) == (1, 1, False)
    d = _descobridor(catalogo).descobrir(plano(municipios=dois, meta=2, orcamento=2))
    assert (d.contagens.lidos, len(d.candidatos), d.orcamento_esgotado) == (2, 2, False)
    primeiro = _rfb_direto(catalogo, municipio_codigo="9001")[0]
    d = _descobridor(catalogo).descobrir(
        plano(municipios=dois, meta=2, orcamento=2, exclusoes=[primeiro])
    )
    assert (d.contagens.lidos, len(d.candidatos), d.orcamento_esgotado) == (2, 1, True)


@pytest.mark.parametrize("orcamento", [1, 2, 3, 5, 8, 13, 29, 30, 31, 44, 100])
def test_issue_153_lidos_nunca_passa_do_orcamento(
    catalogo: VersaoCatalogo, orcamento: int
) -> None:
    p = plano(municipios=["9001", "9002"], meta=orcamento, orcamento=orcamento)
    d = _descobridor(catalogo).descobrir(p)
    assert d.contagens.lidos <= orcamento
    if d.orcamento_esgotado:
        assert d.contagens.lidos == orcamento
        assert len(d.candidatos) < orcamento


def test_issue_153_meta_atingida_no_mesmo_lote_nao_sinaliza_esgotamento(
    catalogo: VersaoCatalogo,
) -> None:
    d = _descobridor(catalogo).descobrir(plano(meta=3, orcamento=50))
    assert len(d.candidatos) == 3
    assert d.orcamento_esgotado is False
    assert 3 <= d.contagens.lidos <= 50  # o lote inteiro conta, mesmo sem usar tudo


def test_issue_153_adaptador_que_le_alem_do_limite_e_recusado() -> None:
    a = AdaptadorFalso("a", ("rfb",), [pagina(candidato(1), candidato(2), lidos=4)])
    with pytest.raises(AdaptadorInvalido, match="limite pedido"):
        _executar(a, meta=1, orcamento=3)


# ------------------------------------------------------------------ contrato do adaptador
def _executar(*adaptadores: AdaptadorFalso, **sobre: object) -> object:
    resolvedor = ResolvedorDeEmpresas(ArmazenamentoFalso(), WS)  # type: ignore[arg-type]
    return Descobridor(list(adaptadores), resolvedor).descobrir(  # type: ignore[arg-type]
        plano(texto="x", **sobre)
    )


def test_issue_153_versao_que_muda_no_meio_e_recusada() -> None:
    a = AdaptadorFalso(
        "a",
        ("rfb",),
        [pagina(candidato(1), proximo="p1"), pagina(candidato(2), versao="v2")],
    )
    with pytest.raises(AdaptadorInvalido, match="versão da fonte mudou"):
        _executar(a)


def test_issue_153_cursor_que_nao_avanca_e_recusado() -> None:
    a = AdaptadorFalso(
        "a",
        ("rfb",),
        [pagina(candidato(1), proximo="p1"), pagina(candidato(2), proximo="p1")],
    )
    with pytest.raises(AdaptadorInvalido, match="não avançou"):
        _executar(a)


def test_issue_153_adaptador_sem_progresso_para_pelo_orcamento() -> None:
    a = AdaptadorFalso("a", ("rfb",), [pagina(proximo=f"p{i}") for i in range(10)])
    with pytest.raises(AdaptadorInvalido, match="não avança"):
        _executar(a, meta=1, orcamento=3)
    assert len(a.chamadas) == 3


def test_issue_153_pagina_com_lidos_menor_que_os_itens_e_recusada() -> None:
    a = AdaptadorFalso("a", ("rfb",), [pagina(candidato(1), candidato(2), lidos=1)])
    with pytest.raises(AdaptadorInvalido, match="incoerente"):
        _executar(a)


def test_issue_153_nomes_de_adaptador_repetidos_sao_recusados() -> None:
    a = AdaptadorFalso("igual", ("rfb",), [pagina()])
    b = AdaptadorFalso("igual", ("osm",), [pagina()])
    with pytest.raises(AdaptadorInvalido, match="mesmo nome"):
        _executar(a, b)
    assert a.chamadas == [] and b.chamadas == []


def test_issue_153_registro_que_nao_normaliza_e_contado_nao_calado() -> None:
    a = AdaptadorFalso(
        "a", ("rfb",), [pagina("registro ruim", candidato(1), "outro ruim")]
    )
    d = _executar(a)
    assert len(d.candidatos) == 1  # type: ignore[attr-defined]
    assert d.contagens.recusados == 2  # type: ignore[attr-defined]
    assert {(r.adaptador, r.codigo) for r in d.recusas} == {  # type: ignore[attr-defined]
        ("a", "registro_nao_normalizado")
    }


def test_issue_153_meta_atingida_nao_consulta_o_adaptador_seguinte() -> None:
    primeiro = AdaptadorFalso("a_primeiro", ("rfb",), [pagina(candidato(1))])
    segundo = AdaptadorFalso("b_segundo", ("osm",), [pagina(candidato(2, fonte="osm"))])
    d = _executar(segundo, primeiro, meta=1, orcamento=10)
    assert len(d.candidatos) == 1  # type: ignore[attr-defined]
    assert segundo.chamadas == []
    assert d.orcamento_esgotado is False  # type: ignore[attr-defined]


def test_issue_153_recusas_guardadas_tem_teto() -> None:
    ruins = ["ruim"] * 60
    a = AdaptadorFalso("a", ("rfb",), [pagina(*ruins)])
    d = _executar(a, meta=1, orcamento=100)
    assert d.contagens.recusados == 60  # type: ignore[attr-defined]
    assert len(d.recusas) == 50  # type: ignore[attr-defined]


def test_issue_153_filtro_que_o_adaptador_nao_aplica_vira_aviso() -> None:
    a = AdaptadorFalso("a", ("rfb",), [pagina()], filtros=frozenset({"ufs"}))
    d = _executar(a, ufs=["RJ"], cnaes=["4751201"])
    assert d.avisos == ("a:filtro_nao_aplicado:cnaes", "a:filtro_nao_aplicado:texto")  # type: ignore[attr-defined]


def test_issue_153_plano_que_nao_e_query_plan_e_recusado(
    catalogo: VersaoCatalogo,
) -> None:
    with pytest.raises(TypeError):
        _descobridor(catalogo).descobrir({"meta": 1})  # type: ignore[arg-type]


# ------------------------------------------------------------------ adaptador do catálogo
def test_issue_153_cursor_estranho_no_adaptador_do_catalogo_e_recusado(
    catalogo: VersaoCatalogo,
) -> None:
    adaptador = AdaptadorCatalogo(catalogo)
    for cursor in ("rfb:123", "osm:foo", "xx", "osm:0:node:0", "rfb:0:123"):
        with pytest.raises(CursorInvalido):
            adaptador.discover(plano(), limite=3, apos=cursor)


def test_issue_153_cursor_de_outra_combinacao_ou_de_outro_plano_e_recusado(
    catalogo: VersaoCatalogo,
) -> None:
    adaptador = AdaptadorCatalogo(catalogo)
    for cursor in ("rfb:1:", "osm:1:", "rfb:99:"):  # o plano tem uma só combinação
        with pytest.raises(CursorInvalido, match="deste plano"):
            adaptador.discover(plano(), limite=3, apos=cursor)
    com_cnae = plano(cnaes=["4751201"])
    with pytest.raises(CursorInvalido, match="não é do adaptador"):
        adaptador.discover(com_cnae, limite=3, apos="osm:0:")


def test_issue_153_cada_pagina_do_adaptador_respeita_o_limite(
    catalogo: VersaoCatalogo,
) -> None:
    adaptador = AdaptadorCatalogo(catalogo)
    p = plano(municipios=["9001", "9002"])
    apos, lidos, paginas = None, 0, 0
    while True:
        pg = adaptador.discover(p, limite=5, apos=apos)
        assert pg.lidos <= 5
        lidos += pg.lidos
        paginas += 1
        apos = pg.proximo
        if apos is None:
            break
    assert lidos == N_RFB + len(OSM_RJ)
    assert paginas >= (N_RFB + len(OSM_RJ)) / 5


def test_issue_153_registro_de_tipo_desconhecido_nao_normaliza(
    catalogo: VersaoCatalogo,
) -> None:
    from raio_x.discovery import CandidatoInvalido

    with pytest.raises(CandidatoInvalido, match="tipo desconhecido"):
        AdaptadorCatalogo(catalogo).normalize(object())


def test_issue_153_adaptador_do_catalogo_declara_fontes_e_filtros(
    catalogo: VersaoCatalogo,
) -> None:
    adaptador = AdaptadorCatalogo(catalogo)
    assert adaptador.source_policy() == ("rfb", "osm")
    assert adaptador.capabilities().filtros == {
        "ufs",
        "municipios",
        "cnaes",
        "tipos_negocio",
    }
