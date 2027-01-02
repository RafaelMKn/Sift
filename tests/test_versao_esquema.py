"""Envelope de versão de esquema dos JSON de `saida/` (#5).

`config_ia.json` e `resultado.json` são gravados como `{"versao_esquema": 2, "dados": ...}`.
O formato anterior, sem envelope, é a versão 1 e continua legível. Versão maior que a
suportada é recusada sem sobrescrever. `portfolio.json` passa a usar `versao_esquema`
e aceita o nome legado `versao_schema` na leitura.
"""

import json
import sys

import pytest
from test_pipeline import VerificadorFalso, coletar_um, escrever_csv

from raio_x import arquivos
from raio_x.pipeline import analisar_pasta, salvar_coleta, verificar_pasta
from raio_x.portfolio import Portfolio, PortfolioCorrompido
from raio_x.provedores_ia import (
    ConfigIA,
    ConfigIACorrompida,
    ConfigIAVersaoNaoSuportada,
)
from raio_x.web.dados import ler_resultado

VERSAO_FUTURA = 99


def _ler(caminho):
    return json.loads(caminho.read_text(encoding="utf-8"))


def _escrever(caminho, dados):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    return caminho.read_bytes()


# ------------------------------------------------------------ helper genérico
@pytest.mark.parametrize("dados", [[{"id": 1}], {"a": [1, 2]}, []])
def test_envelope_ida_e_volta(tmp_path, dados):
    alvo = tmp_path / "x.json"
    arquivos.gravar_json_versionado(alvo, dados, versao_esquema=2)

    gravado = _ler(alvo)
    assert gravado == {"versao_esquema": 2, "dados": dados}
    assert next(iter(gravado)) == "versao_esquema"
    assert arquivos.ler_json_versionado(alvo, versao_suportada=2) == dados


@pytest.mark.parametrize("legado", [[{"id": 1}], {"provedor_ativo": "openai"}])
def test_sem_envelope_e_a_versao_1_legada(tmp_path, legado):
    alvo = tmp_path / "x.json"
    _escrever(alvo, legado)
    assert arquivos.ler_json_versionado(alvo, versao_suportada=2) == legado


def test_versao_maior_que_a_suportada_e_recusada_com_mensagem_clara(tmp_path):
    alvo = tmp_path / "pasta-interna" / "resultado.json"
    _escrever(alvo, {"versao_esquema": VERSAO_FUTURA, "dados": []})

    with pytest.raises(arquivos.VersaoEsquemaNaoSuportada) as erro:
        arquivos.ler_json_versionado(alvo, versao_suportada=2)
    mensagem = str(erro.value)
    assert "resultado.json" in mensagem
    assert f"versão de esquema {VERSAO_FUTURA}" in mensagem
    assert "mais nova que a suportada (2)" in mensagem
    assert "pasta-interna" not in mensagem  # sem caminho interno
    assert isinstance(erro.value, ValueError)


@pytest.mark.parametrize(
    "conteudo",
    [
        {"versao_esquema": "2", "dados": []},
        {"versao_esquema": True, "dados": []},
        {"versao_esquema": 2.0, "dados": []},
        {"versao_esquema": 1, "dados": []},
        {"versao_esquema": 0, "dados": []},
        {"versao_esquema": 2},
        {"versao_esquema": 2, "dados": [], "extra": 1},
    ],
)
def test_envelope_invalido_e_recusado(tmp_path, conteudo):
    alvo = tmp_path / "x.json"
    _escrever(alvo, conteudo)
    with pytest.raises(ValueError, match="x.json"):
        arquivos.ler_json_versionado(alvo, versao_suportada=2)


def test_resultado_precisa_ser_lista(tmp_path):
    alvo = tmp_path / "resultado.json"
    _escrever(alvo, {"versao_esquema": 2, "dados": {"id": 1}})
    with pytest.raises(ValueError, match="resultado.json"):
        arquivos.ler_json_resultado(alvo)


