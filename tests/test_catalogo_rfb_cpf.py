"""CPF no nome empresarial e no nome fantasia: máscara antes de publicar (#129, #572).

Só dados sintéticos: os CPFs saem de `cpf_sintetico`, que dá a eles dígitos
verificadores inválidos de propósito (conferido pelo próprio teste), e os nomes são
rótulos numerados. Os testes rodam em processo, sem subprocesso.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import duckdb
import pytest
from catalogo_sintetico import arvore, cnpj_sintetico
from test_catalogo_rfb import _empresa, _escrever_basicos, _estab

from raio_x.catalogo import LoteRecusado, abrir, importar_rfb, versao_atual
from raio_x.catalogo.rfb import CPF_MASCARA, ler_recorte_rfb, mascarar_cpf_no_nome

JANELA = 6  # tamanho da menor sequência de dígitos que já entrega parte do número


def _dv(corpo: str) -> str:
    pesos = range(len(corpo) + 1, 1, -1)
    resto = sum(int(d) * p for d, p in zip(corpo, pesos, strict=True)) * 10 % 11
    return str(resto % 10)


def _cpf_valido(cpf: str) -> bool:
    primeiro = _dv(cpf[:9])
    return cpf[9] == primeiro and cpf[10] == _dv(cpf[:9] + primeiro)


def cpf_sintetico(n: int, base: int = 271_828_000) -> str:
    """11 dígitos gerados por contador, com os dois verificadores errados de propósito."""
    corpo = f"{base + n:09d}"
    primeiro = _dv(corpo)
    segundo = _dv(corpo + primeiro)
    cpf = corpo + str((int(primeiro) + 1) % 10) + str((int(segundo) + 1) % 10)
    assert not _cpf_valido(cpf)
    return cpf


def _pontuado(cpf: str) -> str:
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def _cnpj_pontuado(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def _digitos(texto: str) -> str:
    return "".join(c for c in texto if "0" <= c <= "9")


def test_cpf_sintetico_nunca_e_valido() -> None:
    assert all(not _cpf_valido(cpf_sintetico(n)) for n in range(500))
    # O verificador é o real: um CPF construído com ele passa.
    corpo = "271828182"
    assert _cpf_valido(corpo + _dv(corpo) + _dv(corpo + _dv(corpo)))


def test_a_mascara_e_fixa_e_nao_tem_digito() -> None:
    assert _digitos(CPF_MASCARA) == ""
    assert mascarar_cpf_no_nome(CPF_MASCARA) == CPF_MASCARA


# ------------------------------------------------------------- a função, em matriz

CPF = cpf_sintetico(1)
CNPJ = cnpj_sintetico(7)

# (nome, esperado) com `{cpf}`, `{pont}`, `{cnpj}`, `{cnpj_pont}` e `{m}` (máscara).
CASOS_MASCARADOS = {
    "pontuado_com_tres_digitos_no_fim": ("Titular 271.828.001-005", "Titular {m}"),
    "cpf_pontuado_com_digito_vizinho": ("Titular 9{pont}", "Titular {m}"),
    "fim_sem_pontuacao": ("Titular {cpf}", "Titular {m}"),
    "fim_pontuado": ("Titular {pont}", "Titular {m}"),
    "meio_sem_pontuacao": ("Titular {cpf} Comércio", "Titular {m} Comércio"),
    "meio_pontuado": ("Titular {pont} Comércio", "Titular {m} Comércio"),
    "inicio": ("{cpf} Titular", "{m} Titular"),
    "so_o_cpf": ("{pont}", "{m}"),
    "colado_a_letras": ("Titular{cpf}Comércio", "Titular{m}Comércio"),
    "pontuacao_parcial_hifen": ("Titular 271828001-00", "Titular {m}"),
    "pontuacao_parcial_pontos": ("Titular 271.828.00100", "Titular {m}"),
    "separado_por_espaco": ("Titular 271 828 001 00", "Titular {m}"),
    "dois_cpfs": ("{cpf} e {pont}", "{m} e {m}"),
    "cpf_e_cnpj_secos": ("Titular {cpf} {cnpj}", "Titular {m} {cnpj}"),
    "cpf_e_cnpj_pontuado": ("Titular {pont} {cnpj_pont}", "Titular {m} {cnpj_pont}"),
    # Só o CPF sai: um dígito fora dele, separado por hífen, fica onde está.
    "pontuado_e_digito_apos_hifen": ("Titular {pont}-5", "Titular {m}-5"),
    "seco_e_digito_apos_hifen": ("Titular {cpf}-5", "Titular {m}-5"),
}

CASOS_INTACTOS = {
    "sem_digitos": "Titular Sintético 0001 Comércio",
    "vazio": "",
    "numero_curto": "Titular 24 Horas",
    "ano": "Titular 2026",
    "cinco_digitos": "Titular 27182",
    "grupos_curtos_separados_por_letras": "Titular 123 A 456 B 789",
    "cnpj_seco": "Titular {cnpj}",
    "cnpj_pontuado": "Titular {cnpj_pont}",
    "cnpj_no_inicio": "{cnpj} Titular",
    "cnpj_pontuado_no_fim": "Titular — {cnpj_pont}",
    # Número fora de 9 a 11 dígitos fica igual: série, lote, protocolo (#129, L-051; a faixa
    # de 9 a 11 dígitos passou a ser mascarada na #213, ver `test_catalogo_rfb_digitos.py`).
    "serie_de_seis_digitos_no_fim": "Oficina Sintética 271828",
    "serie_de_seis_digitos_no_inicio": "271828 Oficina Sintética",
    "serie_pontuada": "Oficina Sintética 271.828.00",
    "oito_digitos": "Titular 27182800",
    "doze_digitos": "Titular 271828001001",
    "treze_digitos": "Titular 2718280010012",
    "quinze_digitos": "Titular 271828001001234",
    "cpf_com_digito_vizinho": "Titular 9{cpf}",
}


def _preencher(modelo: str) -> str:
    return modelo.format(
        cpf=CPF,
        pont=_pontuado(CPF),
        cnpj=CNPJ,
        cnpj_pont=_cnpj_pontuado(CNPJ),
        m=CPF_MASCARA,
    )


@pytest.mark.parametrize("caso", sorted(CASOS_MASCARADOS))
def test_so_o_cpf_pelo_formato_sai_mascarado(caso: str) -> None:
    entrada, esperado = (_preencher(t) for t in CASOS_MASCARADOS[caso])
    assert mascarar_cpf_no_nome(entrada) == esperado


@pytest.mark.parametrize("caso", sorted(CASOS_INTACTOS))
def test_nome_sem_cpf_e_cnpj_ficam_iguais(caso: str) -> None:
    nome = _preencher(CASOS_INTACTOS[caso])
    assert mascarar_cpf_no_nome(nome) == nome


def test_nenhuma_janela_do_cpf_sobrevive_em_nenhuma_forma_de_escrita() -> None:
    formas = (
        lambda c: c,
        _pontuado,
        lambda c: f"{c[:9]}-{c[9:]}",
        lambda c: f"{c[:3]}.{c[3:6]}.{c[6:]}",
        lambda c: f"{c[:3]} {c[3:6]} {c[6:9]} {c[9:]}",
    )
    for n in range(200):
        cpf = cpf_sintetico(n)
        for escrever in formas:
            for modelo in ("Titular {} ME", "Titular {}", "{} Titular", "T{}X"):
                nome = modelo.format(escrever(cpf))
                saida = mascarar_cpf_no_nome(nome)
                restante = _digitos(saida)
                assert all(
                    cpf[i : i + JANELA] not in restante
                    for i in range(len(cpf) - JANELA + 1)
                ), nome
                assert CPF_MASCARA in saida


# ------------------------------------------------ pela publicação real do catálogo

# n do estabelecimento → (natureza, nome empresarial, nome mascarado esperado).
EI = "2135"
# Número de outra faixa: nenhuma janela dele coincide com as dos CPFs mascarados.
BASE_FORA_DO_EI = 314_159_000
FORA_DO_EI = cpf_sintetico(90, base=BASE_FORA_DO_EI)
# Números fora de 9 a 11 dígitos, de outra faixa: ficam como estão (#129, L-051, #213).
SERIE = "161803"
SERIE_PONTUADA = "161.803.39"
DOZE_DIGITOS = "161803398874"
TREZE_DIGITOS = "1618033988749"


def _cenario_cpf() -> dict[int, tuple[str, str, str]]:
    seco = {n: cpf_sintetico(n) for n in range(1, 9)}
    cnpj_no_nome = cnpj_sintetico(8)
    m = CPF_MASCARA
    return {
        1: (
            EI,
            f"Titular Sintético 0001 {_pontuado(seco[1])}",
            f"Titular Sintético 0001 {m}",
        ),
        2: (EI, f"Titular Sintético 0002 {seco[2]}", f"Titular Sintético 0002 {m}"),
        3: (
            EI,
            f"Titular Sintético 0003 {_pontuado(seco[3])} Comércio Sintético",
            f"Titular Sintético 0003 {m} Comércio Sintético",
        ),
        4: (
            EI,
            f"Titular Sintético 0004 {seco[4]} ME",
            f"Titular Sintético 0004 {m} ME",
        ),
        # Série de seis dígitos no fim do nome: não é CPF, sai como entrou. (Sem outro
        # número colado a ela por espaço: 4 + 6 dígitos separados por espaço são 10, #213.)
        5: (EI, f"Oficina Sintética {SERIE} A", f"Oficina Sintética {SERIE} A"),
        6: (EI, "Titular Sintético 0006", "Titular Sintético 0006"),
        7: (
            EI,
            f"Titular Sintético 0007 {_cnpj_pontuado(cnpj_no_nome)}",
            f"Titular Sintético 0007 {_cnpj_pontuado(cnpj_no_nome)}",
        ),
        8: (
            EI,
            f"Titular Sintético 0008 {seco[8]} {cnpj_no_nome}",
            f"Titular Sintético 0008 {m} {cnpj_no_nome}",
        ),
        # Números que não são CPF pelo formato: nada muda.
        11: (EI, f"{SERIE} Oficina Sintética 0011", f"{SERIE} Oficina Sintética 0011"),
        12: (
            EI,
            f"Oficina Sintética 0012 {SERIE_PONTUADA}",
            f"Oficina Sintética 0012 {SERIE_PONTUADA}",
        ),
        15: (
            EI,
            f"Oficina Sintética 0015 {DOZE_DIGITOS}",
            f"Oficina Sintética 0015 {DOZE_DIGITOS}",
        ),
        16: (
            EI,
            f"Oficina Sintética 0016 {TREZE_DIGITOS}",
            f"Oficina Sintética 0016 {TREZE_DIGITOS}",
        ),
        # CPF seguido de hífen e um dígito: sai só o CPF; o dígito de fora fica.
        13: (
            EI,
            f"Titular Sintético 0013 {_pontuado(cpf_sintetico(41))}-5",
            f"Titular Sintético 0013 {m}-5",
        ),
        14: (
            EI,
            f"Titular Sintético 0014 {cpf_sintetico(42)}-5",
            f"Titular Sintético 0014 {m}-5",
        ),
        # Outras naturezas: a mesma máscara (#572).
        9: (
            "2062",
            f"Empresa Sintética 0009 {FORA_DO_EI}",
            f"Empresa Sintética 0009 {m}",
        ),
        10: (
            "2305",
            f"Empresa Sintética 0010 {FORA_DO_EI}",
            f"Empresa Sintética 0010 {m}",
        ),
    }


# n do estabelecimento → (nome fantasia, nome fantasia esperado; `None` = vazio).
FORA_DO_EI_FANTASIA = cpf_sintetico(91, base=BASE_FORA_DO_EI)


def _cenario_fantasia() -> dict[int, tuple[str | None, str | None]]:
    m = CPF_MASCARA
    cnpj_no_nome = cnpj_sintetico(5)
    return {
        1: (
            f"Fantasia Sintética 0001 {_pontuado(cpf_sintetico(11))}",
            f"Fantasia Sintética 0001 {m}",
        ),
        2: (
            f"Fantasia {cpf_sintetico(12)} Sintética 0002",
            f"Fantasia {m} Sintética 0002",
        ),
        3: (
            f"Fantasia Sintética {SERIE} A",
            f"Fantasia Sintética {SERIE} A",
        ),
        4: ("Fantasia Sintética 0004", "Fantasia Sintética 0004"),
        5: (
            f"Fantasia Sintética 0005 {cnpj_no_nome}",
            f"Fantasia Sintética 0005 {cnpj_no_nome}",
        ),
        6: (None, None),
        11: (
            f"{SERIE_PONTUADA} Fantasia Sintética",
            f"{SERIE_PONTUADA} Fantasia Sintética",
        ),
        13: (
            f"Fantasia Sintética 0013 {_pontuado(cpf_sintetico(43))}-5",
            f"Fantasia Sintética 0013 {m}-5",
        ),
        # Outras naturezas: a mesma máscara (#572).
        9: (
            f"Fantasia Sintética 0009 {FORA_DO_EI_FANTASIA}",
            f"Fantasia Sintética 0009 {m}",
        ),
        10: (
            f"Fantasia Sintética 0010 {FORA_DO_EI_FANTASIA}",
            f"Fantasia Sintética 0010 {m}",
        ),
    }


def _arquivos(pasta: Path, cenario: dict[int, tuple[str, str, str]]) -> dict[str, Path]:
    empresas = []
    estabelecimentos = []
    fantasias = _cenario_fantasia()
    for n, (natureza, nome, _esperado) in cenario.items():
        linha = _empresa(n, natureza)
        linha[1] = nome
        empresas.append(linha)
        estab = _estab(n)
        if n in fantasias:
            estab[4] = fantasias[n][0] or ""
        estabelecimentos.append(estab)
    return _escrever_basicos(pasta, estabelecimentos, empresas)


def _janelas(cpf: str) -> set[str]:
    return {cpf[i : i + JANELA] for i in range(len(cpf) - JANELA + 1)} | {
        cpf,
        _pontuado(cpf),
    }


def _conteudo(caminho: Path) -> str:
    """Bytes do arquivo mais, no Parquet, o texto de todas as células já descomprimido.

    O Parquet é comprimido: o texto de um nome pode ficar partido em referências e a
    busca nos bytes não o veria. Por isso a busca olha também as células lidas.
    """
    texto = caminho.read_bytes().decode("latin-1")
    if caminho.suffix == ".parquet":
        with duckdb.connect() as con:
            linhas = con.execute("SELECT * FROM read_parquet(?)", [str(caminho)])
            texto += "\n".join(str(c) for linha in linhas.fetchall() for c in linha)
    return texto


def _arquivos_com(raiz: Path, procurados: set[str]) -> dict[str, set[str]]:
    achados: dict[str, set[str]] = {}
    for caminho in sorted(p for p in raiz.rglob("*") if p.is_file()):
        dados = _conteudo(caminho)
        casou = {p for p in procurados if p in dados}
        if casou:
            achados[str(caminho.relative_to(raiz))] = casou
    return achados


@pytest.fixture(scope="module")
def publicado(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Any]:
    base = tmp_path_factory.mktemp("cpf")
    arquivos = _arquivos(base / "rfb", _cenario_cpf())
    raiz = base / "catalogo"
    resultado = importar_rfb(raiz, versao_fonte="2026-11", **arquivos)
    assert resultado.gravou
    return raiz, resultado


def test_nome_do_empresario_individual_sai_mascarado_no_catalogo_publicado(
    publicado: tuple[Path, Any],
) -> None:
    raiz, _ = publicado
    cenario = _cenario_cpf()
    with abrir(raiz) as catalogo:
        itens = {e.cnpj: e for e in catalogo.estabelecimentos(limite=100).itens}
    assert len(itens) == len(cenario)
    for n, (natureza, _nome, esperado) in cenario.items():
        item = itens[cnpj_sintetico(n)]
        assert item.nome_empresarial == esperado, n
        assert item.natureza_juridica == natureza
        assert item.empresario_individual is (natureza == EI)


def test_nome_fantasia_do_empresario_individual_sai_mascarado_no_catalogo_publicado(
    publicado: tuple[Path, Any],
) -> None:
    raiz, _ = publicado
    esperados = {n: fantasia[1] for n, fantasia in _cenario_fantasia().items()}
    with abrir(raiz) as catalogo:
        itens = {e.cnpj: e for e in catalogo.estabelecimentos(limite=100).itens}
    for n, esperado in esperados.items():
        assert itens[cnpj_sintetico(n)].nome_fantasia == esperado, n


def test_nenhum_digito_do_cpf_original_esta_nos_arquivos_publicados(
    publicado: tuple[Path, Any],
) -> None:
    raiz, _ = publicado
    # 1 a 4 e 8: nome empresarial; 41 e 42: nome com dígito de fora; 11, 12 e 43: fantasia.
    cpfs = {n: cpf_sintetico(n) for n in (1, 2, 3, 4, 8, 11, 12, 41, 42, 43)}
    # 9 e 10 (outra natureza): nome empresarial e fantasia.
    cpfs[90], cpfs[91] = FORA_DO_EI, FORA_DO_EI_FANTASIA
    procurados = set().union(*(_janelas(c) for c in cpfs.values()))
    # O CNPJ do nome 7/8 e os do catálogo não contêm janela de nenhum CPF sintético.
    assert _arquivos_com(raiz, procurados) == {}

    # Controle positivo: a mesma busca enxerga um número que não é CPF pelo formato e por
    # isso não é mascarado, então ela vê o texto dos nomes nos arquivos publicados.
    inteiros = {DOZE_DIGITOS, TREZE_DIGITOS}
    controle = _arquivos_com(raiz, inteiros)
    assert any(a.startswith("versoes/") and "estabelecimento" in a for a in controle)
    assert set().union(*controle.values()) == inteiros


def test_o_recorte_conta_os_nomes_mascarados(tmp_path: Path) -> None:
    recorte = ler_recorte_rfb(**_arquivos(tmp_path, _cenario_cpf()))
    # Nome empresarial: 1 a 4, 8 a 10, 13 e 14 trazem CPF; 5 a 7, 11, 12, 15 e 16 não.
    # Nome fantasia: 1, 2, 9, 10 e 13 trazem CPF. Cada campo mascarado conta uma vez.
    assert recorte.nomes_mascarados == 14


def test_nada_a_mascarar_conta_zero(tmp_path: Path) -> None:
    arquivos = _escrever_basicos(tmp_path, [_estab(1)], [_empresa(1, EI)])
    assert ler_recorte_rfb(**arquivos).nomes_mascarados == 0


# ----------------------------------------------- dado malformado não passa em silêncio


def _nul_no_nome(arquivos: dict[str, Path], nome: bytes) -> None:
    linha = [cnpj_sintetico(1)[:8], "x", EI, "49", "0,00", "05", ""]
    cabeca, _, resto = ";".join(f'"{c}"' for c in linha).encode().partition(b'"x"')
    arquivos["empresas"].write_bytes(cabeca + b'"' + nome + b'"' + resto + b"\n")


@pytest.mark.parametrize(
    "nome",
    [
        b"Titular Sint\x00etico " + cpf_sintetico(1).encode(),
        b"Titular "
        + cpf_sintetico(1)[:5].encode()
        + b"\x00"
        + cpf_sintetico(1)[5:].encode(),
        b"\x00",
    ],
    ids=["nul_no_texto", "nul_dentro_do_cpf", "so_nul"],
)
def test_byte_nulo_no_nome_do_empresario_recusa_a_carga_e_nada_e_publicado(
    tmp_path: Path, nome: bytes
) -> None:
    arquivos = _escrever_basicos(tmp_path / "rfb", [_estab(1)], [_empresa(1, EI)])
    _nul_no_nome(arquivos, nome)
    raiz = tmp_path / "catalogo"
    raiz.mkdir()
    antes = arvore(raiz)

    with pytest.raises(LoteRecusado) as erro:
        importar_rfb(raiz, versao_fonte="2026-11", **arquivos)

    assert {p.codigo for p in erro.value.problemas} == {"codificacao_inesperada"}
    assert {p.tabela for p in erro.value.problemas} == {"rfb_empresas"}
    mensagem = str(erro.value)  # cita tabela, linha e campo, nunca o valor
    assert not any(j in mensagem for j in _janelas(cpf_sintetico(1)))
    assert arvore(raiz) == antes
    assert versao_atual(raiz) is None


def test_recusa_de_outro_motivo_tambem_nao_publica_nome_com_cpf(
    tmp_path: Path,
) -> None:
    # Estabelecimento sem empresa correspondente: recusado, e o nome com CPF não vai a lugar algum.
    cenario = _cenario_cpf()
    arquivos = _arquivos(tmp_path / "rfb", cenario)
    empresas = arquivos["empresas"].read_bytes().splitlines(keepends=True)
    arquivos["empresas"].write_bytes(b"".join(empresas[1:]))  # tira a empresa do n=1
    raiz = tmp_path / "catalogo"
    with pytest.raises(LoteRecusado) as erro:
        importar_rfb(raiz, versao_fonte="2026-11", **arquivos)
    assert {p.codigo for p in erro.value.problemas} == {"empresa_ausente"}
    assert not raiz.exists() or arvore(raiz) == {}


def test_o_arquivo_de_empresas_sintetico_tem_o_cpf_para_o_teste_valer(
    tmp_path: Path,
) -> None:
    # Guarda dos testes acima: sem a máscara, o CPF estaria no recorte.
    arquivos = _arquivos(tmp_path, _cenario_cpf())
    bruto = arquivos["empresas"].read_text(encoding="iso-8859-1")
    assert re.search(re.escape(cpf_sintetico(2)), bruto)
    recorte = ler_recorte_rfb(**arquivos)
    assert all(
        cpf_sintetico(2) not in r["nome_empresarial"] for r in recorte.estabelecimentos
    )
