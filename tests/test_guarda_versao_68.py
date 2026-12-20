"""Guarda de versão na gravação e recusas da CLI (#68).

Cobre quatro pontos, todos com fixtures sintéticas (`example.com`):

1. `conferir_resultado_gravavel` recusa versão declarada que não é inteira (texto,
   decimal, booleano, nulo, lista, objeto), menor que 1 ou maior que a vigente, sem
   tocar no arquivo (hash igual antes e depois). Legado sem `versao_esquema` e versões
   inteiras de 1 a 2 seguem graváveis.
2. A recusa vale pelos pontos de entrada reais da coleta: `sift coletar`, `sift rodar`,
   o módulo `raio_x.coleta` e `salvar_coleta` (lote da web), sem abrir o navegador.
3. `sift db importar` recusa `resultado.json` ilegível, de versão futura ou inválida
   antes de conectar ao banco, com motivo no stderr, exit 1 e sem traceback.
4. `sift rodar` valida `config_ia.json` antes de iniciar a coleta.

O item 2 da issue (gravador da coleta direta pelo helper versionado) entrou com a #28;
os testes dele estão em `test_coleta_envelope_versao.py`.
"""

import hashlib
import json
import os
import subprocess
import sys

import pytest

from raio_x import arquivos, cli, coleta
from raio_x.pipeline import salvar_coleta
from raio_x.portfolio import Portfolio, PortfolioCorrompido, PortfolioVersaoInvalida
from raio_x.provedores_ia import ConfigIA

URL = "https://www.example.com/"
# Fixture sintética: só o endereço aparece na saída, nunca o valor de versão declarado.
VALOR_SINTETICO = "versao-sintetica-nao-ecoar"
VERSAO_VIGENTE = arquivos.VERSAO_ESQUEMA_RESULTADO

MENSAGEM_INVALIDA = (
    "resultado.json: versão de esquema inválida (esperado: inteiro de 1 a "
    f"{VERSAO_VIGENTE}). O arquivo não foi alterado."
)


def _nao_suportada(nome: str, suportada: int) -> str:
    """Motivo da recusa de versão inteira fora do suportado: sem o valor recebido (L-036)."""
    return (
        f"{nome}: versão de esquema não suportada por esta versão do Sift "
        f"(suportada: {suportada}). O arquivo não foi alterado."
    )


MENSAGEM_NAO_SUPORTADA = _nao_suportada("resultado.json", VERSAO_VIGENTE)


def _envelope(versao) -> bytes:
    corpo = {"versao_esquema": versao, "dados": [{"id": "fixture-a-preservar"}]}
    return json.dumps(corpo).encode("utf-8")


# (id, bytes do resultado.json, mensagem esperada na recusa)
RECUSADOS = [
    ("texto", _envelope("2"), MENSAGEM_INVALIDA),
    ("texto-nao-numerico", _envelope(VALOR_SINTETICO), MENSAGEM_INVALIDA),
    ("texto-vazio", _envelope(""), MENSAGEM_INVALIDA),
    ("decimal-igual-a-vigente", _envelope(2.0), MENSAGEM_INVALIDA),
    ("decimal", _envelope(2.5), MENSAGEM_INVALIDA),
    ("decimal-menor", _envelope(0.5), MENSAGEM_INVALIDA),
    ("booleano-true", _envelope(True), MENSAGEM_INVALIDA),
    ("booleano-false", _envelope(False), MENSAGEM_INVALIDA),
    ("nulo", _envelope(None), MENSAGEM_INVALIDA),
    ("lista", _envelope([2]), MENSAGEM_INVALIDA),
    ("objeto", _envelope({"v": 2}), MENSAGEM_INVALIDA),
    ("zero", _envelope(0), MENSAGEM_INVALIDA),
    ("negativo", _envelope(-1), MENSAGEM_INVALIDA),
    ("negativo-grande", _envelope(-(10**12)), MENSAGEM_INVALIDA),
    ("sem-dados", b'{"versao_esquema": "2"}', MENSAGEM_INVALIDA),
    ("futura-logo-acima", _envelope(VERSAO_VIGENTE + 1), MENSAGEM_NAO_SUPORTADA),
    ("futura", _envelope(99), MENSAGEM_NAO_SUPORTADA),
    ("futura-enorme", _envelope(10**12), MENSAGEM_NAO_SUPORTADA),
]
IDS_RECUSADOS = [caso[0] for caso in RECUSADOS]

# Sem recusa: ausente (tratado à parte), legado sem `versao_esquema` e inteiros de 1 a 2.
GRAVAVEIS = [
    ("legado-lista", b'[{"id": "antigo"}]'),
    ("legado-objeto", b'{"a": 1}'),
    ("legado-vazio-valido", b"[]"),
    ("versao-1", _envelope(1)),
    ("versao-vigente", _envelope(VERSAO_VIGENTE)),
]


