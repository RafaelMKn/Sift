"""GET /api/empresas (#322): filtros, contagem, ordem estável e cursor."""

import json

import pytest
from base_sintetica import (
    AGORA,
    CNPJ_FILIAL,
    CNPJ_MATRIZ,
    CNPJ_RAIZ,
    CPF_SINTETICO,
    MASCARA,
    OUTRO_WS,
    POLITICA_RESTRITA,
    Base,
    company,
    unidade,
)

from raio_x.empresas import Alvo

pytestmark = pytest.mark.integracao


def pedir(cliente, **filtros):
    r = cliente.get("/api/empresas", params=filtros)
    assert r.status_code == 200, r.text
    return r.json()


def nomes(pagina):
    return [x["nome"]["valor"] for x in pagina["itens"]]


def paginas(cliente, tamanho, **filtros):
    """Percorre até o fim e devolve as páginas."""
    todas, apos = [], None
    for _ in range(50):  # um cursor que não anda falha em vez de prender o teste
        extra = {} if apos is None else {"apos": apos}
        pagina = pedir(cliente, tamanho=tamanho, **filtros, **extra)
        todas.append(pagina)
        apos = pagina["proximo"]
        if apos is None:
            return todas
    raise AssertionError("o cursor não chegou ao fim em 50 páginas")


def popular(base):
    """Cinco empresas: SP ativa (rfb), RJ baixada (rfb), SP ativa (osm), sem leitura e duas unidades."""
    a = base.empresa("Ábaco Sintético")
    base.ler(company(a), uf="SP", municipio_nome="Campinas", situacao_cadastral="ATIVA")
    b = base.empresa("bruma Exemplo")
    base.ler(
        company(b), uf="RJ", municipio_nome="Niterói", situacao_cadastral="baixada"
    )
    c = base.empresa("Cacto Exemplo")
    base.ler(
        company(c), "osm", uf="sp", municipio_nome="Santos", situacao_cadastral="ativa"
    )
    d = base.empresa("Duna Exemplo")
    e = base.empresa("Eco Exemplo", cnpj_raiz=CNPJ_RAIZ)
    matriz = base.unidade(e, cnpj_completo=CNPJ_MATRIZ)
    filial = base.unidade(e, cnpj_completo=CNPJ_FILIAL)
    base.ler(unidade(matriz), uf="MG", municipio_nome="Uberaba")
    base.ler(unidade(filial), uf="RJ", municipio_nome="Niterói")
    base.empresas.registrar_alias(
        base.ws, Alvo("company", d), "Areal Fantasia", "nome_fantasia"
    )
    return a, b, c, d, e


def test_base_vazia_responde_lista_vazia_e_nao_erro(cliente):
    assert pedir(cliente) == {
        "itens": [],
        "proximo": None,
        "total": 0,
        "total_na_base": 0,
        "opcoes": {"ufs": [], "municipios": [], "situacoes": [], "origens": []},
    }


def test_ordem_ignora_acento_e_caixa_e_as_opcoes_vem_do_que_existe(base, cliente):
    popular(base)
    pagina = pedir(cliente)
    assert nomes(pagina) == [
        "Ábaco Sintético",
        "bruma Exemplo",
        "Cacto Exemplo",
        "Duna Exemplo",
        "Eco Exemplo",
    ]
    assert (pagina["total"], pagina["total_na_base"]) == (5, 5)
    assert pagina["opcoes"] == {
        "ufs": ["MG", "RJ", "SP"],
        "municipios": ["Campinas", "Niterói", "Santos", "Uberaba"],
        "situacoes": ["ativa", "baixada"],
        "origens": ["osm", "rfb"],
    }


