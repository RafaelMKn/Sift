"""Primeira passada da leitura da RFB (#184): quais empresas não são empresário individual.

O nome fantasia só é publicado sem máscara quando a empresa não é individual. Para o texto
original não ficar na memória, a leitura decide a máscara ao ler o estabelecimento, e para
isso lê antes o arquivo de empresas (`_ler_naturezas`). Aqui:

- a passada vale a regra da leitura que grava as empresas: a última linha aceita decide e
  a linha com campo de codificação ruim nas colunas lidas não vale;
- ela não conta nem recusa nada por conta própria: lotes e recusas são os da leitura
  seguinte, na mesma ordem de antes (estabelecimentos primeiro).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_catalogo_rfb import _csv, _empresa, _escrever_basicos, _estab
from test_catalogo_rfb_cpf import cpf_sintetico

from raio_x.catalogo import rfb as modulo_rfb
from raio_x.catalogo.erros import LoteRecusado
from raio_x.catalogo.rfb import _Basicos, _ler_naturezas, recorte_rfb_em_disco

SUJO = "Raz\x85o"  # byte C1 isolado: campo com problema de codificação (M_C1)


def _basico(n: int) -> str:
    return _empresa(n)[0]


def _naturezas(tmp_path: Path, empresas: list[list[str]], lote: int = 50) -> _Basicos:
    arquivo = tmp_path / "empresas.csv"
    arquivo.write_bytes(_csv(empresas))
    return _ler_naturezas(arquivo, lote)


def test_issue_184_so_a_empresa_que_nao_e_individual_entra_no_conjunto(
    tmp_path: Path,
) -> None:
    conjunto = _naturezas(
        tmp_path, [_empresa(1, "2135"), _empresa(2, "2062"), _empresa(3, "9999")]
    )
    # Natureza desconhecida também não é individual: a junção a recusa depois.
    assert [_basico(n) in conjunto for n in (1, 2, 3, 4)] == [False, True, True, False]


def test_issue_184_a_ultima_linha_aceita_decide_a_natureza(tmp_path: Path) -> None:
    conjunto = _naturezas(
        tmp_path,
        [_empresa(1, "2062"), _empresa(1, "2135"), _empresa(2, "2135"), _empresa(2)],
    )
    assert _basico(1) not in conjunto
    assert _basico(2) in conjunto


def test_issue_184_linha_com_campo_ruim_nao_muda_a_natureza_como_na_leitura_real(
    tmp_path: Path,
) -> None:
    ruim_na_razao = _empresa(1, "2062")
    ruim_na_razao[1] = SUJO
    ruim_na_natureza = _empresa(2, "2062")
    ruim_na_natureza[2] = "21\x8535"
    nao_lida = _empresa(3, "2062")
    nao_lida[5] = SUJO  # coluna que a leitura não usa: a linha vale
    conjunto = _naturezas(
        tmp_path,
        [
            _empresa(1, "2135"),
            ruim_na_razao,
            _empresa(2, "2062"),
            ruim_na_natureza,
            _empresa(3, "2135"),
            nao_lida,
        ],
    )
    assert _basico(1) not in conjunto  # a linha da empresa comum foi descartada
    assert _basico(2) in conjunto  # idem a do individual
    assert _basico(3) in conjunto  # a coluna não lida não descarta nada


def test_issue_184_recusa_da_primeira_passada_so_a_interrompe(tmp_path: Path) -> None:
    arquivo = tmp_path / "empresas.csv"
    arquivo.write_bytes(_csv([_empresa(1, "2062"), _empresa(2)[:-1]]))
    conjunto = _ler_naturezas(arquivo, 50)  # não levanta: a recusa vem da leitura real
    assert isinstance(conjunto, _Basicos)


def test_issue_184_com_dois_arquivos_ruins_a_recusa_continua_a_dos_estabelecimentos(
    tmp_path: Path,
) -> None:
    arquivos = _escrever_basicos(tmp_path, [_estab(1)], [_empresa(1)])
    arquivos["estabelecimentos"].write_bytes(_csv([_estab(1)[:-1]]))
    arquivos["empresas"].write_bytes(_csv([_empresa(1)[:-1]]))
    with pytest.raises(LoteRecusado) as recusa, recorte_rfb_em_disco(**arquivos):  # type: ignore[arg-type]
        pass
    (problema,) = recusa.value.problemas
    assert (problema.codigo, problema.tabela) == (
        "colunas_inesperadas",
        "rfb_estabelecimentos",
    )


def test_issue_184_a_primeira_passada_nao_muda_as_contagens_de_lotes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arquivos = _escrever_basicos(
        tmp_path / "rfb",
        [_estab(n) for n in range(1, 8)],
        [_empresa(n) for n in range(1, 8)],
    )
    with recorte_rfb_em_disco(**arquivos, tamanho_lote=3) as recorte:  # type: ignore[arg-type]
        com_a_passada = (recorte.lotes_lidos, recorte.maior_lote, recorte.total)
    monkeypatch.setattr(modulo_rfb, "_ler_naturezas", lambda *_: _Basicos())
    with recorte_rfb_em_disco(**arquivos, tamanho_lote=3) as recorte:  # type: ignore[arg-type]
        sem_a_passada = (recorte.lotes_lidos, recorte.maior_lote, recorte.total)
    assert com_a_passada == sem_a_passada
    assert com_a_passada[2] == 7


# ------- CNPJ básico fora do padrão de 8 dígitos ASCII: o lado seguro (L-089, L-098)

FORA_DO_PADRAO = "1234567²"  # oito caracteres que `isdigit` aceita, mas não são ASCII
NUMERO = cpf_sintetico(1)  # verificadores errados (o gerador confere)


def test_issue_184_basico_fora_do_padrao_nao_entra_no_conjunto(tmp_path: Path) -> None:
    comum_fora = _empresa(1)
    comum_fora[0] = "B0000001"  # oito caracteres, uma letra
    curto = _empresa(2)
    curto[0] = "123"
    superscrito = _empresa(3)
    superscrito[0] = FORA_DO_PADRAO
    conjunto = _naturezas(tmp_path, [comum_fora, curto, superscrito, _empresa(4)])
    assert [e[0] in conjunto for e in (comum_fora, curto, superscrito)] == [False] * 3
    assert _basico(4) in conjunto  # o de 8 dígitos ASCII segue valendo


def _fantasia_publicada(pasta: Path, basico: str, natureza: str) -> tuple[str, int]:
    """Nome fantasia publicado e `nomes_mascarados` da leitura de um estabelecimento."""
    estabelecimento, empresa = _estab(1), _empresa(1, natureza)
    estabelecimento[0] = empresa[0] = basico
    estabelecimento[4] = f"Loja {NUMERO} Alfa"
    arquivos = _escrever_basicos(pasta, [estabelecimento], [empresa])
    with recorte_rfb_em_disco(**arquivos, tamanho_lote=3) as recorte:  # type: ignore[arg-type]
        (registro,) = list(recorte.registros())
        return str(registro["nome_fantasia"]), recorte.nomes_mascarados


MASCARADO = "Loja " + modulo_rfb.CPF_MASCARA + " Alfa"


def test_issue_184_estabelecimento_de_basico_fora_do_padrao_sai_mascarado_e_contado(
    tmp_path: Path,
) -> None:
    """Empresa que não é individual, mas cujo básico a primeira passada não guarda."""
    assert _fantasia_publicada(tmp_path / "a", FORA_DO_PADRAO, "2062") == (MASCARADO, 1)
    assert _fantasia_publicada(tmp_path / "b", FORA_DO_PADRAO, "2135") == (MASCARADO, 1)


def test_issue_184_basico_de_8_digitos_ascii_publica_o_nome_da_empresa_comum_como_veio(
    tmp_path: Path,
) -> None:
    assert _fantasia_publicada(tmp_path / "a", "12345678", "2062") == (
        f"Loja {NUMERO} Alfa",
        0,
    )
    assert _fantasia_publicada(tmp_path / "b", "12345678", "2135") == (MASCARADO, 1)
