"""Validação do lote antes de gravar: cada recusa, com o motivo e sem eco (#112)."""

from typing import Any

import pytest

from catalogo_sintetico import cnpj_sintetico, estabelecimento, ponto_osm
from raio_x.catalogo import (
    LoteRecusado,
    Problema,
    validar_estabelecimentos,
    validar_pontos_osm,
)

CNPJ_SINTETICO = cnpj_sintetico(7)
CNPJ_COM_PONTUACAO = (
    f"{CNPJ_SINTETICO[:2]}.{CNPJ_SINTETICO[2:5]}.{CNPJ_SINTETICO[5:8]}"
    f"/{CNPJ_SINTETICO[8:12]}-{CNPJ_SINTETICO[12:]}"
)
OBRIGATORIOS = [
    "cnpj",
    "nome_empresarial",
    "cnae_principal",
    "natureza_juridica",
    "empresario_individual",
    "situacao_cadastral",
    "uf",
    "municipio_codigo",
    "municipio_nome",
    "precisao_geo",
    "situacao_decisao_cnae",
]


def _motivos(excecao: LoteRecusado) -> set[tuple[str, int | None, str | None]]:
    return {(p.codigo, p.linha, p.campo) for p in excecao.problemas}


def test_lote_valido_sai_normalizado_e_em_ordem_de_cnpj() -> None:
    lote = [
        estabelecimento(3, cnaes_secundarios=["7020400", "4789099", "7020400"]),
        estabelecimento(1),
    ]
    saida = validar_estabelecimentos(lote)
    assert [r["cnpj"] for r in saida] == sorted(r["cnpj"] for r in lote)
    assert saida[1]["cnaes_secundarios"] == ["4789099", "7020400"]


def test_lote_vazio_e_recusado() -> None:
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos([])
    assert _motivos(erro.value) == {("lote_vazio", None, None)}


def test_cnpj_repetido_cita_as_linhas_e_nao_o_valor() -> None:
    lote = [estabelecimento(1), estabelecimento(2), estabelecimento(1)]
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos(lote)
    assert _motivos(erro.value) == {("cnpj_repetido", 3, "cnpj")}
    assert cnpj_sintetico(1) not in str(erro.value)


CASOS_AUSENCIA = [
    (campo, ausencia)
    for campo in OBRIGATORIOS
    for ausencia in ("chave", "none", "vazio", "brancos")
    if campo != "empresario_individual" or ausencia in ("chave", "none")
]


@pytest.mark.parametrize(("campo", "ausencia"), CASOS_AUSENCIA)
def test_campo_obrigatorio_ausente_recusa_o_lote(campo: str, ausencia: str) -> None:
    registro = estabelecimento(1)
    if ausencia == "chave":
        del registro[campo]
    else:
        registro[campo] = {"none": None, "vazio": "", "brancos": "  "}[ausencia]
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos([estabelecimento(2), registro])
    codigos = {p.codigo for p in erro.value.problemas}
    assert codigos & {"campo_obrigatorio_ausente", "formato_invalido"}
    assert all(p.linha == 2 and p.campo == campo for p in erro.value.problemas)