@pytest.mark.parametrize(
    ("filtros", "esperado"),
    [
        ({"q": "abaco"}, ["Ábaco Sintético"]),
        ({"q": "EXEMPLO bruma"}, ["bruma Exemplo"]),
        ({"q": "areal"}, ["Duna Exemplo"]),  # apelido
        ({"q": "abaco exemplo"}, []),  # palavras de empresas diferentes
        ({"q": "15.740.317"}, ["Eco Exemplo"]),
        ({"q": "15.740.317/0002-12"}, ["Eco Exemplo"]),  # CNPJ da filial
        ({"q": "\u0301"}, []),  # só um acento solto: não é busca vazia
        ({"q": "740317"}, []),  # meio do CNPJ não é começo
        ({"uf": "SP"}, ["Ábaco Sintético", "Cacto Exemplo"]),
        ({"uf": "rj"}, ["bruma Exemplo", "Eco Exemplo"]),  # empresa e unidade
        ({"uf": "AC"}, []),
        ({"municipio": "niteroi"}, ["bruma Exemplo", "Eco Exemplo"]),
        ({"municipio": "Niter"}, []),  # nome inteiro
        ({"situacao": "ativa"}, ["Ábaco Sintético", "Cacto Exemplo"]),
        ({"situacao": "inapta"}, []),
        ({"origem": "osm"}, ["Cacto Exemplo"]),
        ({"origem": "outra"}, []),
        ({"uf": "SP", "origem": "rfb"}, ["Ábaco Sintético"]),
        ({"uf": "  ", "q": ""}, None),  # vazio é o mesmo que sem filtro
    ],
)
def test_filtro_devolve_so_quem_atende_e_a_contagem_bate(
    base, cliente, filtros, esperado
):
    popular(base)
    pagina = pedir(cliente, **filtros)
    if esperado is None:
        assert pagina == pedir(cliente)
        return
    assert nomes(pagina) == esperado
    assert (pagina["total"], pagina["total_na_base"]) == (len(esperado), 5)
    # A mesma contagem, percorrendo uma por uma.
    uma_a_uma = paginas(cliente, 1, **filtros)
    assert [n for p in uma_a_uma for n in nomes(p)] == esperado
    assert {p["total"] for p in uma_a_uma} == {len(esperado)}


def test_paginacao_com_inclusao_no_meio_nao_repete_nem_pula(base, cliente):
    for letra in "BDFHJ":
        base.empresa(f"{letra} Exemplo")
    primeira = pedir(cliente, tamanho=2)
    assert nomes(primeira) == ["B Exemplo", "D Exemplo"]
    base.empresa("A Exemplo")  # antes do que já foi entregue
    base.empresa("C Exemplo")  # entre dois já entregues
    base.empresa("G Exemplo")  # ainda por entregar
    segunda = pedir(cliente, tamanho=2, apos=primeira["proximo"])
    terceira = pedir(cliente, tamanho=2, apos=segunda["proximo"])
    assert nomes(segunda) + nomes(terceira) == [
        "F Exemplo",
        "G Exemplo",
        "H Exemplo",
        "J Exemplo",
    ]
    assert terceira["proximo"] is None
    assert terceira["total"] == 8
    # Do começo, as oito aparecem uma vez cada.
    assert [n for p in paginas(cliente, 3) for n in nomes(p)] == [
        f"{x} Exemplo" for x in "ABCDFGHJ"
    ]


def test_nomes_iguais_tem_ordem_estavel_e_nenhum_se_perde_entre_paginas(base, cliente):
    ids = {base.empresa("Homônima Exemplo") for _ in range(5)}
    vistos = [x["company_id"] for p in paginas(cliente, 2) for x in p["itens"]]
    assert vistos == sorted(ids)
    assert vistos == [x["company_id"] for p in paginas(cliente, 2) for x in p["itens"]]


def test_ultima_pagina_exata_nao_oferece_outra(base, cliente):
    for n in range(4):
        base.empresa(f"Empresa {n}")
    assert [len(p["itens"]) for p in paginas(cliente, 2)] == [2, 2]
    assert [len(p["itens"]) for p in paginas(cliente, 4)] == [4]


@pytest.mark.parametrize(
    ("params", "codigo"),
    [
        ({"tamanho": 0}, "cursor_invalido"),
        ({"tamanho": 101}, "cursor_invalido"),
        ({"tamanho": "marcador"}, "parametro_invalido"),
        ({"apos": "marcador"}, "cursor_invalido"),
        ({"apos": ""}, "cursor_invalido"),
        ({"uf": "ZZ"}, "filtro_invalido"),
        ({"q": "marcador" * 26}, "filtro_invalido"),
        ({"municipio": "marcador" * 26}, "filtro_invalido"),
        ({"situacao": "marcador" * 26}, "filtro_invalido"),
        ({"origem": "marcador" * 26}, "filtro_invalido"),
    ],
)
def test_parametro_invalido_e_recusado_com_o_motivo_e_sem_repetir_o_valor(
    base, cliente, params, codigo
):
    popular(base)
    r = cliente.get("/api/empresas", params=params)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, codigo)
    assert "marcador" not in r.text
    assert "ZZ" not in r.text


