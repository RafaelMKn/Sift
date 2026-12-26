"""Leitor desligado do CNES (#304). Todas as linhas são sintéticas."""

import csv
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict
from datetime import date
from io import StringIO
from itertools import islice
from pathlib import Path

import pytest

from catalogo_sintetico import cnpj_sintetico
from raio_x.catalogo import ParametroInvalido
from raio_x.catalogo.cnes import ler_cnes

RAIZ = Path(__file__).resolve().parents[1]
DATA = date(2026, 1, 2)
CNPJ = cnpj_sintetico(1)
CPF = "000.000.000-00"
EMAIL = "restrito@example.invalid"
TELEFONE = "(00) 90000-0000"
CAMPOS = {
    "CO_CNES": "0000001",
    "NU_CNPJ": CNPJ,
    "NU_CNPJ_MANTENEDORA": "",
    "NO_RAZAO_SOCIAL": "Clínica Sintética 123456 Ltda",
    "NO_FANTASIA": 'Teste; "Sul"',
    "TP_UNIDADE": "05",
    "CO_IBGE": "000001",
    "CO_UF": "00",
    "CO_NATUREZA_JUR": "2062",
}
CABECALHO = ";".join(CAMPOS).encode() + b"\n"


def _csv(*campos: str) -> bytes:
    saida = StringIO()
    csv.writer(saida, delimiter=";").writerow(campos)
    return saida.getvalue().encode()


def _linha(**mudancas: str) -> bytes:
    return _csv(*(CAMPOS | mudancas).values())


def test_cabecalho_do_estudo_credito_e_campos_fechados(
    caplog: pytest.LogCaptureFixture,
) -> None:
    estudo = (RAIZ / "docs/coleta/fontes-de-nicho-e-reputacao.md").read_text(
        encoding="utf-8"
    )
    linha = next(
        texto
        for texto in estudo.splitlines()
        if texto.startswith("| Cabeçalho do CSV |")
    )
    credito = next(
        texto for texto in estudo.splitlines() if texto.startswith("| Crédito |")
    )
    link = credito.split("](")[-1].split(")")[0]
    assert link.endswith("/cnes-cadastro-nacional-de-estabelecimentos-de-saude")
    colunas = re.findall(r"`([A-Z_]+)`", linha)
    assert len(colunas) == 36
    colunas += ["FUTURA", "NO_USUARIO_GEO", "CO_USUARIO", "NU_CPF"]
    dados = CAMPOS | {"NU_TELEFONE": TELEFONE, "NO_EMAIL": EMAIL, "NU_CPF": CPF}
    arquivo = [
        b"\xef\xbb\xbf" + _csv(*colunas),
        _csv(*(dados.get(c, "restrito") for c in colunas)),
    ]
    descartes: Counter[str] = Counter()
    [registro] = ler_cnes(arquivo, data_arquivo=DATA, descartes=descartes)
    assert asdict(registro) == {
        "codigo_cnes": "0000001",
        "cnpj": CNPJ,
        "razao_social": CAMPOS["NO_RAZAO_SOCIAL"],
        "nome_fantasia": CAMPOS["NO_FANTASIA"],
        "tipo_unidade": "05",
        "municipio": "000001",
        "uf": "00",
        "natureza_juridica": "2062",
        "credito": "Fonte: CNES, Ministério da Saúde",
        "link": link,
        "data_arquivo": DATA,
    }
    assert not descartes and not caplog.records


def test_limite_de_digitos_no_nome_e_codigo_invalido() -> None:
    linha = _linha(
        NO_FANTASIA="Unidade 1234567", NO_RAZAO_SOCIAL="Unidade 12345678", CO_CNES=EMAIL
    )
    [r] = ler_cnes([CABECALHO, linha], data_arquivo=DATA, descartes=Counter())
    assert r.nome_fantasia == "Unidade 1234567"
    assert r.razao_social is r.codigo_cnes is None


