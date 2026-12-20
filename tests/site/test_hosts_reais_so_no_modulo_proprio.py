"""Os hosts reais da #170 só podem aparecer em `test_extracao_hosts_reais.py`.

`linktr.ee`, `guiamais.com.br` e `web.whatsapp.com` estão em `dominios_excecoes.txt`, que vale
para todo `tests/`. Este teste mantém a exceção restrita ao módulo que prova a classificação
pelo nome do host: se outro arquivo de `tests/` citar um deles, o teste falha e cita o arquivo.
A permissão vale para o caminho relativo completo a `tests/`, não para o nome do arquivo: um
homônimo em outra pasta também é acusado.
"""

from pathlib import Path

TESTES = Path(__file__).resolve().parents[1]
ESTE = Path(__file__).resolve().relative_to(TESTES).as_posix()
# Caminhos relativos à raiz de `tests/`: um arquivo homônimo em outra pasta não está autorizado.
PERMITIDOS = frozenset(
    {"site/test_extracao_hosts_reais.py", "engenharia/dominios_excecoes.txt", ESTE}
)
HOSTS = ("linktr.ee", "guiamais.com.br", "web.whatsapp.com")


def fora_do_modulo_proprio(raiz: Path) -> list[str]:
    """`arquivo:linha: host` para cada citação dos hosts fora dos caminhos permitidos."""
    achados: list[str] = []
    for arquivo in sorted(raiz.rglob("*")):
        relativo = arquivo.relative_to(raiz).as_posix()
        if not arquivo.is_file() or relativo in PERMITIDOS:
            continue
        if "__pycache__" in arquivo.parts:
            continue
        try:
            linhas = arquivo.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for numero, linha in enumerate(linhas, start=1):
            achados.extend(
                f"{relativo}:{numero}: {host}"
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
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "test_extracao_hosts_reais.py").write_text(
        "X = 'https://web.whatsapp.com/'\n", encoding="utf-8"
    )
    assert fora_do_modulo_proprio(tmp_path) == [
        "fixtures/pagina.html:2: linktr.ee",
        "test_outro.py:1: guiamais.com.br",
    ]


def test_o_guarda_nao_acusa_host_so_no_modulo_proprio(tmp_path):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "test_extracao_hosts_reais.py").write_text(
        "X = 'https://linktr.ee/a https://web.whatsapp.com/'\n", encoding="utf-8"
    )
    assert fora_do_modulo_proprio(tmp_path) == []


def test_o_guarda_acusa_arquivo_homonimo_em_outra_pasta(tmp_path):
    """A permissão vale para o caminho completo, não para o nome do arquivo."""
    conteudo = "X = 'https://linktr.ee/a'\n"
    for caminho in (
        "site/fixtures/test_extracao_hosts_reais.py",
        "fixtures/dominios_excecoes.txt",
        "site/fixtures/dominios_excecoes.txt",
        "engenharia/test_extracao_hosts_reais.py",
        "site/dominios_excecoes.txt",
        "outra/test_hosts_reais_so_no_modulo_proprio.py",
    ):
        arquivo = tmp_path / caminho
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(conteudo, encoding="utf-8")
    assert [a.split(":")[0] for a in fora_do_modulo_proprio(tmp_path)] == [
        "engenharia/test_extracao_hosts_reais.py",
        "fixtures/dominios_excecoes.txt",
        "outra/test_hosts_reais_so_no_modulo_proprio.py",
        "site/dominios_excecoes.txt",
        "site/fixtures/dominios_excecoes.txt",
        "site/fixtures/test_extracao_hosts_reais.py",
    ]


def test_o_guarda_aceita_os_caminhos_autorizados(tmp_path):
    conteudo = "X = 'https://linktr.ee/a https://web.whatsapp.com/'\n"
    for caminho in sorted(PERMITIDOS):
        arquivo = tmp_path / caminho
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(conteudo, encoding="utf-8")
    assert fora_do_modulo_proprio(tmp_path) == []
