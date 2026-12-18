import shutil
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "ef_11" / "duplicacao.ts"


def verificar(diretorio):
    bash = shutil.which("bash")
    assert bash is not None
    return subprocess.run(  # noqa: S603 — plugin local, fixture em diretório temporário.
        [
            bash,
            "verificar.d/web-jscpd.sh",
            str(diretorio),
            str(diretorio / "relatorio"),
        ],
        cwd=RAIZ,
        capture_output=True,
        check=False,
        text=True,
    )


def test_jscpd_detecta_bloco_duplicado_acima_do_teto(tmp_path):
    shutil.copy(FIXTURE, tmp_path / "original.ts")
    ok = verificar(tmp_path)
    assert ok.returncode == 0, ok.stdout + ok.stderr

    shutil.copy(FIXTURE, tmp_path / "copia.ts")
    canario = verificar(tmp_path)
    assert canario.returncode == 1, canario.stdout + canario.stderr
    assert "original.ts" in canario.stdout and "copia.ts" in canario.stdout
