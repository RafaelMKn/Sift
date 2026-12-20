"""O benchmark de memória (#184) não apaga o que já existe na pasta de saída (L-011).

`medir.py comparar` cria uma pasta por cenário dentro de `--pasta`. Uma pasta de saída que
já tem conteúdo (resultado anterior, dados de outra coisa) é recusada antes de qualquer
efeito: nada é apagado, sobrescrito nem criado.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

MEDIR = (
    Path(__file__).resolve().parents[1]
    / "experiments"
    / "catalogo_memoria"
    / "medir.py"
)
RAIZ = MEDIR.parents[2]
PEQUENO = [
    "--rfb-recorte", "20",
    "--rfb-fora", "40",
    "--osm-pontos", "5",
    "--osm-fora", "5",
    "--minimo-disponivel-mib", "64",
]  # fmt: skip


def _comparar(pasta: Path) -> subprocess.CompletedProcess[str]:
    ambiente = {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": f"{RAIZ / 'src'}:{RAIZ / 'experiments'}",
        "TMPDIR": str(pasta.parent),
    }
    return subprocess.run(  # noqa: S603
        [sys.executable, str(MEDIR), "comparar", "--pasta", str(pasta), *PEQUENO],
        check=False,
        capture_output=True,
        text=True,
        env=ambiente,
        timeout=180,
    )


@pytest.mark.parametrize("preexistente", ["simples", "dobrada", "outra"])
def test_issue_184_comparar_recusa_pasta_com_conteudo_e_nao_apaga_nada(
    tmp_path: Path, preexistente: str
) -> None:
    pasta = tmp_path / "saida"
    (pasta / preexistente).mkdir(parents=True)
    sentinela = pasta / preexistente / "resultado-anterior.json"
    sentinela.write_text('{"nao": "apagar"}', encoding="utf-8")
    antes = sorted(p.relative_to(pasta) for p in pasta.rglob("*"))

    processo = _comparar(pasta)

    assert processo.returncode == 2, processo.stderr[-400:]
    assert "já tem conteúdo" in processo.stderr
    assert "Traceback" not in processo.stderr
    assert sentinela.read_text(encoding="utf-8") == '{"nao": "apagar"}'
    assert sorted(p.relative_to(pasta) for p in pasta.rglob("*")) == antes


def test_issue_184_comparar_recusa_arquivo_no_lugar_da_pasta(tmp_path: Path) -> None:
    arquivo = tmp_path / "saida"
    arquivo.write_text("nao-e-pasta", encoding="utf-8")
    processo = _comparar(arquivo)
    assert processo.returncode == 2
    assert arquivo.read_text(encoding="utf-8") == "nao-e-pasta"


@pytest.mark.parametrize("existe", [False, True])
def test_issue_184_comparar_roda_em_pasta_inexistente_ou_vazia(
    tmp_path: Path, existe: bool
) -> None:
    pasta = tmp_path / "saida"
    if existe:
        pasta.mkdir()
    processo = _comparar(pasta)
    assert processo.returncode == 0, processo.stderr[-600:]
    assert sorted(p.name for p in pasta.iterdir()) == ["dobrada", "simples"]
    assert (pasta / "simples" / "medida.json").is_file()
