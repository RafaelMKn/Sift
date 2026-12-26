"""Arquivos temporários da importação (#184): sem dado sem máscara e sem sobra (L-089).

A leitura da RFB guarda o recorte em bancos SQLite numa pasta temporária. O nome do
empresário individual traz o CPF e só é mascarado ao ser publicado (#129); se o banco
temporário guardasse o nome bruto, a interrupção da importação deixaria o CPF no disco.
Aqui a CLI real roda num processo novo, com um `TMPDIR` só do teste, e:

- varre os arquivos temporários na transição entre a RFB e o OSM atrás de CPFs sintéticos
  (o do empresário individual nunca pode aparecer; o de empresa comum é publicado como
  está e por isso entra sem máscara no banco da junção, que some em seguida);
- encerra a própria importação nessa transição, com SIGTERM e com SIGINT, e confere que
  nada sobrou na pasta temporária;
- simula falha de escrita no meio da junção e confere a recusa curta e a pasta limpa;
- encerra com SIGKILL, que nenhum tratador pega: sobra o que já estava no disco, e isso não
  tem CPF.

Só dados sintéticos: os CPFs saem de `cpf_sintetico` (verificadores inválidos de propósito).
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from catalogo_cli_sintetico import argumentos_importar
from test_catalogo_osm import escrever as escrever_osm
from test_catalogo_rfb import _empresa, _escrever_basicos, _estab
from test_catalogo_rfb_cpf import cpf_sintetico

from raio_x.catalogo import rfb as modulo_rfb
from raio_x.catalogo.rfb import CPF_MASCARA, recorte_rfb_em_disco

CPF_RAZAO = cpf_sintetico(1)  # no nome empresarial do empresário individual
CPF_FANTASIA = cpf_sintetico(2)  # no nome fantasia do mesmo empresário individual
CPF_EMPRESA_COMUM = cpf_sintetico(
    3
)  # no nome fantasia de uma empresa que não é individual
PROTEGIDOS = (CPF_RAZAO, CPF_FANTASIA)


def _pontuado(cpf: str) -> str:
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def _rfb(pasta: Path) -> dict[str, Path]:
    """Três estabelecimentos do recorte: o individual (CPF nos dois nomes), uma empresa
    comum com número de 11 dígitos no fantasia e um individual sem número."""
    estabs = [_estab(1), _estab(2), _estab(3)]
    estabs[0][4] = f"Loja {_pontuado(CPF_FANTASIA)}"
    estabs[1][4] = f"Filial {CPF_EMPRESA_COMUM}"
    empresas = [_empresa(1, "2135"), _empresa(2, "2062"), _empresa(3, "2135")]
    empresas[0][1] = f"Empresário Sintético {CPF_RAZAO}"
    return _escrever_basicos(pasta, estabs, empresas)


# ------------------------------------------------ o recorte publicado não muda de forma


def test_issue_184_so_o_individual_tem_o_cpf_mascarado(tmp_path: Path) -> None:
    arquivos = _rfb(tmp_path / "rfb")
    with recorte_rfb_em_disco(**arquivos) as recorte:  # type: ignore[arg-type]
        registros = list(recorte.registros())
        mascarados = recorte.nomes_mascarados
    por_nome = {r["nome_empresarial"]: r for r in registros}
    individual = por_nome[f"Empresário Sintético {CPF_MASCARA}"]
    assert individual["nome_fantasia"] == f"Loja {CPF_MASCARA}"
    comum = next(r for r in registros if r["natureza_juridica"] == "2062")
    assert (
        comum["nome_fantasia"] == f"Filial {CPF_EMPRESA_COMUM}"
    )  # público, sem máscara
    assert mascarados == 2  # razão e fantasia do individual
    assert all(CPF_RAZAO not in json.dumps(r) for r in registros)


# ------------------------------------------------------------- processo novo e TMPDIR

_PROGRAMA = """
import json, os, signal, sqlite3, sys, time
from pathlib import Path

sys.path[:0] = json.loads(sys.argv[1])
modo, tmp = sys.argv[2], Path(sys.argv[3])
protegidos = json.loads(sys.argv[4])
argv = json.loads(sys.argv[5])
from raio_x.catalogo import comandos, disco


def varrer():
    com_marcador, todos = [], []
    for pai, _, nomes in os.walk(tmp):
        for nome in nomes:
            todos.append(nome)
            dados = (Path(pai) / nome).read_bytes()
            if any(m.encode() in dados for m in protegidos):
                com_marcador.append(nome)
    return {"com_marcador": sorted(com_marcador), "arquivos": sorted(todos)}


def anunciar(onde):
    print("VARREDURA " + json.dumps({"onde": onde, **varrer()}), flush=True)


if modo == "escrita":
    gravar = disco.gravar

    def gravar_falho(con, comando, linhas):
        if "INTO registro" in comando:
            anunciar("juncao")
            raise sqlite3.OperationalError("database or disk is full")
        return gravar(con, comando, linhas)

    disco.gravar = gravar_falho