def _arvore(pasta):
    return {
        str(p.relative_to(pasta)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in pasta.rglob("*")
        if p.is_file()
    }


def _sha(caminho) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def _saida_com(tmp_path, conteudo: bytes):
    saida = tmp_path / "saida"
    saida.mkdir()
    (saida / "resultado.json").write_bytes(conteudo)
    (saida / "001.md").write_text("evidência a preservar", encoding="utf-8")
    return saida


def _entrada(tmp_path):
    caminho = tmp_path / "entrada.csv"
    caminho.write_text(f"url_bruta\n{URL}\n", encoding="utf-8")
    return caminho


class _BuscadorFalso:
    abertos = 0

    def __init__(self, *args, **kwargs):
        type(self).abertos += 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __call__(self, url):
        raise AssertionError("a coleta não deveria buscar nenhuma URL")


@pytest.fixture
def buscador_falso(monkeypatch):
    _BuscadorFalso.abertos = 0
    monkeypatch.setattr(coleta, "Crawl4AIBuscador", _BuscadorFalso)
    return _BuscadorFalso


# ----------------------------------------------- 1. guarda (matriz de casos, L-005)
@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in RECUSADOS],
    ids=IDS_RECUSADOS,
)
def test_issue_68_guarda_recusa_versao_invalida_sem_alterar_o_arquivo(
    tmp_path, conteudo, mensagem
):
    alvo = tmp_path / "pasta-interna" / "resultado.json"
    alvo.parent.mkdir()
    alvo.write_bytes(conteudo)
    antes = _sha(alvo)

    with pytest.raises(arquivos.VersaoEsquemaNaoSuportada) as erro:
        arquivos.conferir_resultado_gravavel(alvo)

    assert str(erro.value) == mensagem
    assert "pasta-interna" not in str(erro.value)  # só o nome do arquivo
    assert VALOR_SINTETICO not in str(erro.value)  # o valor declarado não é ecoado
    assert _sha(alvo) == antes
    assert sorted(p.name for p in alvo.parent.iterdir()) == ["resultado.json"]


@pytest.mark.parametrize(
    ("conteudo"), [c[1] for c in GRAVAVEIS], ids=[c[0] for c in GRAVAVEIS]
)
def test_issue_68_guarda_aceita_legado_e_versoes_inteiras_validas(tmp_path, conteudo):
    alvo = tmp_path / "resultado.json"
    alvo.write_bytes(conteudo)
    antes = _sha(alvo)

    assert arquivos.conferir_resultado_gravavel(alvo) is None

    assert _sha(alvo) == antes


def test_issue_68_guarda_aceita_arquivo_ausente_sem_cria_lo(tmp_path):
    alvo = tmp_path / "resultado.json"

    assert arquivos.conferir_resultado_gravavel(alvo) is None

    assert not alvo.exists()


def test_issue_68_recusa_de_versao_nao_vira_o_erro_de_leitura_generico():
    # A recusa herda do tipo que a CLI e a web já tratam como "recusa de versão".
    assert issubclass(arquivos.VersaoEsquemaNaoSuportada, ValueError)


# ------------------------------- 2. recusa pelos pontos de entrada reais da coleta
@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in RECUSADOS],
    ids=IDS_RECUSADOS,
)
def test_issue_68_salvar_coleta_recusa_antes_de_gravar_md(tmp_path, conteudo, mensagem):
    # Caminho do lote pela web (`tarefas._processar` chama `salvar_coleta`).
    saida = _saida_com(tmp_path, conteudo)
    antes = _arvore(tmp_path)
    registros = [{"id": "7", "evidencia": {"markdown": "novo"}}]

    with pytest.raises(arquivos.VersaoEsquemaNaoSuportada) as erro:
        salvar_coleta(registros, saida)

    assert str(erro.value) == mensagem
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize("comando", ["coletar", "rodar"])
@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in RECUSADOS],
    ids=IDS_RECUSADOS,
)
def test_issue_68_cli_coleta_recusa_antes_do_navegador(
    tmp_path, capsys, buscador_falso, comando, conteudo, mensagem
):
    saida = _saida_com(tmp_path, conteudo)
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    assert cli.main([comando, str(entrada), str(saida)]) == 1

    captura = capsys.readouterr()
    assert captura.err == f"Execução recusada: {mensagem}\n"
    assert captura.out == ""
    assert "Traceback" not in captura.err
    assert buscador_falso.abertos == 0
    assert _arvore(tmp_path) == antes


def _executar(argumentos, tmp_path, **opcoes):
    return subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, *argumentos],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=tmp_path,
        **opcoes,
    )


# Pelos executáveis reais só a prova de ponta a ponta (saída 1, motivo, sem traceback):
# um valor inválido e uma versão futura por comando. A matriz completa roda em processo.
# Cada subprocesso custa cerca de 2,4 s e o job `python` tem 20 min (`timeout-minutes` do job `python` em `.github/workflows/ci.yml`; L-042).
SUBPROCESSO = [caso for caso in RECUSADOS if caso[0] in {"texto", "futura"}]