# ------------------------------------------- aninhamento além do limite (#30)
def _aninhado(forma):
    """JSON sintético bem mais fundo que o limite de recursão do interpretador."""
    n = max(sys.getrecursionlimit(), 1000) * 20
    if forma == "lista":
        texto = "[" * n + "]" * n
    elif forma == "objeto":
        texto = '{"a":' * n + "1" + "}" * n
    else:  # envelope vigente com os dados fundos
        texto = '{"versao_esquema": 2, "dados": ' + "[" * n + "]" * n + "}"
    # Guarda: a fixture só vale se o próprio json estoura a recursão.
    with pytest.raises(RecursionError):
        json.loads(texto)
    return texto


FORMAS_ANINHADAS = ["lista", "objeto", "envelope"]


@pytest.mark.parametrize("forma", FORMAS_ANINHADAS)
def test_issue_30_json_aninhado_alem_do_limite_e_json_invalido(tmp_path, forma):
    alvo = tmp_path / "pasta-interna" / "resultado.json"
    alvo.parent.mkdir()
    alvo.write_text(_aninhado(forma), encoding="utf-8")
    antes = alvo.read_bytes()

    for ler in (
        lambda: arquivos.ler_json_versionado(alvo, versao_suportada=2),
        lambda: arquivos.ler_json_resultado(alvo),
    ):
        with pytest.raises(ValueError) as erro:
            ler()
        assert not isinstance(erro.value, RecursionError)
        assert not isinstance(erro.value, arquivos.VersaoEsquemaNaoSuportada)
        mensagem = str(erro.value)
        assert mensagem == "resultado.json: JSON inválido (aninhamento excessivo)."
        assert "pasta-interna" not in mensagem  # sem caminho interno
    assert alvo.read_bytes() == antes


@pytest.mark.parametrize(
    "conteudo", ["{ilegivel", "[1, 2", ""], ids=["chave", "truncado", "vazio"]
)
def test_issue_30_json_malformado_segue_levantando_value_error(tmp_path, conteudo):
    alvo = tmp_path / "resultado.json"
    alvo.write_text(conteudo, encoding="utf-8")
    with pytest.raises(ValueError):
        arquivos.ler_json_resultado(alvo)


@pytest.mark.parametrize("forma", FORMAS_ANINHADAS)
def test_issue_30_resultado_aninhado_segue_gravavel_e_intacto(tmp_path, forma):
    alvo = tmp_path / "resultado.json"
    alvo.write_text(_aninhado(forma), encoding="utf-8")
    antes = alvo.read_bytes()

    assert arquivos.conferir_resultado_gravavel(alvo) is None  # como o malformado

    assert alvo.read_bytes() == antes


@pytest.mark.parametrize("forma", FORMAS_ANINHADAS)
def test_issue_30_leitor_web_trata_aninhado_como_o_malformado(tmp_path, forma):
    (tmp_path / "resultado.json").write_text(_aninhado(forma), encoding="utf-8")
    with pytest.raises(ValueError) as fundo:
        ler_resultado(tmp_path)
    (tmp_path / "resultado.json").write_text("{ilegivel", encoding="utf-8")
    with pytest.raises(ValueError):
        ler_resultado(tmp_path)
    assert "JSON inválido" in str(fundo.value)


@pytest.mark.parametrize("forma", FORMAS_ANINHADAS)
def test_issue_30_salvar_coleta_substitui_resultado_aninhado(tmp_path, forma):
    saida = tmp_path / "saida"
    saida.mkdir()
    (saida / "resultado.json").write_text(_aninhado(forma), encoding="utf-8")
    saida = coletar_um(tmp_path, id_=7)
    registros = arquivos.ler_json_resultado(saida / "resultado.json")
    assert [r["id"] for r in registros] == ["7"]
    assert _ler(saida / "resultado.json")["versao_esquema"] == 2


# ------------------------------------------------------------ config_ia.json
def _config(tmp_path):
    return tmp_path / "workspace" / "config_ia.json"


def test_config_ia_ida_e_volta_grava_envelope(tmp_path):
    config = ConfigIA(tmp_path)
    gravado = config.atualizar(provedor_ativo="openai", modelo="modelo-x")

    bruto = _ler(_config(tmp_path))
    assert bruto["versao_esquema"] == 2
    assert bruto["dados"] == gravado
    assert ConfigIA(tmp_path).ler() == gravado


