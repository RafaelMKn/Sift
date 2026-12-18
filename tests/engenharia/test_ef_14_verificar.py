import os
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _verificar(grupo: str, diretorio: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — executa o script versionado com plugins sintéticos.
        [str(RAIZ / "verificar.sh"), grupo],
        cwd=RAIZ,
        env={**os.environ, "VERIFICAR_D": str(diretorio)},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


def test_e2e_executa_apenas_o_grupo_dedicado(tmp_path):
    (tmp_path / "py-canario.sh").write_text("exit 9\n", encoding="utf-8")
    (tmp_path / "e2e-jornadas.sh").write_text("exit 0\n", encoding="utf-8")

    resultado = _verificar("e2e", tmp_path)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert resultado.stdout.startswith("OK e2e-jornadas (")


def test_falha_e2e_e_reportada_no_grupo_dedicado_mas_nao_roda_em_tudo(tmp_path):
    for grupo in ("py", "web", "docs"):
        (tmp_path / f"{grupo}-ok.sh").write_text("exit 0\n", encoding="utf-8")
    (tmp_path / "e2e-jornadas.sh").write_text(
        "printf 'canário E2E\\n' >&2\nexit 23\n", encoding="utf-8"
    )

    dedicado = _verificar("e2e", tmp_path)
    assert dedicado.returncode == 23, dedicado.stdout + dedicado.stderr
    assert "FALHA e2e-jornadas" in dedicado.stdout
    assert "canário E2E" in dedicado.stderr

    tudo = _verificar("tudo", tmp_path)
    assert tudo.returncode == 0, tudo.stdout + tudo.stderr
    assert "e2e" not in tudo.stdout
    assert "canário" not in tudo.stderr