@pytest.mark.parametrize(
    ("sobre", "codigo", "campo"),
    [
        ({"uf": "SP"}, "uf_fora_do_recorte", "uf"),
        ({"uf": "rj"}, "uf_fora_do_recorte", "uf"),
        ({"cnae_principal": "4711301"}, "cnae_fora_do_mapa", "cnae_principal"),
        ({"cnae_principal": "8630-5/03"}, "formato_invalido", "cnae_principal"),
        ({"cnaes_secundarios": ["abc"]}, "formato_invalido", "cnaes_secundarios"),
        ({"cnaes_secundarios": "4789099"}, "formato_invalido", "cnaes_secundarios"),
        ({"cnpj": CNPJ_SINTETICO[:13]}, "formato_invalido", "cnpj"),
        ({"cnpj": CNPJ_COM_PONTUACAO}, "formato_invalido", "cnpj"),
        ({"cnpj": int(CNPJ_SINTETICO)}, "formato_invalido", "cnpj"),
        ({"empresario_individual": "sim"}, "formato_invalido", "empresario_individual"),
        ({"nome_fantasia": 7}, "formato_invalido", "nome_fantasia"),
        (
            {"tipo_negocio_esperado": "outro"},
            "classificacao_divergente",
            "tipo_negocio_esperado",
        ),
        (
            {"tipo_negocio_esperado": "varejo"},
            "classificacao_divergente",
            "tipo_negocio_esperado",
        ),
        (
            {"tipo_negocio_esperado": None},
            "classificacao_divergente",
            "tipo_negocio_esperado",
        ),
        (
            {"situacao_decisao_cnae": "proposta"},
            "classificacao_divergente",
            "situacao_decisao_cnae",
        ),
        (
            {"situacao_decisao_cnae": "talvez"},
            "classificacao_divergente",
            "situacao_decisao_cnae",
        ),
        ({"precisao_geo": "exata"}, "valor_fora_do_dominio", "precisao_geo"),
        ({"precisao_geo": "indisponivel"}, "geografia_incoerente", "precisao_geo"),
        ({"latitude": None}, "geografia_incoerente", "latitude"),
        ({"longitude": None}, "geografia_incoerente", "longitude"),
        ({"latitude": 91.0}, "formato_invalido", "latitude"),
        ({"longitude": -181.0}, "formato_invalido", "longitude"),
        ({"latitude": float("nan")}, "formato_invalido", "latitude"),
        ({"latitude": "-22.1"}, "formato_invalido", "latitude"),
        ({"latitude": True}, "formato_invalido", "latitude"),
    ],
)
def test_recusas_do_estabelecimento_com_motivo_e_campo(
    sobre: dict[str, Any], codigo: str, campo: str
) -> None:
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos([estabelecimento(1, **sobre)])
    assert (codigo, 1, campo) in _motivos(erro.value)


def test_precisao_indisponivel_exige_coordenadas_vazias() -> None:
    ok = estabelecimento(1, precisao_geo="indisponivel", latitude=None, longitude=None)
    assert validar_estabelecimentos([ok])[0]["latitude"] is None


def test_recusa_nao_ecoa_o_valor_recebido() -> None:
    marcador = "valor-recusado-que-nao-pode-aparecer"
    lote = [estabelecimento(1, uf=marcador, cnae_principal=marcador, nome_fantasia=7)]
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos(lote)
    assert marcador not in str(erro.value)
    assert all(marcador not in repr(p) for p in erro.value.problemas)


def test_problemas_sao_acumulados_e_limitados() -> None:
    lote = [estabelecimento(n, uf="SP") for n in range(1, 80)]
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos(lote)
    assert len(erro.value.problemas) == 50
    assert erro.value.total_de_problemas == 79
    assert "79 problema(s)" in str(erro.value)


def test_contagem_completa_por_tabela_vai_alem_da_amostra_de_diagnosticos() -> None:
    # Dois problemas por linha, 39 linhas: 78 problemas, mas a amostra guarda só 50.
    lote = [estabelecimento(n, uf="SP", municipio_nome=None) for n in range(1, 40)]
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos(lote)
    assert len(erro.value.problemas) == LoteRecusado.MAX_PROBLEMAS
    contagem = erro.value.contagem["estabelecimento"]
    assert (contagem.problemas, contagem.linhas) == (78, 39)
    assert dict(contagem.por_codigo) == {
        "campo_obrigatorio_ausente": 39,
        "uf_fora_do_recorte": 39,
    }
    assert erro.value.total_de_problemas == contagem.problemas


def test_problema_sem_linha_conta_como_problema_e_nao_como_linha() -> None:
    erro = LoteRecusado([Problema("arquivo_ausente", "empresas")])
    contagem = erro.contagem["empresas"]
    assert (contagem.problemas, contagem.linhas) == (1, 0)
    assert dict(contagem.por_codigo) == {"arquivo_ausente": 1}