def test_limites_validos_de_tamanho_e_de_texto(base, cliente):
    popular(base)
    assert len(pedir(cliente, tamanho=1)["itens"]) == 1
    assert len(pedir(cliente, tamanho=100)["itens"]) == 5
    assert pedir(cliente, q="x" * 200)["total"] == 0


def test_outro_workspace_nao_aparece_na_lista_nas_opcoes_nem_no_cursor(
    base, cliente, tmp_path
):
    base.empresa("Minha Exemplo")
    with Base(tmp_path / "saida", ws=OUTRO_WS) as alheia:
        id_ = alheia.empresa("Alheia Exemplo")
        alheia.ler(company(id_), "osm", uf="BA", municipio_nome="Ilhéus")
    pagina = pedir(cliente)
    assert nomes(pagina) == ["Minha Exemplo"]
    assert (pagina["total"], pagina["total_na_base"]) == (1, 1)
    assert "Alheia" not in json.dumps(pagina)
    assert pagina["opcoes"]["ufs"] == []
    # O cursor de uma empresa alheia é recusado como qualquer texto que não é cursor.
    alheio = cliente.get("/api/empresas", params={"apos": id_})
    qualquer = cliente.get("/api/empresas", params={"apos": "nao-existe"})
    assert (alheio.status_code, alheio.json()) == (422, qualquer.json())


def test_nome_com_cpf_sai_mascarado_e_a_busca_pelo_cpf_nao_o_confirma(base, cliente):
    id_ = base.empresa(f"Fulana Exemplo {CPF_SINTETICO}")
    base.empresas.registrar_alias(
        base.ws, Alvo("company", id_), f"Fulana ME {CPF_SINTETICO}", "razao_social"
    )
    r = cliente.get("/api/empresas")
    assert nomes(r.json()) == [f"Fulana Exemplo {MASCARA}"]
    assert CPF_SINTETICO not in r.text
    for busca in (CPF_SINTETICO, "12345678901", "456"):
        assert pedir(cliente, q=busca)["total"] == 0
    assert pedir(cliente, q="fulana")["total"] == 1


def test_nome_com_cnpj_ou_numero_curto_nao_muda(base, cliente):
    base.empresa("Exemplo 24 Horas")
    base.empresa(f"Exemplo {CNPJ_MATRIZ}")
    assert nomes(pedir(cliente)) == [f"Exemplo {CNPJ_MATRIZ}", "Exemplo 24 Horas"]


def test_valor_restrito_nao_sai_nem_vira_opcao_nem_atende_filtro(base, cliente):
    id_ = base.empresa("Restrita Exemplo")
    snapshot = base.ler(
        company(id_), "osm", politica=POLITICA_RESTRITA, municipio_nome="Marcador Sul"
    )
    livre = pedir(cliente)
    assert livre["itens"][0]["municipio"]["estado"] == "presente"  # par oposto
    base.marcar_restrita(snapshot)
    r = cliente.get("/api/empresas")
    municipio = r.json()["itens"][0]["municipio"]
    assert municipio["estado"] == "restrito"
    assert [(x["valor"], x["fonte"]) for x in municipio["leituras"]] == [(None, "osm")]
    assert "Marcador Sul" not in r.text
    assert r.json()["opcoes"]["municipios"] == []
    assert pedir(cliente, municipio="Marcador Sul")["total"] == 0


def test_cada_valor_da_lista_tem_fonte_e_data(base, cliente):
    id_ = base.empresa("Fonte Exemplo", cnpj_raiz=CNPJ_RAIZ)
    base.ler(company(id_), ha_dias=2, uf="SP", razao_social="FONTE EXEMPLO")
    item = pedir(cliente)["itens"][0]
    lido = (AGORA.replace(day=18)).isoformat()
    # O nome tem a fonte da leitura que o mostra; o CNPJ raiz só tem a data de gravação.
    assert (item["nome"]["fonte"], item["nome"]["lido_em"]) == ("rfb", lido)
    assert (
        item["uf"]["leituras"][0]["fonte"],
        item["uf"]["leituras"][0]["lido_em"],
    ) == (
        "rfb",
        lido,
    )
    raiz = item["cnpj_raiz"]["leituras"][0]
    assert (raiz["valor"], raiz["fonte"], raiz["lido_em"]) == (CNPJ_RAIZ, None, None)
    assert raiz["gravado_em"]