def test_config_ia_legada_sem_versao_e_lida_e_regravada_com_envelope(tmp_path):
    config = ConfigIA(tmp_path)
    legado = config.atualizar(provedor_ativo="openai")
    _escrever(_config(tmp_path), legado)  # formato sem envelope (versão 1)

    assert ConfigIA(tmp_path).ler() == legado
    ConfigIA(tmp_path).atualizar(modelo="modelo-novo")
    bruto = _ler(_config(tmp_path))
    assert bruto["versao_esquema"] == 2
    assert bruto["dados"]["provedor_ativo"] == "openai"
    assert bruto["dados"]["modelos"]["openai"]["analise"] == "modelo-novo"


def test_config_ia_de_versao_futura_nao_e_lida_nem_sobrescrita(tmp_path):
    dados = ConfigIA(tmp_path).ler()
    original = _escrever(
        _config(tmp_path), {"versao_esquema": VERSAO_FUTURA, "dados": dados}
    )
    config = ConfigIA(tmp_path)

    with pytest.raises(ConfigIAVersaoNaoSuportada, match="mais nova que a suportada"):
        config.ler()
    with pytest.raises(
        ConfigIACorrompida
    ):  # subclasse: chamadores atuais seguem valendo
        config.atualizar(provedor_ativo="openai")
    assert _config(tmp_path).read_bytes() == original


def test_config_ia_envelope_com_dados_invalidos_e_corrompida(tmp_path):
    original = _escrever(
        _config(tmp_path), {"versao_esquema": 2, "dados": {"provedor_ativo": "x"}}
    )
    with pytest.raises(ConfigIACorrompida):
        ConfigIA(tmp_path).atualizar(provedor_ativo="openai")
    assert _config(tmp_path).read_bytes() == original


# ------------------------------------------------------------ resultado.json
def test_resultado_ida_e_volta_no_pipeline_e_na_web(tmp_path):
    saida = coletar_um(tmp_path, id_=7)
    coletado = _ler(saida / "resultado.json")
    assert coletado["versao_esquema"] == 2
    assert [r["id"] for r in coletado["dados"]] == ["7"]

    resultados = verificar_pasta(saida, VerificadorFalso())
    assert _ler(saida / "resultado.json") == {"versao_esquema": 2, "dados": resultados}
    assert ler_resultado(saida) == resultados


def test_resultado_legado_sem_versao_e_lido_pelo_pipeline_e_pela_web(tmp_path):
    saida = coletar_um(tmp_path, id_=7)
    registros = arquivos.ler_json_resultado(saida / "resultado.json")
    _escrever(saida / "resultado.json", registros)  # lista na raiz (versão 1)

    assert ler_resultado(saida) == registros
    resultados = verificar_pasta(saida, VerificadorFalso())
    assert [r["id"] for r in resultados] == ["7"]
    assert _ler(saida / "resultado.json")["versao_esquema"] == 2


@pytest.mark.parametrize(
    "ler",
    [
        lambda saida: verificar_pasta(saida, VerificadorFalso()),
        lambda saida: analisar_pasta(saida, lambda _e: {"analise": None, "fit": None}),
        ler_resultado,
    ],
    ids=["verificar", "analisar", "web"],
)
def test_resultado_de_versao_futura_e_recusado_sem_sobrescrever(tmp_path, ler):
    saida = coletar_um(tmp_path, id_=7)
    registros = arquivos.ler_json_resultado(saida / "resultado.json")
    original = _escrever(
        saida / "resultado.json", {"versao_esquema": VERSAO_FUTURA, "dados": registros}
    )

    with pytest.raises(arquivos.VersaoEsquemaNaoSuportada, match="resultado.json"):
        ler(saida)
    assert (saida / "resultado.json").read_bytes() == original


def _mensagem_versao_futura(nome, suportada):
    return (
        f"{nome} usa a versão de esquema {VERSAO_FUTURA}, mais nova que a suportada "
        f"({suportada}). Atualize o Sift; o arquivo não foi alterado."
    )