@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in SUBPROCESSO],
    ids=[c[0] for c in SUBPROCESSO],
)
@pytest.mark.parametrize(
    "modulo",
    [["-m", "raio_x", "coletar"], ["-m", "raio_x", "rodar"], ["-m", "raio_x.coleta"]],
    ids=["sift-coletar", "sift-rodar", "coleta-direta"],
)
def test_issue_68_executavel_real_recusa_sem_traceback_e_sem_navegador(
    tmp_path, modulo, conteudo, mensagem
):
    saida = _saida_com(tmp_path, conteudo)
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    proc = _executar([*modulo, str(entrada), str(saida)], tmp_path)

    # Sem `crawl4ai` instalado, abrir o navegador falharia com outro erro: o stderr
    # exato prova que a recusa de versão veio antes dele.
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == f"Execução recusada: {mensagem}\n"
    assert "Traceback" not in proc.stderr
    assert proc.stdout == ""
    assert _arvore(tmp_path) == antes


# ------------------------------------------------- 3. `sift db importar` recusa
DATABASE_URL_SINTETICA = (
    "postgresql://banco.invalid:5432/sintetico"  # sem credencial (L-038)
)

IMPORTAR_RECUSADOS = [
    ("futura", _envelope(99), MENSAGEM_NAO_SUPORTADA),
    ("futura-logo-acima", _envelope(VERSAO_VIGENTE + 1), MENSAGEM_NAO_SUPORTADA),
    ("texto", _envelope("2"), "resultado.json: versão de esquema inválida."),
    ("booleano", _envelope(True), "resultado.json: versão de esquema inválida."),
    ("nulo", _envelope(None), "resultado.json: versão de esquema inválida."),
    (
        "zero",
        _envelope(0),
        MENSAGEM_NAO_SUPORTADA,
    ),
    (
        "versao-1-em-envelope",
        _envelope(1),
        MENSAGEM_NAO_SUPORTADA,
    ),
    (
        "envelope-com-chave-extra",
        b'{"versao_esquema": 2, "dados": [], "extra": 1}',
        "resultado.json: envelope de esquema inválido.",
    ),
    (
        "dados-nao-sao-lista",
        b'{"versao_esquema": 2, "dados": {}}',
        "resultado.json: a lista de registros é inválida.",
    ),
    (
        "legado-nao-e-lista",
        b'{"a": 1}',
        "resultado.json: a lista de registros é inválida.",
    ),
    ("json-invalido", b"{ilegivel", "resultado.json: JSON inválido."),
    ("json-truncado", b"[1, 2", "resultado.json: JSON inválido."),
    ("json-vazio", b"", "resultado.json: JSON inválido."),
]


# Pelo executável real: versão futura, versão inválida e JSON inválido (L-042). Os demais
# casos rodam em processo, logo abaixo.
IMPORTAR_SUBPROCESSO = [
    c for c in IMPORTAR_RECUSADOS if c[0] in {"futura", "texto", "json-invalido"}
]


@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in IMPORTAR_SUBPROCESSO],
    ids=[c[0] for c in IMPORTAR_SUBPROCESSO],
)
def test_issue_68_db_importar_recusa_arquivo_inutilizavel_sem_traceback(
    tmp_path, conteudo, mensagem
):
    saida = _saida_com(tmp_path, conteudo)
    antes = _arvore(tmp_path)
    env = {**os.environ, "DATABASE_URL": DATABASE_URL_SINTETICA}

    proc = _executar(["-m", "raio_x", "db", "importar", str(saida)], tmp_path, env=env)

    # Com a recusa antes da conexão, o stderr tem só o motivo: nenhum erro de conexão.
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == f"Execução recusada: {mensagem}\n"
    assert "Traceback" not in proc.stderr
    assert proc.stdout == ""
    assert _arvore(tmp_path) == antes


def test_issue_68_db_importar_sem_resultado_recusa_com_motivo(tmp_path):
    saida = tmp_path / "saida"
    saida.mkdir()
    env = {**os.environ, "DATABASE_URL": DATABASE_URL_SINTETICA}

    proc = _executar(["-m", "raio_x", "db", "importar", str(saida)], tmp_path, env=env)

    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == "Execução recusada: resultado.json não encontrado.\n"
    assert "Traceback" not in proc.stderr
    assert list(saida.iterdir()) == []


# Os mesmos casos no processo do pytest: a prova por subprocesso acima exercita a CLI
# real, mas não entra na cobertura das linhas alteradas (L-032).
@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in IMPORTAR_RECUSADOS],
    ids=[c[0] for c in IMPORTAR_RECUSADOS],
)
def test_issue_68_db_importar_recusa_no_processo_sem_chegar_ao_banco(
    tmp_path, monkeypatch, capsys, conteudo, mensagem
):
    saida = _saida_com(tmp_path, conteudo)
    antes = _arvore(tmp_path)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL_SINTETICA)

    codigo = cli.main(["db", "importar", str(saida)])

    capturado = capsys.readouterr()
    assert codigo == 1
    assert capturado.err == f"Execução recusada: {mensagem}\n"
    assert capturado.out == ""
    assert _arvore(tmp_path) == antes


def test_issue_68_db_importar_sem_resultado_recusa_no_processo(
    tmp_path, monkeypatch, capsys
):
    saida = tmp_path / "saida"
    saida.mkdir()
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL_SINTETICA)

    codigo = cli.main(["db", "importar", str(saida)])

    capturado = capsys.readouterr()
    assert codigo == 1
    assert capturado.err == "Execução recusada: resultado.json não encontrado.\n"
    assert capturado.out == ""
    assert list(saida.iterdir()) == []