def test_entrada_que_nao_e_registro_e_recusada() -> None:
    with pytest.raises(LoteRecusado) as erro:
        validar_estabelecimentos([estabelecimento(1), "texto", None])  # type: ignore[list-item]
    assert _motivos(erro.value) == {
        ("registro_invalido", 2, None),
        ("registro_invalido", 3, None),
    }


# ---------------------------------------------------------------- pontos do OSM


def test_pontos_validos_saem_em_ordem_de_tipo_e_id() -> None:
    lote = [ponto_osm(2), ponto_osm(1), ponto_osm(3)]
    saida = validar_pontos_osm(lote)
    chaves = [(r["tipo_objeto"], r["osm_id"]) for r in saida]
    assert chaves == sorted(chaves)
    assert (
        saida[0]["etiquetas_json"] == '{"name":"Ponto Sintético 0003","shop":"books"}'
    )


def test_ponto_repetido_e_lote_vazio_recusados() -> None:
    with pytest.raises(LoteRecusado) as erro:
        validar_pontos_osm([ponto_osm(1), ponto_osm(1)])
    assert _motivos(erro.value) == {("ponto_repetido", 2, "osm_id")}
    with pytest.raises(LoteRecusado) as vazio:
        validar_pontos_osm([])
    assert _motivos(vazio.value) == {("lote_vazio", None, None)}


@pytest.mark.parametrize("campo", ["osm_id", "tipo_objeto", "latitude", "longitude"])
@pytest.mark.parametrize("ausencia", ["chave", "none"])
def test_ponto_com_campo_obrigatorio_ausente(campo: str, ausencia: str) -> None:
    registro = ponto_osm(1)
    if ausencia == "chave":
        del registro[campo]
    else:
        registro[campo] = None
    with pytest.raises(LoteRecusado) as erro:
        validar_pontos_osm([registro])
    assert _motivos(erro.value) == {("campo_obrigatorio_ausente", 1, campo)}


@pytest.mark.parametrize(
    ("sobre", "codigo", "campo"),
    [
        ({"osm_id": 0}, "formato_invalido", "osm_id"),
        ({"osm_id": "5"}, "formato_invalido", "osm_id"),
        ({"osm_id": True}, "formato_invalido", "osm_id"),
        ({"tipo_objeto": "area"}, "valor_fora_do_dominio", "tipo_objeto"),
        ({"uf": "SP"}, "uf_fora_do_recorte", "uf"),
        ({"latitude": 100.0}, "formato_invalido", "latitude"),
        ({"longitude": float("inf")}, "formato_invalido", "longitude"),
        ({"etiquetas": ["shop"]}, "formato_invalido", "etiquetas"),
        ({"etiquetas": {"shop": 1}}, "formato_invalido", "etiquetas"),
        ({"etiquetas": {"": "x"}}, "formato_invalido", "etiquetas"),
        ({"etiquetas": None}, "campo_obrigatorio_ausente", "etiquetas"),
        ({"nome": 3}, "formato_invalido", "nome"),
    ],
)
def test_recusas_do_ponto_osm(sobre: dict[str, Any], codigo: str, campo: str) -> None:
    with pytest.raises(LoteRecusado) as erro:
        validar_pontos_osm([ponto_osm(1, **sobre)])
    assert (codigo, 1, campo) in _motivos(erro.value)


def test_ponto_sem_nome_e_sem_uf_e_aceito() -> None:
    saida = validar_pontos_osm(
        [ponto_osm(5, nome=None, uf=None, municipio_codigo=None)]
    )
    assert saida[0]["nome"] is None and saida[0]["uf"] is None


def test_etiquetas_vazias_sao_aceitas() -> None:
    assert validar_pontos_osm([ponto_osm(1, etiquetas={})])[0]["etiquetas_json"] == "{}"