def _mensagem_recusa(nome, suportada):
    # Recusa mostrada pela CLI e pela guarda de gravação: sem a versão recebida (#68).
    return (
        f"{nome}: versão de esquema não suportada por esta versão do Sift "
        f"(suportada: {suportada}). O arquivo não foi alterado."
    )


def _arvore(pasta):
    return {
        str(p.relative_to(pasta)): p.read_bytes()
        for p in pasta.rglob("*")
        if p.is_file()
    }


def _saida_com_resultado_futuro(tmp_path):
    saida = tmp_path / "saida"
    _escrever(
        saida / "resultado.json",
        {"versao_esquema": VERSAO_FUTURA, "dados": [{"id": "fixture-a-preservar"}]},
    )
    (saida / "md").mkdir()
    (saida / "md" / "007.md").write_text("evidência da versão futura", encoding="utf-8")
    return saida


@pytest.mark.parametrize("comando", ["coletar", "rodar"])
def test_cli_coleta_recusa_versao_futura_antes_de_iniciar_o_buscador(
    tmp_path, monkeypatch, capsys, comando
):
    from raio_x import cli

    buscadores = []

    class BuscadorQueFalha:
        def __init__(self, *args, **kwargs):
            buscadores.append(self)
            raise RuntimeError("buscador não inicializou")

    monkeypatch.setattr("raio_x.site.conector.BuscadorSite", BuscadorQueFalha)
    csv = escrever_csv(tmp_path, [(7, "https://example.com.br/")])
    saida = _saida_com_resultado_futuro(tmp_path)
    antes = _arvore(tmp_path)

    assert cli.main([comando, str(csv), str(saida)]) == 1

    err = capsys.readouterr().err
    assert f"Execução recusada: {_mensagem_recusa('resultado.json', 2)}\n" in err
    assert "Traceback" not in err
    assert buscadores == []  # a falha do buscador não esconde o erro de versão
    assert _arvore(tmp_path) == antes  # nenhum arquivo criado ou alterado


@pytest.mark.parametrize(
    ("comando", "arquivo", "nome", "suportada"),
    [
        ("verificar", "resultado.json", "resultado.json", 2),
        ("analisar", "resultado.json", "resultado.json", 2),
        ("verificar", "workspace/config_ia.json", "config_ia.json", 2),
        ("analisar", "workspace/portfolio.json", "portfolio.json", 2),
    ],
)
def test_cli_verificar_e_analisar_recusam_versao_futura_com_exit_1(
    tmp_path, capsys, comando, arquivo, nome, suportada
):
    from raio_x import cli

    saida = coletar_um(tmp_path, id_=7)
    alvo = saida / arquivo
    dados = arquivos.ler_json_resultado(alvo) if alvo.exists() else {}
    _escrever(alvo, {"versao_esquema": VERSAO_FUTURA, "dados": dados})
    antes = _arvore(tmp_path)

    assert cli.main([comando, str(saida)]) == 1

    err = capsys.readouterr().err
    assert f"Execução recusada: {_mensagem_recusa(nome, suportada)}\n" in err
    assert "Traceback" not in err
    assert _arvore(tmp_path) == antes


def test_python_m_raio_x_recusa_versao_futura_sem_traceback(tmp_path):
    import subprocess
    import sys

    saida = _saida_com_resultado_futuro(tmp_path)
    antes = _arvore(tmp_path)

    proc = subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, "-m", "raio_x", "verificar", str(saida)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert proc.returncode == 1
    assert (
        f"Execução recusada: {_mensagem_recusa('resultado.json', 2)}\n" in proc.stderr
    )
    assert "Traceback" not in proc.stderr
    assert _arvore(tmp_path) == antes