# Legível pelo importador: lista legada, lista vazia e envelope vigente (a versão 1 em
# envelope e o objeto legado são graváveis, mas o leitor os recusa; ver a matriz acima).
IMPORTAVEIS = {"legado-lista", "legado-vazio-valido", "versao-vigente"}


@pytest.mark.parametrize(
    "conteudo",
    [c[1] for c in GRAVAVEIS if c[0] in IMPORTAVEIS],
    ids=[c[0] for c in GRAVAVEIS if c[0] in IMPORTAVEIS],
)
def test_issue_68_db_importar_aceita_legado_e_vigente_e_segue_para_o_banco(
    tmp_path, monkeypatch, capsys, conteudo
):
    # Controle positivo: arquivo legível não é recusado pela conferência prévia.
    psycopg = pytest.importorskip("psycopg")
    saida = _saida_com(tmp_path, conteudo)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL_SINTETICA)

    class AlcancouOBanco(Exception):
        pass

    def conectar(url, **opcoes):
        raise AlcancouOBanco

    monkeypatch.setattr(psycopg, "connect", conectar)

    with pytest.raises(AlcancouOBanco):
        cli.main(["db", "importar", str(saida)])

    assert "recusada" not in capsys.readouterr().err


# --------------------------------------- 4. `sift rodar` valida config_ia.json antes
def _config_ia(saida, conteudo: bytes):
    alvo = saida / "workspace" / "config_ia.json"
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_bytes(conteudo)
    return alvo


MENSAGEM_CONFIG_CORROMPIDA = "O arquivo config_ia.json está corrompido."


MENSAGEM_CONFIG_NAO_SUPORTADA = _nao_suportada("config_ia.json", VERSAO_VIGENTE)


CONFIG_RECUSADA = [
    ("futura", _envelope(99), MENSAGEM_CONFIG_NAO_SUPORTADA),
    ("futura-logo-acima", _envelope(VERSAO_VIGENTE + 1), MENSAGEM_CONFIG_NAO_SUPORTADA),
    (
        "versao-zero",
        b'{"versao_esquema": 0, "dados": {}}',
        MENSAGEM_CONFIG_NAO_SUPORTADA,
    ),
    (
        "versao-texto",
        b'{"versao_esquema": "2", "dados": {}}',
        MENSAGEM_CONFIG_CORROMPIDA,
    ),
    (
        "versao-booleano",
        b'{"versao_esquema": true, "dados": {}}',
        MENSAGEM_CONFIG_CORROMPIDA,
    ),
    ("json-invalido", b"{ilegivel", MENSAGEM_CONFIG_CORROMPIDA),
    ("json-vazio", b"", MENSAGEM_CONFIG_CORROMPIDA),
    (
        "dados-incompletos",
        b'{"versao_esquema": 2, "dados": {"provedor_ativo": "anthropic"}}',
        MENSAGEM_CONFIG_CORROMPIDA,
    ),
    (
        "provedor-desconhecido",
        b'{"versao_esquema": 2, "dados": {"provedor_ativo": "inexistente", "modelos": {}}}',
        MENSAGEM_CONFIG_CORROMPIDA,
    ),
]


def _saida_com_config(tmp_path, conteudo: bytes):
    saida = tmp_path / "saida"
    saida.mkdir()
    _config_ia(saida, conteudo)
    return saida


@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in CONFIG_RECUSADA],
    ids=[c[0] for c in CONFIG_RECUSADA],
)
def test_issue_68_rodar_recusa_config_ia_antes_da_coleta(
    tmp_path, capsys, buscador_falso, conteudo, mensagem
):
    saida = _saida_com_config(tmp_path, conteudo)
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    assert cli.main(["rodar", str(entrada), str(saida)]) == 1

    captura = capsys.readouterr()
    assert captura.err == f"Execução recusada: {mensagem}\n"
    assert captura.out == ""
    assert "Traceback" not in captura.err
    assert buscador_falso.abertos == 0  # nenhum navegador, nenhuma coleta
    assert _arvore(tmp_path) == antes  # nem md/, nem resultado.json, nem métricas


@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(c[1], c[2]) for c in CONFIG_RECUSADA if c[0] in {"futura", "versao-booleano"}],
    ids=["futura", "versao-booleano"],
)
def test_issue_68_sift_rodar_real_recusa_config_ia_sem_traceback(
    tmp_path, conteudo, mensagem
):
    saida = _saida_com_config(tmp_path, conteudo)
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    proc = _executar(["-m", "raio_x", "rodar", str(entrada), str(saida)], tmp_path)

    # Sem `crawl4ai` instalado, iniciar a coleta falharia com outro erro.
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == f"Execução recusada: {mensagem}\n"
    assert "Traceback" not in proc.stderr
    assert proc.stdout == ""
    assert _arvore(tmp_path) == antes