@pytest.mark.parametrize(
    ("proprio", "mantenedora", "motivo"),
    [
        (CNPJ, "", None),
        (CNPJ, cnpj_sintetico(2), None),
        (f"{CNPJ[:8]}/{CNPJ[8:12]}-{CNPJ[12:]}", "", None),
        (" ", "", "cnpj_ausente"),
        ("", CNPJ, "so_mantenedora"),
        (CPF, CNPJ, "cpf"),
        ("0" * 11, "", "cpf"),
        (CNPJ[:-1] + str((int(CNPJ[-1]) + 1) % 10), CNPJ, "cnpj_invalido"),
        ("0" * 14, "", "cnpj_invalido"),
        ("x" + CNPJ, "", "cnpj_invalido"),
    ],
)
def test_so_cnpj_proprio(
    proprio: str, mantenedora: str, motivo: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    descartes: Counter[str] = Counter()
    linha = _linha(NU_CNPJ=proprio, NU_CNPJ_MANTENEDORA=mantenedora)
    saida = list(
        ler_cnes([CABECALHO, linha, linha], data_arquivo=DATA, descartes=descartes)
    )
    assert [r.cnpj for r in saida] == ([] if motivo else [CNPJ, CNPJ])
    assert dict(descartes) == ({motivo: 2} if motivo else {})
    assert not caplog.records


@pytest.mark.parametrize("natureza", ["2135", "", "9999", "2062", "206-2"])
def test_nomes_por_natureza(natureza: str) -> None:
    linha = _linha(CO_NATUREZA_JUR=natureza)
    [r] = ler_cnes([CABECALHO, linha], data_arquivo=DATA, descartes=Counter())
    if natureza in {"2062", "206-2"}:
        assert (r.razao_social, r.nome_fantasia) == (
            CAMPOS["NO_RAZAO_SOCIAL"],
            CAMPOS["NO_FANTASIA"],
        )
    else:
        assert r.razao_social is r.nome_fantasia is None


@pytest.mark.parametrize(
    "marcador",
    [
        CPF,
        TELEFONE,
        EMAIL,
        "0" * 11,
        "0000-0000",
        "０" * 11,
        "000 por 000 por 000 por 00",
    ],
)
def test_contato_ou_cpf_em_campo_permitido(
    marcador: str, caplog: pytest.LogCaptureFixture
) -> None:
    linha = _linha(
        **{k: marcador for k in CAMPOS if k not in {"CO_NATUREZA_JUR", "NU_CNPJ"}}
    )
    [r] = ler_cnes([CABECALHO, linha], data_arquivo=DATA, descartes=Counter())
    assert marcador not in repr(r)
    assert not caplog.records


@pytest.mark.parametrize(
    "cabecalho",
    [
        None,
        b"",
        b"\xff",
        b'"quebrado',
        CABECALHO.rstrip() + b";NU_CNPJ\n",
        *(_csv(*(EMAIL if c == ausente else c for c in CAMPOS)) for ausente in CAMPOS),
    ],
)
def test_recusa_antes_dos_dados(
    cabecalho: bytes | None, caplog: pytest.LogCaptureFixture
) -> None:
    def arquivo() -> Iterator[bytes]:
        if cabecalho is None:
            return
        yield cabecalho
        pytest.fail("consumiu os dados")

    with pytest.raises(ParametroInvalido, match="^Cabeçalho do CNES inválido") as erro:
        list(ler_cnes(arquivo(), data_arquivo=DATA, descartes=Counter()))
    assert erro.value.__context__ is None
    assert EMAIL not in repr(erro.value)
    assert not caplog.records


def test_recupera_apos_falha_sem_eco(caplog: pytest.LogCaptureFixture) -> None:
    linhas = [
        CABECALHO,
        _linha(),
        _csv(CPF, EMAIL),
        b'"aberta\n',
        _linha(NU_CNPJ=CPF),
        _linha() + b"\xff",
        _linha(NU_CNPJ=EMAIL),
        _linha(NU_CNPJ=cnpj_sintetico(2)),
    ]
    for _ in range(2):
        descartes: Counter[str] = Counter()
        saida = list(ler_cnes(linhas, data_arquivo=DATA, descartes=descartes))
        assert [r.cnpj for r in saida] == [CNPJ, cnpj_sintetico(2)]
        assert dict(descartes) == {
            "linha_invalida": 2,
            "codificacao_invalida": 1,
            "cpf": 1,
            "cnpj_invalido": 1,
        }
        assert all(m not in repr(saida) for m in (EMAIL, CPF))
        assert not caplog.records


def test_consumo_limitado() -> None:
    consumidas = 0

    def grande() -> Iterator[bytes]:
        nonlocal consumidas
        yield CABECALHO
        for n in range(1_000_000):
            consumidas += 1
            assert consumidas <= 12
            yield _linha(CO_NATUREZA_JUR="2135", NU_CNPJ=cnpj_sintetico(n))

    registros = ler_cnes(grande(), data_arquivo=DATA, descartes=Counter())
    assert consumidas == 0
    for i, registro in enumerate(islice(registros, 12), 1):
        assert consumidas == i
        assert registro.nome_fantasia is registro.razao_social is None
    assert consumidas == 12


def test_data_invalida_nao_vira_metadado() -> None:
    with pytest.raises(ParametroInvalido, match="^Data do arquivo") as erro:
        list(ler_cnes([CABECALHO, _linha()], data_arquivo=EMAIL, descartes=Counter()))  # type: ignore[arg-type]
    assert EMAIL not in repr(erro.value)


def test_nenhum_modulo_de_producao_importa_o_leitor() -> None:
    import ast

    for caminho in (RAIZ / "src/raio_x").rglob("*.py"):
        texto = caminho.read_text(encoding="utf-8")
        if "cnes" not in texto:
            continue
        for no in ast.walk(ast.parse(texto)):
            if isinstance(no, ast.ImportFrom):
                assert "cnes" not in (no.module or "").split("."), caminho
            if isinstance(no, (ast.Import, ast.ImportFrom)):
                assert all("cnes" not in nome.name.split(".") for nome in no.names), (
                    caminho
                )
            if isinstance(no, ast.Constant):
                assert no.value != "raio_x.catalogo.cnes", caminho