def test_lote_web_recusa_versao_futura_antes_de_qualquer_escrita(tmp_path):
    from raio_x.web.tarefas import Tarefas

    fabricas = []

    def fabrica_buscador():
        fabricas.append(True)
        raise AssertionError("o lote não deveria abrir o navegador")

    saida = tmp_path / "saida"
    pasta = saida / "lotes" / "L1"
    _escrever(
        pasta / "resultado.json",
        {"versao_esquema": VERSAO_FUTURA, "dados": [{"id": "fixture-a-preservar"}]},
    )
    (pasta / "md").mkdir()
    (pasta / "md" / "007.md").write_text("evidência da versão futura", encoding="utf-8")
    (pasta / "entrada.csv").write_text(
        "id,url_bruta\n7,https://example.com.br/\n", encoding="utf-8"
    )
    antes = _arvore(tmp_path)  # saída inteira: lote, workspace e métricas
    tarefas = Tarefas(
        saida, fabrica_buscador=fabrica_buscador, verificar_fn=VerificadorFalso()
    )
    t = tarefas._nova("lote")

    tarefas._rodar(
        t["id"],
        tarefas._processar,
        [{"id": "7", "url_bruta": "https://example.com.br/"}],
        pasta,
    )

    tarefa = tarefas.obter(t["id"])
    assert tarefa["estado"] == "falhou"
    assert tarefa["erro"] == (
        "VersaoEsquemaNaoSuportada: " + _mensagem_recusa("resultado.json", 2)
    )
    assert fabricas == []
    assert _arvore(tmp_path) == antes  # nem metricas_rodada.json nem portfolio.json


def test_salvar_coleta_recusa_resultado_de_versao_futura_antes_de_gravar_md(tmp_path):
    # Caminho do lote pela web (`tarefas._processar` chama `salvar_coleta`).
    saida = tmp_path / "saida"
    _escrever(saida / "resultado.json", {"versao_esquema": VERSAO_FUTURA, "dados": []})
    antes = _arvore(saida)
    registros = [{"id": "7", "evidencia": {"markdown": "novo"}}]

    with pytest.raises(arquivos.VersaoEsquemaNaoSuportada) as erro:
        salvar_coleta(registros, saida)

    assert str(erro.value) == _mensagem_recusa("resultado.json", 2)
    assert _arvore(saida) == antes


@pytest.mark.parametrize(
    "existente",
    [
        b'[{"id": "antigo"}]',
        b'{"versao_esquema": 2, "dados": [{"id": "antigo"}]}',
        b"{ilegivel",
    ],
    ids=["legado", "vigente", "ilegivel"],
)
def test_coleta_substitui_resultado_legado_vigente_ou_ilegivel(tmp_path, existente):
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida" / "resultado.json").write_bytes(existente)
    saida = coletar_um(tmp_path, id_=7)
    registros = arquivos.ler_json_resultado(saida / "resultado.json")
    assert [r["id"] for r in registros] == ["7"]


# ------------------------------------------------------------ portfolio.json
def _portfolio(tmp_path):
    return tmp_path / "workspace" / "portfolio.json"


def test_portfolio_grava_versao_esquema_e_le_de_volta(tmp_path):
    criada = Portfolio(tmp_path).criar("Oferta X", "Descrição", "c3", "c7")

    bruto = _ler(_portfolio(tmp_path))
    assert next(iter(bruto)) == "versao_esquema"
    assert bruto["versao_esquema"] == 2
    assert "versao_schema" not in bruto
    assert criada in Portfolio(tmp_path).listar()


def test_portfolio_legado_com_versao_schema_e_lido_e_regravado(tmp_path):
    atuais = Portfolio(tmp_path).listar()
    legado = {
        "versao_schema": 1,
        "ofertas": [
            {
                **{campo: v for campo, v in o.items() if campo != "criterios"},
                "criterio_3": o["criterios"][0],
                "criterio_7": o["criterios"][1],
            }
            for o in atuais
        ],
    }
    _escrever(_portfolio(tmp_path), legado)

    assert Portfolio(tmp_path).listar() == atuais
    Portfolio(tmp_path).criar("Oferta Y", "Descrição", "c3", "c7")
    regravado = _ler(_portfolio(tmp_path))
    assert regravado["versao_esquema"] == 2
    assert "versao_schema" not in regravado
    assert regravado["ofertas"][:-1] == atuais