def test_issue_68_rodar_com_config_ia_valida_ou_ausente_segue_para_a_coleta(
    tmp_path, monkeypatch
):
    ordem = []
    monkeypatch.setattr(cli, "_coletar", lambda e, s: ordem.append("coletar") or [])
    monkeypatch.setattr(
        cli, "verificar_pasta", lambda p: ordem.append("verificar") or []
    )
    ausente = tmp_path / "ausente"
    legado = tmp_path / "legado"
    _config_ia(
        legado,
        json.dumps(
            {
                "provedor_ativo": "anthropic",
                "modelos": ConfigIA(tmp_path / "ref").ler()["modelos"],
            }
        ).encode("utf-8"),
    )
    vigente = tmp_path / "vigente"
    ConfigIA(vigente).atualizar(provedor_ativo="anthropic")

    for saida in (ausente, legado, vigente):
        ordem.clear()
        assert cli.main(["rodar", "entrada.csv", str(saida)]) == 0
        assert ordem == ["coletar", "verificar"]


def test_issue_68_coletar_nao_exige_config_ia(tmp_path, monkeypatch):
    # `coletar` não usa IA: configuração recusada só bloqueia `rodar`.
    saida = _saida_com_config(tmp_path, _envelope(99))
    monkeypatch.setattr(cli, "_coletar", lambda e, s: [])

    assert cli.main(["coletar", "entrada.csv", str(saida)]) == 0


@pytest.mark.parametrize("comando", ["verificar", "analisar"])
@pytest.mark.parametrize(
    "conteudo",
    [b"{ilegivel", b'{"versao_esquema": "2", "dados": {}}'],
    ids=["json", "texto"],
)
def test_issue_68_config_ia_corrompida_nas_demais_etapas_recusa_sem_traceback(
    tmp_path, capsys, comando, conteudo
):
    saida = _saida_com(tmp_path, _envelope(VERSAO_VIGENTE))
    _config_ia(saida, conteudo)
    antes = _arvore(tmp_path)

    assert cli.main([comando, str(saida)]) == 1

    captura = capsys.readouterr()
    assert captura.err == f"Execução recusada: {MENSAGEM_CONFIG_CORROMPIDA}\n"
    assert "Traceback" not in captura.err
    assert _arvore(tmp_path) == antes


# ------------- 5. a versão recebida nunca aparece na saída da recusa (L-036)
# Valores-marcador distintos e improváveis: se algum aparecer no stdout ou no stderr, a
# recusa ecoou o que recebeu. Zero, 1 e 3 não servem de marcador; esses casos são
# provados pela igualdade exata da mensagem.
MARC_TEXTO = "v-marcador-xyz"
MARC_INTEIRO = 987654
MARC_DECIMAL = 7.654321
MARCADORES = (MARC_TEXTO, str(MARC_INTEIRO), str(MARC_DECIMAL))

RECEBIDOS = [
    ("texto", MARC_TEXTO),
    ("decimal", MARC_DECIMAL),
    ("booleano-true", True),
    ("booleano-false", False),
    ("nulo", None),
    ("lista", [MARC_INTEIRO]),
    ("objeto", {"marcador": MARC_INTEIRO}),
    ("zero", 0),
    ("negativo", -MARC_INTEIRO),
    ("maior-que-a-vigente", MARC_INTEIRO),
    ("logo-acima-da-vigente", VERSAO_VIGENTE + 1),
    ("menor-que-a-vigente", 1),
]
IDS_RECEBIDOS = [c[0] for c in RECEBIDOS]
# Pelos executáveis reais, um marcador textual distinto por comando; a matriz completa de
# valores roda em processo (cada subprocesso custa cerca de 2,4 s; L-042).
RECEBIDOS_SUBPROCESSO = [c for c in RECEBIDOS if c[0] == "texto"]


def _sem_marcadores(*saidas: str) -> None:
    for saida in saidas:
        for marcador in MARCADORES:
            assert marcador not in saida, f"valor recebido ecoado: {marcador!r}"


def _esperada_leitura(valor, nome: str, suportada: int) -> str:
    # Leitor de `resultado.json`: não inteiro é inválido; inteiro diferente da vigente
    # não é suportado (a versão 1 em envelope também, porque o envelope começa na 2).
    if type(valor) is not int:
        return f"{nome}: versão de esquema inválida."
    return _nao_suportada(nome, suportada)


def _envelope_com(valor, dados=None) -> bytes:
    corpo = {"versao_esquema": valor, "dados": [] if dados is None else dados}
    return json.dumps(corpo).encode("utf-8")


@pytest.mark.parametrize(("valor",), [(c[1],) for c in RECEBIDOS], ids=IDS_RECEBIDOS)
def test_issue_68_db_importar_nao_ecoa_a_versao_recebida(
    tmp_path, monkeypatch, capsys, valor
):
    saida = _saida_com(tmp_path, _envelope_com(valor))
    antes = _arvore(tmp_path)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL_SINTETICA)

    codigo = cli.main(["db", "importar", str(saida)])

    capturado = capsys.readouterr()
    assert codigo == 1
    assert capturado.err == (
        f"Execução recusada: {_esperada_leitura(valor, 'resultado.json', 2)}\n"
    )
    assert capturado.out == ""
    _sem_marcadores(capturado.out, capturado.err)
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize(
    ("valor",),
    [(c[1],) for c in RECEBIDOS_SUBPROCESSO],
    ids=[c[0] for c in RECEBIDOS_SUBPROCESSO],
)
def test_issue_68_sift_db_importar_real_nao_ecoa_a_versao_recebida(tmp_path, valor):
    saida = _saida_com(tmp_path, _envelope_com(valor))
    antes = _arvore(tmp_path)
    env = {**os.environ, "DATABASE_URL": DATABASE_URL_SINTETICA}

    proc = _executar(["-m", "raio_x", "db", "importar", str(saida)], tmp_path, env=env)

    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == (
        f"Execução recusada: {_esperada_leitura(valor, 'resultado.json', 2)}\n"
    )
    assert "Traceback" not in proc.stderr
    _sem_marcadores(proc.stdout, proc.stderr)
    assert _arvore(tmp_path) == antes


