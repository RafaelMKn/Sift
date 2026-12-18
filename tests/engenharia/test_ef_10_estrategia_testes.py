from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"
FIXTURES = Path(__file__).parent / "fixtures" / "ef_10"


@pytest.fixture
def pytest_do_projeto(pytester, monkeypatch):
    (pytester.path / "pyproject.toml").write_bytes(PYPROJECT.read_bytes())
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.delenv("PYTEST_PLUGINS", raising=False)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")

    def rodar(*args):
        return pytester.runpytest_subprocess("-q", *args, timeout=15)

    return rodar


@pytest.fixture
def arquivo_socket(pytester):
    return pytester.makepyfile(
        test_socket=(FIXTURES / "socket.py.txt").read_text(encoding="utf-8")
    ).name


def test_pytest_bloqueia_socket_ip_por_padrao(arquivo_socket, pytest_do_projeto):
    ok = pytest_do_projeto(f"{arquivo_socket}::test_sem_rede_ip")
    assert ok.ret == pytest.ExitCode.OK
    ok.assert_outcomes(passed=1)

    canario = pytest_do_projeto(f"{arquivo_socket}::test_abre_socket_ip")
    assert canario.ret == pytest.ExitCode.TESTS_FAILED
    canario.assert_outcomes(failed=1)
    canario.stdout.fnmatch_lines(
        ["*SocketBlockedError: A test tried to use socket.socket.*"]
    )


def test_pytest_aceita_excecao_apenas_para_os_hosts_listados(
    arquivo_socket, pytest_do_projeto
):
    ok = pytest_do_projeto(f"{arquivo_socket}::test_conecta_em_localhost")
    assert ok.ret == pytest.ExitCode.OK
    ok.assert_outcomes(passed=1)

    canario = pytest_do_projeto(f"{arquivo_socket}::test_conecta_em_host_fora_da_lista")
    assert canario.ret == pytest.ExitCode.TESTS_FAILED
    canario.assert_outcomes(failed=1)
    canario.stdout.fnmatch_lines(['*SocketConnectBlockedError:*with host "127.0.0.2"*'])


def test_pytest_reprova_marcador_desconhecido(pytester, pytest_do_projeto):
    registrados = (FIXTURES / "marcadores.py.txt").read_text(encoding="utf-8")
    desconhecido = (FIXTURES / "marcador_desconhecido.py.txt").read_text(
        encoding="utf-8"
    )
    pytester.makepyfile(test_registrados=registrados, test_desconhecido=desconhecido)

    ok = pytest_do_projeto("test_registrados.py")
    assert ok.ret == pytest.ExitCode.OK
    ok.assert_outcomes(passed=1)

    canario = pytest_do_projeto("test_desconhecido.py")
    assert canario.ret == pytest.ExitCode.INTERRUPTED
    canario.assert_outcomes(errors=1)
    canario.stdout.fnmatch_lines(["*'marcador_inexistente' not found in `markers`*"])


def test_pytest_exclui_execucoes_manuais_por_padrao(pytester, pytest_do_projeto):
    pytester.makepyfile(
        test_selecao=(FIXTURES / "selecao.py.txt").read_text(encoding="utf-8")
    )
    ok = pytest_do_projeto("test_selecao.py")
    assert ok.ret == pytest.ExitCode.OK
    ok.assert_outcomes(passed=1, deselected=3)

    # A seleção explícita substitui a padrão. O canário não chama a API real.
    canario = pytest_do_projeto("test_selecao.py", "-m", "llm")
    assert canario.ret == pytest.ExitCode.TESTS_FAILED
    canario.assert_outcomes(failed=1, deselected=3)
    canario.stdout.fnmatch_lines(["*Failed: executou canário llm*"])