else:
    ler = comandos.ler_extrato

    def na_transicao(extrato, *, estabelecimentos):
        anunciar("transicao")
        if modo.startswith("SIG"):
            os.kill(os.getpid(), getattr(signal, modo))
            time.sleep(30)
        return ler(extrato, estabelecimentos=estabelecimentos)

    comandos.ler_extrato = na_transicao
sys.exit(comandos.executar(argv))
"""


def _importar(
    tmp_path: Path, modo: str
) -> tuple[subprocess.CompletedProcess[str], Path]:
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    rfb = _rfb(tmp_path / "entradas" / "rfb")["estabelecimentos"].parent
    osm = escrever_osm(tmp_path / "entradas")
    caminhos = [p for p in sys.path if p.endswith(("/src", "/tests"))]
    argv = argumentos_importar(tmp_path / "catalogo", rfb, osm)[1:]
    processo = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            _PROGRAMA,
            json.dumps(caminhos),
            modo,
            str(tmp),
            json.dumps([*PROTEGIDOS, _pontuado(CPF_RAZAO), _pontuado(CPF_FANTASIA)]),
            json.dumps(argv),
        ],
        check=False,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp), "HOME": str(tmp_path)},
        timeout=120,
    )
    return processo, tmp


def _varreduras(processo: subprocess.CompletedProcess[str]) -> list[dict[str, object]]:
    return [
        json.loads(linha.removeprefix("VARREDURA "))
        for linha in processo.stdout.splitlines()
        if linha.startswith("VARREDURA ")
    ]


def _sem_sobras(tmp: Path) -> list[str]:
    return sorted(str(p.relative_to(tmp)) for p in tmp.rglob("*"))


@pytest.mark.parametrize("modo", ["normal", "SIGTERM", "SIGINT"])
def test_issue_184_importacao_nao_deixa_cpf_nem_pasta_temporaria(
    tmp_path: Path, modo: str
) -> None:
    processo, tmp = _importar(tmp_path, modo)
    (varredura,) = _varreduras(processo)
    assert varredura["onde"] == "transicao"
    assert varredura["com_marcador"] == [], processo.stdout
    # Os bancos da junção já foram apagados quando a leitura do OSM começa.
    assert "parciais.db" not in varredura["arquivos"]  # type: ignore[operator]
    assert "empresas.db" not in varredura["arquivos"]  # type: ignore[operator]
    esperado = {
        "normal": [0],
        "SIGTERM": [128 + signal.SIGTERM],
        "SIGINT": [128 + signal.SIGINT, -signal.SIGINT],
    }[modo]
    assert processo.returncode in esperado, processo.stderr[-400:]
    assert _sem_sobras(tmp) == []
    for protegido in PROTEGIDOS:
        assert protegido not in processo.stdout + processo.stderr


def test_issue_184_falha_de_escrita_na_juncao_recusa_curto_e_limpa(
    tmp_path: Path,
) -> None:
    processo, tmp = _importar(tmp_path, "escrita")
    (varredura,) = _varreduras(processo)
    assert varredura["onde"] == "juncao"
    assert varredura["com_marcador"] == []
    assert processo.returncode == 1
    assert processo.stderr.startswith("Execução recusada: ")
    assert "Traceback" not in processo.stderr
    assert _sem_sobras(tmp) == []


def test_issue_184_encerramento_abrupto_deixa_so_dados_sem_cpf(tmp_path: Path) -> None:
    """SIGKILL não roda tratador nem `finally`: o que fica no disco não tem o CPF."""
    processo, tmp = _importar(tmp_path, "SIGKILL")
    assert processo.returncode == -signal.SIGKILL
    (varredura,) = _varreduras(processo)
    assert varredura["com_marcador"] == []
    for arquivo in tmp.rglob("*"):
        if arquivo.is_file():
            dados = arquivo.read_bytes()
            assert not any(p.encode() in dados for p in PROTEGIDOS), arquivo.name


def test_issue_184_o_banco_temporario_nao_guarda_nome_bruto_do_individual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Na hora de gravar cada tabela temporária, nenhum texto gravado traz o CPF protegido."""
    gravados: list[str] = []
    gravar = modulo_rfb.disco.gravar

    def espiar(con, comando, linhas):  # type: ignore[no-untyped-def]
        gravados.append(json.dumps(list(linhas), ensure_ascii=False))
        return gravar(con, comando, linhas)

    monkeypatch.setattr(modulo_rfb.disco, "gravar", espiar)
    arquivos = _rfb(tmp_path / "rfb")
    with recorte_rfb_em_disco(**arquivos) as recorte:  # type: ignore[arg-type]
        assert recorte.total == 3
    conjunto = "\n".join(gravados)
    assert gravados
    assert not any(p in conjunto for p in PROTEGIDOS)
    assert not any(_pontuado(p) in conjunto for p in PROTEGIDOS)