def _esperada_guarda(valor) -> str:
    # Guarda de gravação: inteiro de 1 a 2 é gravável (fora desta matriz); o que não é
    # inteiro ou é menor que 1 é inválido; o resto é maior que a vigente.
    if type(valor) is not int or valor < 1:
        return MENSAGEM_INVALIDA
    return MENSAGEM_NAO_SUPORTADA


RECEBIDOS_RECUSADOS_NA_GUARDA = [c for c in RECEBIDOS if c[0] != "menor-que-a-vigente"]


@pytest.mark.parametrize("comando", ["coletar", "rodar"])
@pytest.mark.parametrize(
    ("valor",),
    [(c[1],) for c in RECEBIDOS_RECUSADOS_NA_GUARDA],
    ids=[c[0] for c in RECEBIDOS_RECUSADOS_NA_GUARDA],
)
def test_issue_68_cli_coleta_nao_ecoa_a_versao_recebida(
    tmp_path, capsys, buscador_falso, comando, valor
):
    saida = _saida_com(tmp_path, _envelope_com(valor))
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    assert cli.main([comando, str(entrada), str(saida)]) == 1

    capturado = capsys.readouterr()
    assert capturado.err == f"Execução recusada: {_esperada_guarda(valor)}\n"
    assert capturado.out == ""
    _sem_marcadores(capturado.out, capturado.err)
    assert buscador_falso.abertos == 0
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize(
    ("valor",),
    [(c[1],) for c in RECEBIDOS_RECUSADOS_NA_GUARDA],
    ids=[c[0] for c in RECEBIDOS_RECUSADOS_NA_GUARDA],
)
def test_issue_68_guarda_e_coleta_direta_nao_ecoam_a_versao_recebida(
    tmp_path, capsys, buscador_falso, valor
):
    # `python -m raio_x.coleta` imprime a recusa da guarda por conta própria.
    saida = _saida_com(tmp_path, _envelope_com(valor))
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    with pytest.raises(arquivos.VersaoEsquemaNaoSuportada) as erro:
        arquivos.conferir_resultado_gravavel(saida / "resultado.json")
    assert str(erro.value) == _esperada_guarda(valor)
    _sem_marcadores(str(erro.value), repr(erro.value))

    assert coleta.main([str(entrada), str(saida)]) == 1

    capturado = capsys.readouterr()
    assert capturado.err == f"Execução recusada: {_esperada_guarda(valor)}\n"
    _sem_marcadores(capturado.out, capturado.err)
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize(
    ("valor",),
    [(c[1],) for c in RECEBIDOS_SUBPROCESSO],
    ids=[c[0] for c in RECEBIDOS_SUBPROCESSO],
)
@pytest.mark.parametrize("comando", ["coletar", "rodar"])
def test_issue_68_sift_coleta_real_nao_ecoa_a_versao_recebida(tmp_path, comando, valor):
    saida = _saida_com(tmp_path, _envelope_com(valor))
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    proc = _executar(["-m", "raio_x", comando, str(entrada), str(saida)], tmp_path)

    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == f"Execução recusada: {_esperada_guarda(valor)}\n"
    assert "Traceback" not in proc.stderr
    _sem_marcadores(proc.stdout, proc.stderr)
    assert _arvore(tmp_path) == antes


def _esperada_config(valor) -> str:
    # Leitor de `config_ia.json`: não inteiro vira configuração corrompida (mensagem
    # fixa); inteiro diferente da vigente, versão não suportada.
    if type(valor) is not int:
        return MENSAGEM_CONFIG_CORROMPIDA
    return MENSAGEM_CONFIG_NAO_SUPORTADA


@pytest.mark.parametrize(("valor",), [(c[1],) for c in RECEBIDOS], ids=IDS_RECEBIDOS)
def test_issue_68_rodar_nao_ecoa_a_versao_de_config_ia(
    tmp_path, capsys, buscador_falso, valor
):
    saida = _saida_com_config(tmp_path, _envelope_com(valor, dados={}))
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    assert cli.main(["rodar", str(entrada), str(saida)]) == 1

    capturado = capsys.readouterr()
    assert capturado.err == f"Execução recusada: {_esperada_config(valor)}\n"
    assert capturado.out == ""
    _sem_marcadores(capturado.out, capturado.err)
    assert buscador_falso.abertos == 0
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize(
    ("valor",),
    [(c[1],) for c in RECEBIDOS_SUBPROCESSO],
    ids=[c[0] for c in RECEBIDOS_SUBPROCESSO],
)
def test_issue_68_sift_rodar_real_nao_ecoa_a_versao_de_config_ia(tmp_path, valor):
    saida = _saida_com_config(tmp_path, _envelope_com(valor, dados={}))
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    proc = _executar(["-m", "raio_x", "rodar", str(entrada), str(saida)], tmp_path)

    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == f"Execução recusada: {_esperada_config(valor)}\n"
    assert "Traceback" not in proc.stderr
    _sem_marcadores(proc.stdout, proc.stderr)
    assert _arvore(tmp_path) == antes


