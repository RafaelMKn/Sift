"""Máscara de 9, 10 e 11 dígitos no nome do empresário individual (#213, depois da #129).

A carga real do RJ em modo de teste mostrou nomes de empresário individual com sequência
de 9 ou 10 dígitos que a máscara de 11 dígitos da #129 deixava passar. A regra nova: a
sequência de 9 a 11 dígitos ASCII (`[0-9]`), contígua ou com um separador (`.`, `-`, espaço
ou `/`) entre os dígitos, colada ou não a letras, vira `CPF_MASCARA`. De 1 a 8 dígitos
fica como está.

Só dados sintéticos: os números saem de `cpf_sintetico` (verificadores inválidos de
propósito, conferido pelo gerador) e, para 9 e 10 dígitos, do começo dele, que não é CPF
nenhum; os nomes são rótulos sem número. Os dígitos que não são ASCII aparecem como
escapes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from catalogo_sintetico import arvore, cnpj_sintetico
from test_catalogo_rfb import _empresa, _escrever_basicos, _estab
from test_catalogo_rfb_cpf import (
    _arquivos_com,
    _cnpj_pontuado,
    _cpf_valido,
    _digitos,
    cpf_sintetico,
)

from raio_x.catalogo import LoteRecusado, abrir, importar_rfb
from raio_x.catalogo.rfb import (
    CPF_MASCARA,
    ler_recorte_rfb,
    mascarar_cpf_no_nome,
    recorte_rfb_em_disco,
)

EI = "2135"
NAO_EI = "2062"
TAMANHOS = (9, 10, 11)
SEPARADORES = {"ponto": ".", "hifen": "-", "espaco": " ", "barra": "/"}


def numero(n: int, tamanho: int) -> str:
    """`tamanho` dígitos sintéticos: o começo de um CPF de verificadores errados."""
    return cpf_sintetico(n)[:tamanho]


def _grupos(digitos: str, tamanho: int = 3) -> list[str]:
    return [digitos[i : i + tamanho] for i in range(0, len(digitos), tamanho)]


def _com_separador(digitos: str, separador: str) -> str:
    return separador.join(_grupos(digitos))


def _mista(digitos: str) -> str:
    saida = ""
    for i, grupo in enumerate(_grupos(digitos)):
        saida += (list(SEPARADORES.values())[(i - 1) % 4] if i else "") + grupo
    return saida


FORMAS = {
    "contigua": lambda d: d,
    **{
        f"{nome}": (lambda d, s=sep: _com_separador(d, s))
        for nome, sep in SEPARADORES.items()
    },
    "mista": _mista,
}

# Onde o número fica no nome; nenhum desses modelos tem outro dígito.
POSICOES = {
    "fim": "Titular Sintético {}",
    "meio": "Titular {} Comércio",
    "inicio": "{} Titular Sintético",
    "so_o_numero": "{}",
    "colado_antes": "Titular{}",
    "colado_depois": "{}Comércio",
    "colado_nos_dois": "Titular{}Comércio",
}


def _casos() -> list[tuple[str, str, str]]:
    """(id, nome com o número, nome esperado), uma por variação de escrita."""
    casos: list[tuple[str, str, str]] = []
    for tamanho in TAMANHOS:
        for forma, escrever in FORMAS.items():
            for posicao, modelo in POSICOES.items():
                bruto = escrever(numero(len(casos) + 1, tamanho))
                casos.append(
                    (
                        f"{tamanho}_{forma}_{posicao}",
                        modelo.format(bruto),
                        modelo.format(CPF_MASCARA),
                    )
                )
    return casos


CASOS = _casos()


# ------------------------------------------------- critério 1: 9, 10 e 11 dígitos, em tudo


@pytest.mark.parametrize(
    ("entrada", "esperado"), [c[1:] for c in CASOS], ids=[c[0] for c in CASOS]
)
def test_issue_213_nove_dez_e_onze_digitos_saem_mascarados_em_toda_variacao(
    entrada: str, esperado: str
) -> None:
    saida = mascarar_cpf_no_nome(entrada)
    assert saida == esperado
    assert _digitos(saida) == ""  # negativo: nenhum dígito visível


def test_issue_213_a_matriz_cobre_os_tres_tamanhos_e_todas_as_formas() -> None:
    assert len(CASOS) == len(TAMANHOS) * len(FORMAS) * len(POSICOES)
    # Guarda: a fixture de 11 dígitos nunca é um CPF de DV válido (o gerador confere).
    assert all(not _cpf_valido(numero(n, 11)) for n in range(1, 400))


def test_issue_213_dois_numeros_no_mesmo_nome_saem_os_dois() -> None:
    nome = f"{numero(1, 9)} e {numero(2, 10)} e Titular{numero(3, 11)}"
    assert (
        mascarar_cpf_no_nome(nome)
        == f"{CPF_MASCARA} e {CPF_MASCARA} e Titular{CPF_MASCARA}"
    )


def test_issue_213_o_resto_do_nome_nao_muda_ao_lado_do_numero() -> None:
    # Só o número sai; o dígito solto depois de um separador é de fora dele (como na #129).
    assert (
        mascarar_cpf_no_nome(f"Titular {numero(4, 11)}-5") == f"Titular {CPF_MASCARA}-5"
    )
    assert (
        mascarar_cpf_no_nome(f"Titular {numero(4, 9)}, Rio")
        == f"Titular {CPF_MASCARA}, Rio"
    )


# --------------------------------------------- critério 2: de 1 a 8 dígitos ficam como estão


@pytest.mark.parametrize("tamanho", range(1, 9))
@pytest.mark.parametrize("forma", sorted(FORMAS))
def test_issue_213_de_um_a_oito_digitos_ficam_intactos(
    tamanho: int, forma: str
) -> None:
    nome = f"Titular {FORMAS[forma](numero(5, tamanho))} Comércio"
    assert mascarar_cpf_no_nome(nome) == nome


def test_issue_213_limite_exato_oito_intactos_e_nove_mascarados() -> None:
    oito, nove = numero(6, 8), numero(6, 9)
    assert mascarar_cpf_no_nome(f"Titular {oito}") == f"Titular {oito}"
    assert mascarar_cpf_no_nome(f"Titular {nove}") == f"Titular {CPF_MASCARA}"
    # O mesmo limite com separador e colado a letra.
    assert (
        mascarar_cpf_no_nome(f"T{_com_separador(oito, '.')}X")
        == f"T{_com_separador(oito, '.')}X"
    )
    assert mascarar_cpf_no_nome(f"T{_com_separador(nove, '.')}X") == f"T{CPF_MASCARA}X"
    # Dois números curtos separados por letras não somam nove dígitos.
    assert mascarar_cpf_no_nome("Titular 1234 A 56789") == "Titular 1234 A 56789"


@pytest.mark.parametrize(
    "nome",
    [
        "Titular 24 Horas",
        "Titular 2026",
        "Titular 123 A 456 B 789",
        "Titular 12.345.678",
        "Loja 12 34 56 78",
    ],
)
def test_issue_213_numeros_curtos_do_nome_seguem_como_estao(nome: str) -> None:
    assert mascarar_cpf_no_nome(nome) == nome


def test_issue_213_o_que_a_129_deixa_de_fora_continua_de_fora() -> None:
    cnpj = cnpj_sintetico(7)
    for nome in (
        f"Titular {cnpj}",
        f"Titular {_cnpj_pontuado(cnpj)}",
        f"{_cnpj_pontuado(cnpj)} Titular",
        f"Titular {numero(7, 11)}0",  # 12 dígitos contíguos
        f"Titular 9{numero(7, 11)}",
        f"Titular {numero(7, 11)}{numero(8, 11)}",  # 22 dígitos
    ):
        assert mascarar_cpf_no_nome(nome) == nome, nome


def test_issue_213_numeros_curtos_separados_por_espaco_somam_na_mesma_cadeia() -> None:
    # Regra do separador: 4 + 6 dígitos separados por um espaço são uma cadeia de 10.
    assert mascarar_cpf_no_nome("Titular 0005 161803") == f"Titular {CPF_MASCARA}"
    # Dois espaços, ou uma letra, quebram a cadeia: cada parte é um número curto.
    assert mascarar_cpf_no_nome("Titular 0005  161803") == "Titular 0005  161803"
    assert mascarar_cpf_no_nome("Titular 0005 A 161803") == "Titular 0005 A 161803"
    # Cadeia de 12 dígitos ou mais com separador fica como na #129, nunca cortada ao meio.
    assert mascarar_cpf_no_nome("Titular 271.828.001-005") == "Titular 271.828.001-005"
    assert mascarar_cpf_no_nome("Titular 9271.828.001-00") == "Titular 9271.828.001-00"


def test_issue_213_o_numero_com_dezesseis_ou_mais_digitos_seguidos_nao_e_cortado() -> (
    None
):
    nome = f"Titular {numero(9, 11)}{numero(10, 9)}"  # 20 dígitos
    assert mascarar_cpf_no_nome(nome) == nome


# ------------------------------------------------------ critério 3: só dígitos ASCII

SOBRESCRITO = chr(0x00B2)  # `²`
ARABICO = chr(0x0663)  # arábico-índico 3
ARABICO_ESTENDIDO = chr(0x06F3)  # arábico-índico estendido 3
LARGURA_TOTAL = chr(0xFF13)  # largura total 3
DEVANAGARI = chr(0x0969)  # devanágari 3
NAO_ASCII = {
    "sobrescrito": SOBRESCRITO,
    "arabico": ARABICO,
    "arabico_estendido": ARABICO_ESTENDIDO,
    "largura_total": LARGURA_TOTAL,
    "devanagari": DEVANAGARI,
}


@pytest.mark.parametrize("digito", sorted(NAO_ASCII))
@pytest.mark.parametrize("tamanho", [9, 10, 11, 14])
def test_issue_213_digitos_nao_ascii_nao_contam_como_numero(
    digito: str, tamanho: int
) -> None:
    algarismo = NAO_ASCII[digito]
    for numero_estranho in (
        algarismo * tamanho,
        ".".join(_grupos(algarismo * tamanho)),
        " ".join(_grupos(algarismo * tamanho)),
    ):
        nome = f"Titular {numero_estranho} Comércio"
        assert mascarar_cpf_no_nome(nome) == nome


@pytest.mark.parametrize("digito", sorted(NAO_ASCII))
def test_issue_213_digito_nao_ascii_nao_completa_nem_quebra_o_numero(
    digito: str,
) -> None:
    algarismo = NAO_ASCII[digito]
    # 8 ASCII mais 1 não ASCII, junto ou separado: continua sendo um número de 8 dígitos.
    for nome in (
        f"Titular {numero(11, 8)}{algarismo}",
        f"Titular {algarismo}{numero(11, 8)}",
        f"Titular {numero(11, 8)} {algarismo}",
        f"Titular {numero(11, 4)}{algarismo}{numero(11, 8)[4:]}",
    ):
        assert mascarar_cpf_no_nome(nome) == nome, nome
    # 9 ASCII ao lado de um não ASCII: o não ASCII não é dígito, então os 9 saem.
    assert (
        mascarar_cpf_no_nome(f"Titular {algarismo}{numero(11, 9)}")
        == f"Titular {algarismo}{CPF_MASCARA}"
    )
    assert (
        mascarar_cpf_no_nome(f"Titular {numero(11, 9)}{algarismo}")
        == f"Titular {CPF_MASCARA}{algarismo}"
    )


def test_issue_213_nome_so_com_nao_ascii_e_o_vazio_nao_quebram() -> None:
    assert mascarar_cpf_no_nome("") == ""
    assert mascarar_cpf_no_nome(NAO_ASCII["arabico"] * 30) == NAO_ASCII["arabico"] * 30


# ---------------------------------- critério 5: repetição e idempotência (casos de borda)


def test_issue_213_aplicar_a_mascara_duas_vezes_da_o_mesmo_nome() -> None:
    for _id, entrada, _esperado in CASOS:
        uma_vez = mascarar_cpf_no_nome(entrada)
        assert mascarar_cpf_no_nome(uma_vez) == uma_vez, entrada


def test_issue_213_o_mesmo_nome_duas_vezes_seguidas_da_o_mesmo_resultado() -> None:
    nome = f"Titular {numero(12, 10)} ME"
    assert mascarar_cpf_no_nome(nome) == mascarar_cpf_no_nome(nome)


# ----------------------------------------- pelo leitor da RFB: valor e contador, juntos

# Cada estabelecimento do cenário leva o número no nome empresarial e no nome fantasia.
# n do estabelecimento → (id, natureza, razão, fantasia).


def _cenario(natureza: str) -> dict[int, tuple[str, str, str, str]]:
    cenario = {}
    for n, (id_, entrada, _esperado) in enumerate(CASOS, start=1):
        cenario[n] = (id_, natureza, entrada, f"Loja {entrada}")
    return cenario


def _arquivos(
    pasta: Path, nomes: dict[int, tuple[str, str, str, str]]
) -> dict[str, Path]:
    empresas, estabelecimentos = [], []
    for n, (_id, natureza, razao, fantasia) in nomes.items():
        empresa = _empresa(n, natureza)
        empresa[1] = razao
        empresas.append(empresa)
        estab = _estab(n)
        estab[4] = fantasia
        estabelecimentos.append(estab)
    return _escrever_basicos(pasta, estabelecimentos, empresas)


@pytest.fixture(scope="module")
def recorte_ei(tmp_path_factory: pytest.TempPathFactory) -> Any:
    pasta = tmp_path_factory.mktemp("ei213")
    return ler_recorte_rfb(**_arquivos(pasta, _cenario(EI)))


@pytest.fixture(scope="module")
def recorte_nao_ei(tmp_path_factory: pytest.TempPathFactory) -> Any:
    pasta = tmp_path_factory.mktemp("nao_ei213")
    return ler_recorte_rfb(**_arquivos(pasta, _cenario(NAO_EI)))


def test_issue_213_nome_empresarial_e_fantasia_do_ei_saem_mascarados(
    recorte_ei: Any,
) -> None:
    por_cnpj = {e["cnpj"]: e for e in recorte_ei.estabelecimentos}
    assert len(por_cnpj) == len(CASOS)
    for n, (_id, _entrada, esperado) in enumerate(CASOS, start=1):
        registro = por_cnpj[cnpj_sintetico(n)]
        assert registro["nome_empresarial"] == esperado, _id
        assert registro["nome_fantasia"] == f"Loja {esperado}", _id
        assert _digitos(registro["nome_empresarial"] + registro["nome_fantasia"]) == ""


def test_issue_213_o_contador_inclui_os_casos_novos_um_por_campo(
    recorte_ei: Any,
) -> None:
    # Cada estabelecimento traz o número nos dois campos: dois campos mascarados.
    assert recorte_ei.nomes_mascarados == 2 * len(CASOS)


def test_issue_213_quem_nao_e_ei_nao_muda_e_conta_zero(recorte_nao_ei: Any) -> None:
    por_cnpj = {e["cnpj"]: e for e in recorte_nao_ei.estabelecimentos}
    assert len(por_cnpj) == len(CASOS)
    for n, (_id, entrada, _esperado) in enumerate(CASOS, start=1):
        registro = por_cnpj[cnpj_sintetico(n)]
        assert registro["nome_empresarial"] == entrada, _id
        assert registro["nome_fantasia"] == f"Loja {entrada}", _id
    assert recorte_nao_ei.nomes_mascarados == 0


def _recorte(tmp_path: Path, nomes: list[tuple[str, str, str]]) -> Any:
    """Estabelecimentos 1..n com (natureza, razão, fantasia)."""
    return ler_recorte_rfb(
        **_arquivos(
            tmp_path,
            {
                n: ("x", nat, razao, fant)
                for n, (nat, razao, fant) in enumerate(nomes, 1)
            },
        )
    )


def test_issue_213_nome_com_duas_sequencias_conta_uma_vez(tmp_path: Path) -> None:
    recorte = _recorte(
        tmp_path,
        [(EI, f"Titular {numero(20, 9)} e {numero(21, 10)} e {numero(22, 11)}", "")],
    )
    assert recorte.nomes_mascarados == 1
    assert recorte.estabelecimentos[0]["nome_empresarial"] == (
        f"Titular {CPF_MASCARA} e {CPF_MASCARA} e {CPF_MASCARA}"
    )


def test_issue_213_o_mesmo_numero_nos_dois_nomes_conta_um_por_campo(
    tmp_path: Path,
) -> None:
    mesmo = numero(23, 10)
    recorte = _recorte(tmp_path, [(EI, f"Titular {mesmo}", f"Loja {mesmo}")])
    assert recorte.nomes_mascarados == 2


def test_issue_213_numero_curto_no_ei_conta_zero_e_nao_muda(tmp_path: Path) -> None:
    recorte = _recorte(
        tmp_path, [(EI, f"Titular {numero(24, 8)}", f"Loja {numero(24, 8)}")]
    )
    assert recorte.nomes_mascarados == 0
    assert recorte.estabelecimentos[0]["nome_empresarial"] == f"Titular {numero(24, 8)}"
    assert recorte.estabelecimentos[0]["nome_fantasia"] == f"Loja {numero(24, 8)}"


def test_issue_213_sobrescrito_de_nove_digitos_no_ei_conta_zero(tmp_path: Path) -> None:
    nome = f"Titular {SOBRESCRITO * 9}"  # `²` cabe em ISO-8859-1, o arquivo da RFB
    recorte = _recorte(tmp_path, [(EI, nome, f"Loja {SOBRESCRITO * 10}")])
    assert recorte.nomes_mascarados == 0
    assert recorte.estabelecimentos[0]["nome_empresarial"] == nome


def test_issue_213_limite_oito_e_nove_pelo_leitor(tmp_path: Path) -> None:
    recorte = _recorte(
        tmp_path,
        [
            (EI, f"Titular {numero(25, 8)}", ""),
            (EI, f"Titular {numero(26, 9)}", ""),
        ],
    )
    nomes = {e["cnpj"]: e["nome_empresarial"] for e in recorte.estabelecimentos}
    assert nomes[cnpj_sintetico(1)] == f"Titular {numero(25, 8)}"
    assert nomes[cnpj_sintetico(2)] == f"Titular {CPF_MASCARA}"
    assert recorte.nomes_mascarados == 1


def test_issue_213_duas_leituras_seguidas_dao_o_mesmo_contador(tmp_path: Path) -> None:
    arquivos = _arquivos(tmp_path, _cenario(EI))
    primeira = ler_recorte_rfb(**arquivos)
    segunda = ler_recorte_rfb(**arquivos)
    assert primeira.nomes_mascarados == segunda.nomes_mascarados == 2 * len(CASOS)
    assert primeira.estabelecimentos == segunda.estabelecimentos


def test_issue_213_leitura_em_disco_da_o_mesmo_valor_e_o_mesmo_contador(
    tmp_path: Path,
) -> None:
    arquivos = _arquivos(tmp_path, _cenario(EI))
    em_memoria = ler_recorte_rfb(**arquivos)
    with recorte_rfb_em_disco(**arquivos) as em_disco:  # type: ignore[arg-type]
        registros = list(em_disco.registros())
        contador = em_disco.nomes_mascarados
    assert contador == em_memoria.nomes_mascarados
    assert {
        r["cnpj"]: (r["nome_empresarial"], r["nome_fantasia"]) for r in registros
    } == {
        e["cnpj"]: (e["nome_empresarial"], e["nome_fantasia"])
        for e in em_memoria.estabelecimentos
    }


# -------------------- falha no meio da carga: nada publicado e nenhum dígito vai a lugar nenhum


def test_issue_213_recusa_da_carga_nao_publica_nome_com_numero_de_9_a_11_digitos(
    tmp_path: Path,
) -> None:
    nomes = {
        n: ("x", EI, f"Titular {numero(30 + n, 9 + n % 3)}", "") for n in range(1, 4)
    }
    arquivos = _arquivos(tmp_path / "rfb", nomes)
    empresas = arquivos["empresas"].read_bytes().splitlines(keepends=True)
    arquivos["empresas"].write_bytes(b"".join(empresas[1:]))  # tira a empresa do n=1
    raiz = tmp_path / "catalogo"
    raiz.mkdir()
    antes = arvore(raiz)
    with pytest.raises(LoteRecusado) as erro:
        importar_rfb(raiz, versao_fonte="2026-11", **arquivos)
    assert {p.codigo for p in erro.value.problemas} == {"empresa_ausente"}
    assert arvore(raiz) == antes  # estado anterior preservado
    mensagem = str(erro.value)
    assert not any(numero(30 + n, 9) in mensagem for n in range(1, 4))


# ------------------------------ pelo catálogo publicado: nenhum dígito do número nos arquivos


def test_issue_213_nenhum_digito_do_numero_esta_nos_arquivos_publicados(
    tmp_path: Path,
) -> None:
    pontuado_9 = _com_separador(numero(41, 9), ".")
    pontuado_10 = _com_separador(numero(42, 10), " ")
    nomes = {
        1: ("x", EI, f"Titular {numero(40, 9)}", f"Loja {pontuado_10}"),
        2: ("x", EI, f"Titular {pontuado_9}", f"Loja {numero(43, 10)}"),
        3: ("x", NAO_EI, f"Empresa {numero(44, 9)}", f"Filial {numero(45, 10)}"),
    }
    raiz = tmp_path / "catalogo"
    resultado = importar_rfb(
        raiz, versao_fonte="2026-11", **_arquivos(tmp_path / "rfb", nomes)
    )
    assert resultado.gravou
    sumidos = {numero(40, 9), pontuado_10, pontuado_9, numero(43, 10)}
    # Janelas de 6 dígitos que incluem o fim do número (o começo é igual em todos eles).
    sumidos |= {numero(n, 9)[i : i + 6] for n in (40, 41) for i in range(3, 4)}
    sumidos |= {numero(43, 10)[i : i + 6] for i in range(3, 5)}
    assert _arquivos_com(raiz, sumidos) == {}
    # Controle positivo: a mesma busca enxerga o número de quem não é EI (público).
    publicos = {numero(44, 9), numero(45, 10)}
    assert set().union(*_arquivos_com(raiz, publicos).values()) == publicos
    with abrir(raiz) as catalogo:
        itens = {e.cnpj: e for e in catalogo.estabelecimentos(limite=10).itens}
    assert itens[cnpj_sintetico(1)].nome_empresarial == f"Titular {CPF_MASCARA}"
    assert itens[cnpj_sintetico(3)].nome_empresarial == f"Empresa {numero(44, 9)}"


# ------------- rodada 2 (QA, #214): limite da cadeia inteira também no caminho do CPF antigo
#
# Cadeia = dígitos unidos por um único separador (`.`, `-`, espaço ou `/`). De 9 a 11
# dígitos a cadeia inteira vira a máscara; de 12 em diante fica inteira, em qualquer borda.
# Para o CPF antigo (11 dígitos 3-3-3-2), só `.`, `-` e `/` colam o vizinho: o espaço
# separa dois números, como na #129 (`0001 <CPF>`, `<CPF> <CNPJ>`). Exceção histórica da
# #129: `<CPF>-5` (hífen e um único dígito isolado) sai mascarado e o `-5` fica. A segunda
# aplicação da máscara nunca muda o resultado.

TODOS_OS_SEPARADORES = {"ponto": ".", "hifen": "-", "espaco": " ", "barra": "/"}
LADOS = (
    "direita_mais_1",
    "esquerda_mais_1",
    "onze_mais_nove",
    "nove_mais_onze",
    "onze_mais_dez",
)


def _cpf_antigo(n: int, pontuado: bool) -> str:
    """11 dígitos no formato antigo (3-3-3-2), seco ou pontuado; DV inválido."""
    c = numero(n, 11)
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}" if pontuado else c


def _casos_de_borda() -> list[tuple[str, str, str]]:
    """(id, nome, esperado): 11 e 12 dígitos nas duas bordas, todos os separadores."""
    m = CPF_MASCARA
    casos: list[tuple[str, str, str]] = []
    n = 50
    for forma, pontuado in (("seco", False), ("pontuado", True)):
        for nome_sep, sep in TODOS_OS_SEPARADORES.items():
            n += 1
            cpf = _cpf_antigo(n, pontuado)
            nove, dez = numero(n + 100, 9), numero(n + 200, 10)
            junto = sep in ".-/"  # cola o vizinho: a cadeia de 12 ou mais fica inteira
            nomes = {
                # 12 dígitos: o dígito extra à direita. Só `-` é a exceção da #129.
                "direita_mais_1": (
                    f"Titular {cpf}{sep}5 ME",
                    f"Titular {m}-5 ME"
                    if sep == "-"
                    else (None if junto else f"Titular {m} 5 ME"),
                ),
                # 12 dígitos: o dígito extra à esquerda.
                "esquerda_mais_1": (
                    f"Titular 5{sep}{cpf} ME",
                    None if junto else f"Titular 5 {m} ME",
                ),
                # 11 + 9, 9 + 11 e 11 + 10 (20 e 21 dígitos).
                "onze_mais_nove": (
                    f"Titular {cpf}{sep}{nove}",
                    None if junto else f"Titular {m} {m}",
                ),
                "nove_mais_onze": (
                    f"Titular {nove}{sep}{cpf}",
                    None if junto else f"Titular {m} {m}",
                ),
                "onze_mais_dez": (
                    f"Titular {cpf}{sep}{dez}",
                    None if junto else f"Titular {m} {m}",
                ),
            }
            for lado in LADOS:
                nome, esperado = nomes[lado]
                casos.append((f"{forma}_{nome_sep}_{lado}", nome, esperado or nome))
    # Dígito à direita do CPF antigo: só o `-d` exato e isolado é a exceção.
    cpf = _cpf_antigo(60, False)
    fora = numero(61, 11)
    fora = f"{fora[:4]}.{fora[4:8]}.{fora[8:]}"  # 4-4-3: não é o formato antigo
    for id_, nome, esperado in (
        ("hifen_e_dois_digitos", f"Titular {cpf}-55", f"Titular {cpf}-55"),
        ("hifen_digito_e_ponto_digito", f"Titular {cpf}-5.5", f"Titular {cpf}-5.5"),
        ("hifen_digito_e_barra_digito", f"Titular {cpf}-5/5", f"Titular {cpf}-5/5"),
        ("hifen_digito_e_hifen_digito", f"Titular {cpf}-5-5", f"Titular {cpf}-5-5"),
        ("hifen_digito_e_depois_letra", f"Titular {cpf}-5 x", f"Titular {m}-5 x"),
        ("hifen_digito_e_depois_barra", f"Titular {cpf}-5/", f"Titular {m}-5/"),
        ("hifen_digito_e_espaco_digito", f"Titular {cpf}-5 7", f"Titular {m}-5 7"),
        ("hifen_digito_no_fim", f"{cpf}-5", f"{m}-5"),
        (
            "onze_fora_do_formato_antigo_mais_um",
            f"Titular {fora}-5",
            f"Titular {fora}-5",
        ),
    ):
        casos.append((id_, nome, esperado))
    return casos


BORDAS = _casos_de_borda()


@pytest.mark.parametrize(
    ("entrada", "esperado"), [c[1:] for c in BORDAS], ids=[c[0] for c in BORDAS]
)
def test_issue_213_r2_cadeia_inteira_nas_duas_bordas_e_segunda_aplicacao(
    entrada: str, esperado: str
) -> None:
    saida = mascarar_cpf_no_nome(entrada)
    assert saida == esperado
    assert mascarar_cpf_no_nome(saida) == saida  # segunda aplicação: mesmo resultado


def test_issue_213_r2_matriz_de_borda_cobre_todos_os_separadores() -> None:
    ids = {c[0] for c in BORDAS}
    for forma in ("seco", "pontuado"):
        for sep in TODOS_OS_SEPARADORES:
            for lado in LADOS:
                assert f"{forma}_{sep}_{lado}" in ids
    # Fica inteira toda cadeia colada por `.`, `-` ou `/` (menos a exceção do `-5`).
    inteiras = {c[0] for c in BORDAS if c[1] == c[2]}
    for forma in ("seco", "pontuado"):
        for sep in ("ponto", "hifen", "barra"):
            for lado in LADOS:
                if (sep, lado) != ("hifen", "direita_mais_1"):
                    assert f"{forma}_{sep}_{lado}" in inteiras
    # Muda o que o espaço separa e a exceção do hífen.
    mudam = {c[0] for c in BORDAS if c[1] != c[2]}
    assert mudam == (
        {f"{f}_espaco_{lado}" for f in ("seco", "pontuado") for lado in LADOS}
        | {f"{f}_hifen_direita_mais_1" for f in ("seco", "pontuado")}
        | {
            "hifen_digito_e_depois_letra",
            "hifen_digito_e_depois_barra",
            "hifen_digito_e_espaco_digito",
            "hifen_digito_no_fim",
        }
    )


def test_issue_213_r2_o_efeito_da_barra_com_nove_digitos_nao_muda_na_segunda_chamada() -> (
    None
):
    # Reprodução do laudo: 11 dígitos no formato antigo, `/` e 9 dígitos.
    nome = f"Titular {_cpf_antigo(70, False)}/{numero(71, 9)}"
    primeira = mascarar_cpf_no_nome(nome)
    assert primeira == nome
    assert mascarar_cpf_no_nome(primeira) == primeira


def test_issue_213_r2_cpf_antigo_e_um_digito_por_barra_nao_e_mascarado_em_parte() -> (
    None
):
    # Reprodução do laudo: CPF no formato antigo, `/` e um dígito: cadeia de 12, inteira.
    nome = f"Titular {_cpf_antigo(72, True)}/5"
    assert mascarar_cpf_no_nome(nome) == nome


def test_issue_213_r2_espaco_separa_o_cpf_antigo_do_vizinho_como_na_129() -> None:
    m = CPF_MASCARA
    cpf = _cpf_antigo(73, False)
    assert mascarar_cpf_no_nome(f"Titular 0001 {cpf}") == f"Titular 0001 {m}"
    assert mascarar_cpf_no_nome(f"Titular {cpf} {cnpj_sintetico(9)}") == (
        f"Titular {m} {cnpj_sintetico(9)}"
    )
    # O vizinho de 9 dígitos que sobra vira cadeia própria, já na primeira chamada.
    nome = f"Titular {cpf} {numero(74, 9)}"
    assert mascarar_cpf_no_nome(nome) == f"Titular {m} {m}"


def _cenario_bordas() -> dict[int, tuple[str, str, str, str]]:
    return {
        n: (id_, EI, nome, f"Loja {nome}")
        for n, (id_, nome, _esperado) in enumerate(BORDAS, start=1)
    }


@pytest.fixture(scope="module")
def recorte_bordas(tmp_path_factory: pytest.TempPathFactory) -> Any:
    pasta = tmp_path_factory.mktemp("bordas213")
    return ler_recorte_rfb(**_arquivos(pasta, _cenario_bordas()))


def test_issue_213_r2_leitor_nos_dois_campos_com_o_contador_exato(
    recorte_bordas: Any,
) -> None:
    por_cnpj = {e["cnpj"]: e for e in recorte_bordas.estabelecimentos}
    assert len(por_cnpj) == len(BORDAS)
    for n, (id_, _entrada, esperado) in enumerate(BORDAS, start=1):
        registro = por_cnpj[cnpj_sintetico(n)]
        assert registro["nome_empresarial"] == esperado, id_
        assert registro["nome_fantasia"] == f"Loja {esperado}", id_
    # Contador: dois campos por nome que mudou; zero para a cadeia que fica inteira.
    mudaram = sum(1 for _id, entrada, esperado in BORDAS if entrada != esperado)
    assert mudaram == 2 * 5 + 2 + 4  # espaço (5 lados x 2 formas) + `-5` + 4 extras
    assert recorte_bordas.nomes_mascarados == 2 * mudaram


def test_issue_213_r2_cadeia_de_12_digitos_conta_zero_e_nao_muda_no_ei(
    tmp_path: Path,
) -> None:
    recorte = _recorte(
        tmp_path,
        [
            (
                EI,
                f"Titular {_cpf_antigo(80, True)}/5",
                f"Loja {_cpf_antigo(81, False)}.5",
            )
        ],
    )
    assert recorte.nomes_mascarados == 0
    assert recorte.estabelecimentos[0]["nome_empresarial"] == (
        f"Titular {_cpf_antigo(80, True)}/5"
    )


def test_issue_213_r2_quem_nao_e_ei_nao_muda_nas_bordas(tmp_path: Path) -> None:
    nomes = {
        n: (id_, NAO_EI, e, f"Loja {e}") for n, (id_, e, _x) in enumerate(BORDAS, 1)
    }
    recorte = ler_recorte_rfb(**_arquivos(tmp_path, nomes))
    por_cnpj = {e["cnpj"]: e for e in recorte.estabelecimentos}
    for n, (id_, entrada, _esperado) in enumerate(BORDAS, start=1):
        assert por_cnpj[cnpj_sintetico(n)]["nome_empresarial"] == entrada, id_
    assert recorte.nomes_mascarados == 0
