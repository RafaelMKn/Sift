"""Os hosts reais da #170 só podem aparecer em `test_extracao_hosts_reais.py`.

`linktr.ee`, `guiamais.com.br` e `web.whatsapp.com` estão em `dominios_excecoes.txt`, que vale
para todo `tests/`. Este teste mantém a exceção restrita ao módulo que prova a classificação
pelo nome do host: se outro arquivo de `tests/` citar um deles, o teste falha e cita o arquivo.
"""

from pathlib import Path

TESTES = Path(__file__).resolve().parents[1]
PERMITIDOS = frozenset({"test_extracao_hosts_reais.py", "dominios_excecoes.txt"})
HOSTS = ("linktr.ee", "guiamais.com.br", "web.whatsapp.com")
ESTE = Path(__file__).name


def fora_do_modulo_proprio(raiz: Path) -> list[str]:
    """`arquivo:linha: host` para cada citação dos hosts fora dos arquivos permitidos."""
    achados: list[str] = []
    for arquivo in sorted(raiz.rglob("*")):
        if not arquivo.is_file() or arquivo.name in PERMITIDOS | {ESTE}:
            continue
        if "__pycache__" in arquivo.parts:
            continue
        try:
            linhas = arquivo.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for numero, linha in enumerate(linhas, start=1):
            achados.extend(
                f"{arquivo.relative_to(raiz)}:{numero}: {host}"
                for host in HOSTS
                if host in linha.casefold()
            )
    return achados


def test_hosts_reais_so_aparecem_no_modulo_proprio():
    assert fora_do_modulo_proprio(TESTES) == []


def test_o_guarda_acusa_host_plantado_em_outro_arquivo(tmp_path):
    (tmp_path / "test_outro.py").write_text(
        'URL = "https://www.GuiaMais.com.br/x"\n', encoding="utf-8"
    )
    pasta = tmp_path / "fixtures"
    pasta.mkdir()
    (pasta / "pagina.html").write_text(
        "<p>ok</p>\n<a href='https://linktr.ee/a'>l</a>\n", encoding="utf-8"
    )
    (tmp_path / "test_extracao_hosts_reais.py").write_text(
        "X = 'https://web.whatsapp.com/'\n", encoding="utf-8"
    )
    assert fora_do_modulo_proprio(tmp_path) == [
        "fixtures/pagina.html:2: linktr.ee",
        "test_outro.py:1: guiamais.com.br",
    ]


def test_o_guarda_nao_acusa_host_so_no_modulo_proprio(tmp_path):
    (tmp_path / "test_extracao_hosts_reais.py").write_text(
        "X = 'https://linktr.ee/a https://web.whatsapp.com/'\n", encoding="utf-8"
    )
    assert fora_do_modulo_proprio(tmp_path) == []