# `verificar` e `analisar` repassam a recusa do leitor: o valor recebido não aparece
# nem no `resultado.json`, nem no `config_ia.json`, nem no `portfolio.json`.
@pytest.mark.parametrize("comando", ["verificar", "analisar"])
@pytest.mark.parametrize(
    ("arquivo", "nome", "suportada", "montar"),
    [
        ("resultado.json", "resultado.json", 2, lambda v: _envelope_com(v)),
        (
            "workspace/config_ia.json",
            "config_ia.json",
            2,
            lambda v: _envelope_com(v, dados={}),
        ),
        (
            "workspace/portfolio.json",
            "portfolio.json",
            1,
            lambda v: json.dumps({"versao_esquema": v, "ofertas": []}).encode(),
        ),
    ],
    ids=["resultado", "config-ia", "portfolio"],
)
@pytest.mark.parametrize(
    ("valor",),
    [(c[1],) for c in RECEBIDOS if type(c[1]) is int and c[1] not in (1,)],
    ids=[c[0] for c in RECEBIDOS if type(c[1]) is int and c[1] not in (1,)],
)
def test_issue_68_verificar_e_analisar_nao_ecoam_a_versao_recebida(
    tmp_path, capsys, comando, arquivo, nome, suportada, montar, valor
):
    saida = _saida_com(tmp_path, _envelope(VERSAO_VIGENTE))
    alvo = saida / arquivo
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_bytes(montar(valor))
    antes = _arvore(tmp_path)

    assert cli.main([comando, str(saida)]) == 1

    capturado = capsys.readouterr()
    assert capturado.err == f"Execução recusada: {_nao_suportada(nome, suportada)}\n"
    assert capturado.out == ""
    assert "Traceback" not in capturado.err
    _sem_marcadores(capturado.out, capturado.err)
    assert _arvore(tmp_path) == antes


def test_issue_68_motivo_sem_nome_do_arquivo_segue_sem_valor():
    # Exceção criada fora do helper (sem nome nem versão suportada) ainda tem motivo seguro.
    erro = arquivos.VersaoEsquemaNaoSuportada(f"usa a versão {MARC_INTEIRO}")

    motivo = arquivos.motivo_versao_recusada(erro)

    assert motivo == (
        "versão de esquema não suportada por esta versão do Sift. "
        "O arquivo não foi alterado."
    )
    _sem_marcadores(motivo)


# ------ 6. versão não inteira em `resultado.json` e `portfolio.json`: recusa, sem traceback
# O corpo do PR promete que `verificar`, `analisar` e `rodar` recusam toda versão inválida
# com o motivo fixo, sem traceback, sem o valor recebido e sem o caminho completo.
NAO_INTEIROS = [
    ("texto", MARC_TEXTO),
    ("decimal", MARC_DECIMAL),
    ("booleano-true", True),
    ("booleano-false", False),
    ("nulo", None),
    ("lista", [MARC_INTEIRO]),
    ("objeto", {"marcador": MARC_INTEIRO}),
]
IDS_NAO_INTEIROS = [c[0] for c in NAO_INTEIROS]
# Pelos executáveis reais, um valor não inteiro por comando e por arquivo (saída 1, motivo,
# sem traceback). As sete famílias rodam em processo, na matriz completa.
NAO_INTEIROS_REAIS = [c for c in NAO_INTEIROS if c[0] == "texto"]
IDS_NAO_INTEIROS_REAIS = [c[0] for c in NAO_INTEIROS_REAIS]
ARQUIVOS_DE_VERSAO = [
    ("resultado.json", "resultado.json", lambda v: _envelope_com(v)),
    (
        "workspace/portfolio.json",
        "portfolio.json",
        lambda v: json.dumps({"versao_esquema": v, "ofertas": []}).encode("utf-8"),
    ),
]
IDS_ARQUIVOS = ["resultado", "portfolio"]


def _saida_com_versao(tmp_path, arquivo: str, conteudo: bytes):
    saida = _saida_com(tmp_path, _envelope(VERSAO_VIGENTE))
    alvo = saida / arquivo
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_bytes(conteudo)
    return saida


def _sem_caminho(tmp_path, *saidas: str) -> None:
    for saida in saidas:
        assert str(tmp_path) not in saida, "caminho completo no diagnóstico"