@pytest.mark.parametrize(
    "versoes",
    [
        {"versao_esquema": 3},
        {"versao_schema": 3},
        {"versao_esquema": 1, "versao_schema": 2},
        {},
    ],
)
def test_portfolio_com_versao_nao_suportada_nao_e_lido_nem_sobrescrito(
    tmp_path, versoes
):
    original = _escrever(_portfolio(tmp_path), {**versoes, "ofertas": []})
    with pytest.raises(PortfolioCorrompido):
        Portfolio(tmp_path).criar("Oferta Z", "Descrição", "c3", "c7")
    assert _portfolio(tmp_path).read_bytes() == original


# ------------------------------------------------------------ HTTP
@pytest.fixture
def cliente(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from raio_x import provedores_ia
    from raio_x.web.app import criar_app

    monkeypatch.setattr(provedores_ia, "load_dotenv", lambda: None)
    monkeypatch.setattr("raio_x.web.app.load_dotenv", lambda: None)
    return TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist"))


@pytest.mark.parametrize(
    ("metodo", "rota", "kwargs"),
    [
        ("GET", "/api/config/ia", {}),
        ("PUT", "/api/config/ia", {"json": {"provedor_ativo": "openai"}}),
    ],
)
def test_http_config_ia_de_versao_futura_explica_sem_sobrescrever(
    cliente, tmp_path, metodo, rota, kwargs
):
    dados = ConfigIA(tmp_path).ler()
    original = _escrever(
        _config(tmp_path), {"versao_esquema": VERSAO_FUTURA, "dados": dados}
    )
    resposta = cliente.request(metodo, rota, **kwargs)
    assert resposta.status_code == 500
    assert resposta.json() == {
        "detail": (
            f"config_ia.json usa a versão de esquema {VERSAO_FUTURA}, mais nova que "
            "a suportada (2). Atualize o Sift; o arquivo não foi alterado."
        )
    }
    assert _config(tmp_path).read_bytes() == original


def test_http_fila_com_resultado_de_versao_futura_explica(cliente, tmp_path):
    original = _escrever(
        tmp_path / "resultado.json", {"versao_esquema": VERSAO_FUTURA, "dados": []}
    )
    resposta = cliente.get("/api/fila")
    assert resposta.status_code == 500
    assert resposta.json() == {
        "detail": (
            f"resultado.json usa a versão de esquema {VERSAO_FUTURA}, mais nova que "
            "a suportada (2). Atualize o Sift; o arquivo não foi alterado."
        )
    }
    assert (tmp_path / "resultado.json").read_bytes() == original


def test_http_fila_le_resultado_legado_e_envelopado(cliente, tmp_path):
    registro = {"id": "lead-1", "url_bruta": "https://loja.example.test/"}
    _escrever(tmp_path / "resultado.json", [registro])
    legado = cliente.get("/api/fila")
    _escrever(tmp_path / "resultado.json", {"versao_esquema": 2, "dados": [registro]})
    envelopado = cliente.get("/api/fila")
    assert legado.status_code == envelopado.status_code == 200
    assert legado.json() == envelopado.json()
    assert [loja["id"] for loja in legado.json()["lojas"]] == ["lead-1"]


@pytest.mark.parametrize(
    ("metodo", "rota", "kwargs"),
    [
        ("GET", "/api/portfolio", {}),
        (
            "POST",
            "/api/portfolio",
            {
                "json": {
                    "nome": "Z",
                    "descricao": "D",
                    "criterio_3": "c3",
                    "criterio_7": "c7",
                }
            },
        ),
    ],
)
def test_http_portfolio_de_versao_futura_explica_sem_sobrescrever(
    cliente, tmp_path, metodo, rota, kwargs
):
    original = _escrever(
        _portfolio(tmp_path), {"versao_esquema": VERSAO_FUTURA, "ofertas": []}
    )
    resposta = cliente.request(metodo, rota, **kwargs)
    assert resposta.status_code == 500
    assert resposta.json() == {"detail": _mensagem_versao_futura("portfolio.json", 2)}
    assert _portfolio(tmp_path).read_bytes() == original