@pytest.mark.parametrize("comando", ["verificar", "analisar"])
@pytest.mark.parametrize(
    ("arquivo", "nome", "montar"), ARQUIVOS_DE_VERSAO, ids=IDS_ARQUIVOS
)
@pytest.mark.parametrize(
    ("valor",), [(c[1],) for c in NAO_INTEIROS], ids=IDS_NAO_INTEIROS
)
def test_issue_68_verificar_e_analisar_recusam_versao_nao_inteira(
    tmp_path, capsys, comando, arquivo, nome, montar, valor
):
    saida = _saida_com_versao(tmp_path, arquivo, montar(valor))
    antes = _arvore(tmp_path)

    assert cli.main([comando, str(saida)]) == 1

    capturado = capsys.readouterr()
    assert capturado.err == f"Execução recusada: {nome}: versão de esquema inválida.\n"
    assert capturado.out == ""
    assert "Traceback" not in capturado.err
    _sem_marcadores(capturado.out, capturado.err)
    _sem_caminho(tmp_path, capturado.out, capturado.err)
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize(
    ("arquivo", "nome", "montar"), ARQUIVOS_DE_VERSAO, ids=IDS_ARQUIVOS
)
@pytest.mark.parametrize(
    ("valor",), [(c[1],) for c in NAO_INTEIROS], ids=IDS_NAO_INTEIROS
)
def test_issue_68_rodar_recusa_versao_nao_inteira_na_etapa_de_verificacao(
    tmp_path, capsys, monkeypatch, arquivo, nome, montar, valor
):
    # A coleta fica fora (sem rede): a recusa vem da verificação que `rodar` encadeia.
    monkeypatch.setattr(cli, "_coletar", lambda e, s: [])
    saida = _saida_com_versao(tmp_path, arquivo, montar(valor))
    antes = _arvore(tmp_path)

    assert cli.main(["rodar", "entrada.csv", str(saida)]) == 1

    capturado = capsys.readouterr()
    assert capturado.err == f"Execução recusada: {nome}: versão de esquema inválida.\n"
    assert "Traceback" not in capturado.err
    _sem_marcadores(capturado.out, capturado.err)
    _sem_caminho(tmp_path, capturado.out, capturado.err)
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize("comando", ["verificar", "analisar"])
@pytest.mark.parametrize(
    ("arquivo", "nome", "montar"), ARQUIVOS_DE_VERSAO, ids=IDS_ARQUIVOS
)
@pytest.mark.parametrize(
    ("valor",),
    [(c[1],) for c in NAO_INTEIROS_REAIS],
    ids=IDS_NAO_INTEIROS_REAIS,
)
def test_issue_68_sift_verificar_e_analisar_reais_recusam_versao_nao_inteira(
    tmp_path, comando, arquivo, nome, montar, valor
):
    saida = _saida_com_versao(tmp_path, arquivo, montar(valor))
    antes = _arvore(tmp_path)

    proc = _executar(["-m", "raio_x", comando, str(saida)], tmp_path)

    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == f"Execução recusada: {nome}: versão de esquema inválida.\n"
    assert proc.stdout == ""
    assert "Traceback" not in proc.stderr
    _sem_marcadores(proc.stdout, proc.stderr)
    _sem_caminho(tmp_path, proc.stdout, proc.stderr)
    assert _arvore(tmp_path) == antes


def test_issue_68_portfolio_com_nome_legado_da_versao_nao_inteira_recusa(
    tmp_path, capsys
):
    # `versao_schema` (nome legado) segue a mesma recusa, sem o valor nem o caminho.
    conteudo = json.dumps({"versao_schema": MARC_TEXTO, "ofertas": []}).encode()
    saida = _saida_com_versao(tmp_path, "workspace/portfolio.json", conteudo)
    antes = _arvore(tmp_path)

    assert cli.main(["analisar", str(saida)]) == 1

    capturado = capsys.readouterr()
    assert (
        capturado.err
        == "Execução recusada: portfolio.json: versão de esquema inválida.\n"
    )
    _sem_marcadores(capturado.out, capturado.err)
    _sem_caminho(tmp_path, capturado.out, capturado.err)
    assert _arvore(tmp_path) == antes


def test_issue_68_leitores_mantem_o_tipo_de_erro_dos_chamadores(tmp_path):
    # Quem já tratava `ValueError` e `PortfolioCorrompido` (web, db, coleta) segue igual.
    saida = _saida_com_versao(tmp_path, "resultado.json", _envelope_com(MARC_TEXTO))
    portfolio = saida / "workspace" / "portfolio.json"
    portfolio.parent.mkdir(parents=True, exist_ok=True)
    portfolio.write_bytes(json.dumps({"versao_esquema": None, "ofertas": []}).encode())

    with pytest.raises(ValueError, match="versão de esquema inválida") as lido:
        arquivos.ler_json_resultado(saida / "resultado.json")
    assert isinstance(lido.value, arquivos.VersaoEsquemaInvalida)
    assert not isinstance(lido.value, arquivos.VersaoEsquemaNaoSuportada)

    with pytest.raises(PortfolioCorrompido) as lido_portfolio:
        Portfolio(saida).listar()
    assert isinstance(lido_portfolio.value, PortfolioVersaoInvalida)
    assert str(lido_portfolio.value) == "portfolio.json: versão de esquema inválida."
