"""API do front (raio_x.web): fila, loja, fit e tarefas em segundo plano.

O buscador e o LLM são falsos; os testes cobrem a leitura do resultado.json e a orquestração.
"""

import json
import time
from contextlib import contextmanager

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.arquivos import ler_json_resultado
from raio_x.pipeline import coletar_csv, verificar_pasta  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso, buscador, escrever_csv, ok, veredito  # noqa: E402


def preparar_saida(tmp_path):
    csv = escrever_csv(
        tmp_path,
        [
            (1, "https://example-a.com.br/"),
            (2, "https://example-b.com.br/"),
            (3, "https://example-a.com.br/"),
        ],
    )
    saida = tmp_path / "saida"
    coletar_csv(
        csv,
        saida,
        buscador(
            {
                "https://example-a.com.br/": ok("https://example-a.com.br/"),
                "https://example-b.com.br/": ok("https://example-b.com.br/"),
            }
        ),
    )
    verificar_pasta(saida, VerificadorFalso(veredito(aprovadas=("comercial", "cs"))))
    return saida


def test_fila_ordena_liberadas_e_marca_duplicata(tmp_path):
    c = TestClient(criar_app(preparar_saida(tmp_path), dist=tmp_path / "sem-dist"))
    corpo = c.get("/api/fila").json()
    status = {loja["id"]: loja["status"] for loja in corpo["lojas"]}
    assert status == {"1": "parcial", "2": "parcial", "3": "duplicada"}
    assert [loja["posicao"] for loja in corpo["lojas"]] == [1, 2, None]
    assert corpo["resumo"]["total"] == 3
    loja = c.get("/api/lojas/1").json()
    assert loja["dimensoes"]["comercial"]["estado"] == "liberada"
    assert loja["dimensoes"]["comercial"]["evidencias"][0]["trecho"] == "R$ 59,90"
    assert loja["dimensoes"]["risco"]["estado"] == "pendente"
    assert loja["potencial"] is None
    assert loja["tipo_negocio"] == "ecommerce"
    assert loja["segmento"] is None and loja["porte"] is None
    assert (
        loja["segmento_porte_justificativa"] is None
        and loja["segmento_porte_trecho"] is None
    )
    assert "squad" not in loja and "squad_justificativa" not in loja
    assert "Camiseta" in c.get("/api/lojas/1/markdown").text


def test_portfolio_lista_ofertas_completas_do_seed(tmp_path):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    r = c.get("/api/portfolio")
    assert r.status_code == 200
    ofertas = r.json()
    assert [(o["id"], o["ordem"]) for o in ofertas] == [
        ("automacao-de-processos-n8n", 1),
        ("agentes-de-ia-sob-medida", 2),
        ("integracoes-crm-erp", 3),
        ("producao-de-video-em-motion", 4),
    ]
    assert all(
        set(o)
        == {
            "id",
            "nome",
            "categoria",
            "descricao",
            "criterios",
            "criterio_3",
            "criterio_7",
            "ativo",
            "versao_matriz",
            "ordem",
        }
        for o in ofertas
    )
    assert all(o["ativo"] is True and o["versao_matriz"] == "v1" for o in ofertas)


@pytest.fixture
def oferta_nova():
    return {
        "nome": "Revisão de contratos",
        "descricao": "Revisa contratos comerciais",
        "criterio_3": "Há contratos",
        "criterio_7": "Há revisão manual",
        "categoria": "Jurídico",
    }


def test_portfolio_cria_oferta_e_persiste_entre_apps(tmp_path, oferta_nova):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    r = c.post("/api/portfolio", json={**oferta_nova, "ordem": 0})
    assert r.status_code == 201
    oferta = {
        **oferta_nova,
        "id": "revisao-de-contratos",
        "criterios": ["Há contratos", "Há revisão manual"],
        "ativo": True,
        "versao_matriz": "v1",
        "ordem": 0,
    }
    assert r.json() == oferta
    outro = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    assert outro.get("/api/portfolio").json()[0] == oferta


@pytest.mark.parametrize(
    ("mudanca", "status", "mensagem"),
    [
        ({"nome": "  AUTOMAÇÃO de processos N8N "}, 409, "Já existe"),
        ({"descricao": " "}, 422, "descricao"),
        ({"criterio_7": None}, 422, "criterio_7"),
        ({"ordem": True}, 422, "ordem"),
    ],
)
def test_portfolio_rejeita_criacao_invalida(
    tmp_path, oferta_nova, mudanca, status, mensagem
):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    antes = c.get("/api/portfolio").json()
    r = c.post("/api/portfolio", json={**oferta_nova, **mudanca})
    assert r.status_code == status
    assert mensagem in str(r.json()["detail"])
    assert c.get("/api/portfolio").json() == antes


def test_portfolio_atualiza_parcialmente_e_preserva_id(tmp_path):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    original = c.get("/api/portfolio").json()[0]
    rota = f"/api/portfolio/{original['id']}"
    mudanca = {"nome": "Automação de operações", "criterio_7": "Há tarefas repetitivas"}
    r = c.put(rota, json=mudanca)
    assert r.status_code == 200
    editada = {
        **original,
        **mudanca,
        "criterios": [original["criterios"][0], mudanca["criterio_7"]],
        "versao_matriz": "v2",
    }
    assert r.json() == editada
    r = c.put(rota, json={"descricao": "Descrição atualizada"})
    assert r.status_code == 200
    assert r.json() == {
        **editada,
        "descricao": "Descrição atualizada",
    }


@pytest.mark.parametrize(
    ("id_", "mudanca", "status", "mensagem"),
    [
        ("inexistente", {"ativo": False}, 404, "não encontrada"),
        ("integracoes-crm-erp", {"nome": "Agentes de IA sob medida"}, 409, "Já existe"),
        ("integracoes-crm-erp", {"criterio_3": " "}, 422, "criterio_3"),
        ("integracoes-crm-erp", {"ativo": "false"}, 422, "ativo"),
        ("integracoes-crm-erp", {"id": "novo-id"}, 422, "id"),
    ],
)
def test_portfolio_rejeita_edicao_invalida(tmp_path, id_, mudanca, status, mensagem):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    antes = c.get("/api/portfolio").json()
    r = c.put(f"/api/portfolio/{id_}", json=mudanca)
    assert r.status_code == status
    assert mensagem in str(r.json()["detail"])
    assert c.get("/api/portfolio").json() == antes


def test_portfolio_arquiva_sem_excluir_e_permite_reativar(tmp_path):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    ofertas = c.get("/api/portfolio").json()
    oferta = ofertas[0]
    rota = f"/api/portfolio/{oferta['id']}"
    r = c.delete(rota)
    assert r.status_code == 200
    arquivada = {**oferta, "ativo": False}
    assert r.json() == arquivada
    assert c.get("/api/portfolio").json() == ofertas[1:]
    assert c.get("/api/portfolio?incluir_arquivadas=true").json() == [
        arquivada,
        *ofertas[1:],
    ]
    r = c.put(rota, json={"ativo": True})
    assert r.status_code == 200
    assert r.json() == oferta
    assert c.get("/api/portfolio").json() == ofertas


def test_portfolio_nao_arquiva_id_desconhecido(tmp_path):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    r = c.delete("/api/portfolio/inexistente")
    assert r.status_code == 404
    assert "não encontrada" in r.json()["detail"]


def test_portfolio_importa_csv_cru_reconciliando_ofertas(tmp_path, oferta_nova):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    c.post("/api/portfolio", json=oferta_nova)
    arquivada = c.delete("/api/portfolio/revisao-de-contratos").json()
    csv = (
        "\ufeffproduto;descricao;criterio_3;criterio_7\n"
        "Revisão de contratos;Revisa contratos comerciais;Há contratos;Há análise manual\n"
        "Gestão de prazos;Controla prazos;Há prazos;Há atrasos\n"
    )
    r = c.post(
        "/api/portfolio/importar-csv",
        content=csv.encode("utf-8"),
        headers={"Content-Type": "text/csv; charset=utf-8"},
    )
    assert r.status_code == 200
    assert r.json() == {"criadas": 1, "atualizadas": 1, "inalteradas": 0}
    ativas = {o["id"]: o for o in c.get("/api/portfolio").json()}
    assert len(ativas) == 6
    assert ativas["revisao-de-contratos"] == {
        **arquivada,
        "ativo": True,
        "criterios": ["Há contratos", "Há análise manual"],
        "criterio_7": "Há análise manual",
        "versao_matriz": "v2",
    }
    assert ativas["gestao-de-prazos"]["nome"] == "Gestão de prazos"
    r = c.post(
        "/api/portfolio/importar-csv",
        content=csv.encode("utf-8"),
        headers={"Content-Type": "text/csv"},
    )
    assert r.status_code == 200
    assert r.json() == {"criadas": 0, "atualizadas": 0, "inalteradas": 2}


@pytest.mark.parametrize(
    ("csv", "linha", "mensagem"),
    [
        (
            b"nome,descricao,criterio_3,criterio_7\nValida,Descricao,Tres,Sete\nInvalida,,Tres,Sete\n",
            3,
            "descricao",
        ),
        (b"\xff", 1, "UTF-8"),
        (b"x" * 1_000_001, 1, "1 MB"),
    ],
)
def test_portfolio_importacao_invalida_nao_altera_arquivo(
    tmp_path, csv, linha, mensagem
):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    assert c.get("/api/portfolio").status_code == 200
    arq = tmp_path / "workspace" / "portfolio.json"
    antes = arq.read_bytes()
    r = c.post(
        "/api/portfolio/importar-csv", content=csv, headers={"Content-Type": "text/csv"}
    )
    assert r.status_code == 422
    [erro] = r.json()["detail"]["erros"]
    assert set(erro) == {"linha", "erro"}
    assert erro["linha"] == linha
    assert mensagem in erro["erro"]
    assert arq.read_bytes() == antes


@pytest.mark.parametrize(
    ("metodo", "rota", "kwargs"),
    [
        ("GET", "/api/portfolio", {}),
        (
            "POST",
            "/api/portfolio",
            {
                "json": {
                    "nome": "Nova",
                    "descricao": "Descrição",
                    "criterio_3": "Três",
                    "criterio_7": "Sete",
                }
            },
        ),
        ("PUT", "/api/portfolio/existente", {"json": {"ativo": True}}),
        ("DELETE", "/api/portfolio/existente", {}),
        (
            "POST",
            "/api/portfolio/importar-csv",
            {
                "content": "nome,descricao,criterio_3,criterio_7\nNova,Descrição,Três,Sete\n",
                "headers": {"Content-Type": "text/csv"},
            },
        ),
        ("GET", "/api/produtos", {}),
        ("GET", "/api/fit", {}),
    ],
)
def test_portfolio_corrompido_retorna_erro_e_mantem_arquivo(
    tmp_path, metodo, rota, kwargs
):
    arq = tmp_path / "workspace" / "portfolio.json"
    arq.parent.mkdir()
    arq.write_bytes(b'{"versao_schema": 1, "ofertas": [')
    antes = arq.read_bytes()
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    r = c.request(metodo, rota, **kwargs)
    assert r.status_code == 500
    assert "Portfólio corrompido" in r.json()["detail"]
    assert arq.read_bytes() == antes


def test_fit_e_api_produtos_expoem_portfolio_padrao_com_categoria(tmp_path):
    c = TestClient(criar_app(preparar_saida(tmp_path), dist=tmp_path / "sem-dist"))
    resposta = c.get("/api/produtos")
    assert resposta.status_code == 200
    produtos = resposta.json()
    assert [(p["nome"], p["categoria"]) for p in produtos] == [
        ("Automação de processos (n8n)", "Automação"),
        ("Agentes de IA sob medida", "Inteligência Artificial"),
        ("Integrações CRM/ERP", "Integrações"),
        ("Produção de vídeo em motion", "Conteúdo & Motion"),
    ]
    assert all(
        set(p)
        == {
            "nome",
            "categoria",
            "descricao",
            "criterios",
            "criterio_3",
            "criterio_7",
            "versao_matriz",
        }
        for p in produtos
    )
    assert produtos[0]["descricao"] == (
        "Orquestra fluxos operacionais, atendimento e rotinas repetitivas em n8n sem trabalho manual"
    )
    assert produtos[0]["versao_matriz"] == "v1"

    fit = c.get("/api/fit").json()
    assert fit["disponivel"] is False and fit["produtos"] == produtos
    assert {ln["id"] for ln in fit["linhas"]} == {"1", "2"}
    assert all(
        set(ln["celulas"])
        == {
            "Automação de processos (n8n)",
            "Agentes de IA sob medida",
            "Integrações CRM/ERP",
            "Produção de vídeo em motion",
        }
        for ln in fit["linhas"]
    )


def test_produtos_e_fit_refletem_portfolio_ativo_salvo(tmp_path, oferta_nova):
    c = TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))
    original, arquivada, *_ = c.get("/api/portfolio").json()
    fit_salvo = [
        {"produto": nome, "estado": "pontuado", "nota": 7}
        for nome in (original["nome"], arquivada["nome"], oferta_nova["nome"])
    ]
    (tmp_path / "resultado.json").write_text(
        json.dumps(
            [
                {
                    "id": 1,
                    "url_bruta": "https://example.com/",
                    "status_coleta": "ok",
                    "fit": fit_salvo,
                },
            ]
        ),
        encoding="utf-8",
    )
    assert c.post("/api/portfolio", json={**oferta_nova, "ordem": 0}).status_code == 201
    assert (
        c.put(
            f"/api/portfolio/{original['id']}",
            json={
                "nome": "Automação atualizada",
                "criterio_3": "Há rotinas manuais",
            },
        ).status_code
        == 200
    )
    assert c.delete(f"/api/portfolio/{arquivada['id']}").status_code == 200

    produtos = c.get("/api/produtos").json()
    assert produtos[0] == {
        **oferta_nova,
        "criterios": ["Há contratos", "Há revisão manual"],
        "versao_matriz": "v1",
    }
    assert produtos[1]["criterio_3"] == "Há rotinas manuais"
    assert produtos[1]["versao_matriz"] == "v2"
    assert [p["nome"] for p in produtos] == [
        oferta_nova["nome"],
        "Automação atualizada",
        "Integrações CRM/ERP",
        "Produção de vídeo em motion",
    ]
    fit = c.get("/api/fit").json()
    assert fit["produtos"] == produtos
    [linha] = fit["linhas"]
    assert linha["celulas"] == {
        p["nome"]: fit_salvo[2] if p["nome"] == oferta_nova["nome"] else None
        for p in produtos
    }
    assert fit["produtos_desconhecidos"] == [arquivada["nome"], original["nome"]]


def test_fila_vazia_sem_resultado(tmp_path):
    c = TestClient(criar_app(tmp_path / "nada", dist=tmp_path / "sem-dist"))
    assert c.get("/api/fila").json()["lojas"] == []
    assert c.get("/api/status").json()["tem_dados"] is False
    assert c.get("/api/lojas/9").status_code == 404


@contextmanager
def _buscador_falso():
    yield lambda url: ok(url)


def _esperar(c, id_):
    for _ in range(200):
        t = c.get(f"/api/tarefas/{id_}").json()
        if t["estado"] in ("concluida", "falhou"):
            return t
        time.sleep(0.02)
    raise AssertionError("tarefa não terminou")


def test_consulta_ao_vivo_grava_em_consultas_sem_tocar_a_fila(tmp_path):
    saida = tmp_path / "saida"
    tarefas = Tarefas(
        saida, fabrica_buscador=_buscador_falso, verificar_fn=VerificadorFalso()
    )
    c = TestClient(criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas))
    t = _esperar(
        c,
        c.post(
            "/api/tarefas/consulta", json={"url": "https://example-lojanova.com.br/"}
        ).json()["id"],
    )
    assert t["estado"] == "concluida", t
    loja = c.get(f"/api/lojas/{t['resultado_id']}").json()
    assert (
        loja["status"] == "liberada"
        and loja["url_bruta"] == "https://example-lojanova.com.br/"
    )
    assert c.get("/api/fila").json()["lojas"] == []


def test_consulta_com_config_ia_corrompida_falha_sem_instanciar_buscador(tmp_path):
    arquivo = tmp_path / "workspace" / "config_ia.json"
    arquivo.parent.mkdir()
    arquivo.write_bytes(b'{"provedor_ativo":')
    chamadas = []

    def fabrica_buscador():
        chamadas.append("buscador")
        return _buscador_falso()

    tarefas = Tarefas(tmp_path, fabrica_buscador=fabrica_buscador, verificar_fn=None)
    c = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist", tarefas=tarefas))
    resposta = c.post(
        "/api/tarefas/consulta", json={"url": "https://example-lojanova.com.br/"}
    )
    assert resposta.status_code == 202
    t = _esperar(c, resposta.json()["id"])

    assert t["estado"] == "falhou", t
    assert t["erro"].startswith("ConfigIACorrompida:")
    assert chamadas == []


@pytest.fixture
def llm_proibida(monkeypatch):
    def chamar(*args, **kwargs):
        pytest.fail("Tarefa em modo degradado não deve chamar a IA")

    monkeypatch.setattr("raio_x.provedores_ia.load_dotenv", lambda: None)
    monkeypatch.setattr("raio_x.verificacao_evidencia.executar_estruturado", chamar)
    monkeypatch.setattr("raio_x.analise.executar_estruturado", chamar)


def test_lote_sem_provedor_ativo_pronto_fica_aguardando_verificacao(
    tmp_path, monkeypatch, llm_proibida
):
    from raio_x.provedores_ia import ConfigIA

    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    saida = tmp_path / "saida"
    ConfigIA(saida).atualizar(provedor_ativo="openrouter")
    c = TestClient(
        criar_app(
            saida,
            dist=tmp_path / "sem-dist",
            tarefas=Tarefas(saida, fabrica_buscador=_buscador_falso),
        )
    )
    resposta = c.post("/api/tarefas/lote", json={})
    assert resposta.status_code == 202
    t = _esperar(c, resposta.json()["id"])
    assert t["estado"] == "concluida", t
    lojas = c.get("/api/fila").json()["lojas"]
    assert len(lojas) == 10
    pendentes = [loja for loja in lojas if loja["status"] == "aguardando_verificacao"]
    assert pendentes
    assert all(
        loja["motivo_status"]
        == "Provedor openrouter indisponível: Configure OPENROUTER_API_KEY no ambiente ou no .env."
        for loja in pendentes
    )


def test_consulta_em_bind_externo_nao_usa_claude_cli_salvo(
    tmp_path, monkeypatch, llm_proibida
):
    from raio_x.provedores_ia import ConfigIA

    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    monkeypatch.setattr("raio_x.provedores_ia.cli_local_binario", lambda: "/bin/claude")
    monkeypatch.setattr("raio_x.site.conector.BuscadorSite", _buscador_falso)
    ConfigIA(tmp_path).atualizar(provedor_ativo="claude_cli")
    c = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist", host="0.0.0.0"))  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
    status_ia = c.get("/api/status").json()["ia"]
    assert status_ia["configurado"] is False
    resposta = c.post(
        "/api/tarefas/consulta", json={"url": "https://example-lojanova.com.br/"}
    )
    assert resposta.status_code == 202
    t = _esperar(c, resposta.json()["id"])
    assert t["estado"] == "concluida", t
    loja = c.get(f"/api/lojas/{t['resultado_id']}").json()
    assert loja["status"] == "aguardando_verificacao"
    assert (
        loja["motivo_status"]
        == f"Provedor claude_cli indisponível: {status_ia['motivo_indisponivel']}"
    )
    assert "Camiseta" in c.get(f"/api/lojas/{t['resultado_id']}/markdown").text


def test_consulta_usa_provedor_modelos_e_host_da_configuracao(tmp_path, monkeypatch):
    from raio_x import analise, verificacao_evidencia
    from raio_x.provedores_ia import ConfigIA

    monkeypatch.setattr("raio_x.provedores_ia.load_dotenv", lambda: None)
    monkeypatch.setenv("OPENAI_API_KEY", "chave-ficticia")
    monkeypatch.setattr("raio_x.site.conector.BuscadorSite", _buscador_falso)
    host = "0.0.0.0"  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
    ConfigIA(tmp_path).atualizar(
        provedor_ativo="openai",
        modelo_verificacao="gpt-verifica",
        modelo_analise="gpt-analisa",
    )
    chamadas = []

    def verificar(system, user, schema, modelo, *, provedor, host, tentativas):
        chamadas.append(("verificacao", provedor, modelo, host))
        dados = veredito(aprovadas=("comercial",))
        dados["dimensoes"]["comercial"]["evidencias"][0]["trecho"] = (
            "Camiseta básica R$ 59,90"
        )
        return schema.model_validate(dados)

    def analisar(system, user, schema, modelo, *, provedor, host, tentativas):
        chamadas.append(("analise", provedor, modelo, host))
        return schema.model_validate(
            {
                "tipo_negocio": "ecommerce",
                "potencial": {"nota": 65, "justificativa": "Venda online"},
                "segmento_porte": {
                    "segmento": "Moda",
                    "porte": "pequeno",
                    "justificativa": "Vende camisetas",
                    "trecho": "Camiseta básica R$ 59,90",
                },
                "fit": [],
            }
        )

    monkeypatch.setattr(verificacao_evidencia, "executar_estruturado", verificar)
    monkeypatch.setattr(analise, "executar_estruturado", analisar)
    c = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist", host=host))
    resposta = c.post(
        "/api/tarefas/consulta", json={"url": "https://example-lojanova.com.br/"}
    )
    assert resposta.status_code == 202
    t = _esperar(c, resposta.json()["id"])
    assert t["estado"] == "concluida", t
    assert chamadas == [
        ("verificacao", "openai", "gpt-verifica", host),
        ("analise", "openai", "gpt-analisa", host),
    ]
    arquivo = tmp_path / "consultas" / t["resultado_id"] / "resultado.json"
    [reg] = ler_json_resultado(arquivo)
    assert reg["rodada"]["modelo_verificacao"] == "gpt-verifica"
    assert reg["analise"]["modelo"] == "gpt-analisa"
    assert reg["analise"]["erro"] is None


def test_lote_rejeita_arquivo_fora_do_repositorio(tmp_path):
    c = TestClient(criar_app(tmp_path / "s", dist=tmp_path / "sem-dist"))
    assert (
        c.post("/api/tarefas/lote", json={"arquivo": "../../etc/passwd"}).status_code
        == 422
    )


def test_loja_expoe_contatos_do_registro_e_do_markdown(tmp_path):
    texto = (
        "Camiseta R$ 59,90. Atendimento (11) 3333-4444, WhatsApp [fale](https://wa.me/5511912345678). "
        "SAC 0800 123 4567. [sac@loja-a.example](mailto:sac@loja-a.example) logo@2x.png"
    )
    csv = escrever_csv(tmp_path, [(1, "https://example-a.com.br/")])
    saida = tmp_path / "saida"
    coletar_csv(
        csv,
        saida,
        buscador({"https://example-a.com.br/": ok("https://example-a.com.br/", texto)}),
    )
    c = TestClient(criar_app(saida, dist=tmp_path / "sem-dist"))
    so_coleta = c.get("/api/lojas/1").json()[
        "contatos"
    ]  # sem verificação: extraído do markdown
    verificar_pasta(saida, VerificadorFalso(veredito()))
    contatos = c.get("/api/lojas/1").json()[
        "contatos"
    ]  # gravado por verificar_registro
    assert so_coleta == contatos
    assert [(t["numero"], t["whatsapp"]) for t in contatos["telefones"]] == [
        ("(11) 3333-4444", "https://wa.me/551133334444"),
        ("(11) 91234-5678", "https://wa.me/5511912345678"),
        ("0800 123 4567", None),
    ]
    assert contatos["emails"] == [
        {"email": "sac@loja-a.example", "mailto": "mailto:sac@loja-a.example"}
    ]
    # A tela da fila não usa os contatos: eles só saem na rota da loja (#530).
    assert c.get("/api/fila").json()["lojas"][0]["contatos"] is None


def test_api_expoe_tipo_negocio_segmento_porte_e_alerta_g22_em_fila_loja_e_fit(
    tmp_path,
):
    csv = escrever_csv(
        tmp_path,
        [
            (1, "https://example-clinica.med.br/"),
            (2, "https://example-pulsoflow.com.br/"),
        ],
    )
    saida = tmp_path / "saida"
    texto_clinica = (
        "Clínica Saúde Plena. 3 unidades em São Paulo e corpo clínico com 18 especialistas. "
        * 15
    )
    texto_saas = (
        "PulsoFlow SaaS. Mais de 450 empresas usuárias ativas com ambiente multi-filial. "
        * 15
    )
    coletar_csv(
        csv,
        saida,
        buscador(
            {
                "https://example-clinica.med.br/": ok(
                    "https://example-clinica.med.br/", texto_clinica
                ),
                "https://example-pulsoflow.com.br/": ok(
                    "https://example-pulsoflow.com.br/", texto_saas
                ),
            }
        ),
    )

    def fake_verificar(entrada):
        tipo = "clinica" if "clinica" in entrada["url_bruta"] else "saas"
        return {
            **veredito(tipo_negocio=tipo),
            "id": entrada["id"],
            "url_bruta": entrada["url_bruta"],
            "fonte": entrada["fonte"],
        }

    def fake_analisar(entrada):
        if entrada["tipo_negocio"] == "clinica":
            return {
                "analise": {
                    "tipo_negocio": "clinica",
                    "potencial": {
                        "nota": 80,
                        "escala": "0-100",
                        "justificativa": "3 unidades",
                    },
                    "segmento_porte": {
                        "segmento": "Clínica médica e odontológica",
                        "porte": "medio",
                        "justificativa": "3 unidades e 18 especialistas",
                        "trecho": "3 unidades em São Paulo e corpo clínico com 18 especialistas.",
                    },
                    "segmento_porte_erro": None,
                    "modelo": "claude-haiku-5-5",
                    "erro": None,
                },
                "fit": [
                    {
                        "produto": "Agentes de IA sob medida",
                        "estado": "pontuado",
                        "nota": 7,
                        "criterio_alcancado": "Agendamento",
                        "por_que": "p",
                        "por_que_nao": "pn",
                        "o_que_falta": "of",
                        "evidencias": [
                            {
                                "trecho": "3 unidades em São Paulo",
                                "fonte": entrada["fonte"],
                            }
                        ],
                    }
                ],
            }
        return {
            "analise": {
                "tipo_negocio": "saas",
                "potencial": {
                    "nota": 65,
                    "escala": "0-100",
                    "justificativa": "SaaS B2B",
                },
                "segmento_porte": None,
                "segmento_porte_erro": "Trava G22: trecho de segmento_porte ausente da página",
                "modelo": "claude-haiku-5-5",
                "erro": None,
            },
            "fit": [],
        }

    verificar_pasta(saida, fake_verificar, analisar_fn=fake_analisar)
    c = TestClient(criar_app(saida, dist=tmp_path / "sem-dist"))

    fila = c.get("/api/fila").json()["lojas"]
    l1 = next(x for x in fila if x["id"] == "1")
    assert l1["tipo_negocio"] == "clinica"
    assert l1["segmento"] == "Clínica médica e odontológica"
    assert l1["porte"] == "medio"
    assert l1["segmento_porte_justificativa"] == "3 unidades e 18 especialistas"
    assert (
        l1["segmento_porte_trecho"]
        == "3 unidades em São Paulo e corpo clínico com 18 especialistas."
    )
    assert "squad" not in l1 and "squad_justificativa" not in l1

    loja1 = c.get("/api/lojas/1").json()
    assert (
        loja1["segmento"] == "Clínica médica e odontológica"
        and loja1["porte"] == "medio"
    )
    assert "squad" not in loja1

    loja2 = c.get("/api/lojas/2").json()
    assert loja2["tipo_negocio"] == "saas"
    assert loja2["segmento"] is None and loja2["porte"] is None
    assert loja2["potencial"] == 65
    assert any(
        a["gravidade"] == "atencao" and "G22" in a["texto"] for a in loja2["alertas"]
    )

    fit = c.get("/api/fit").json()
    assert fit["disponivel"] is True
    ln1 = next(ln for ln in fit["linhas"] if ln["id"] == "1")
    assert (ln1["tipo_negocio"], ln1["segmento"], ln1["porte"]) == (
        "clinica",
        "Clínica médica e odontológica",
        "medio",
    )
    assert "squad" not in ln1


def test_montar_loja_nao_herda_tipo_negocio_quando_identidade_falsa():
    from raio_x.web.dados import montar_loja

    reg_rejeitado = {
        "id": "1",
        "url_bruta": "https://example-clinica.med.br/",
        "coleta": {
            "id": "1",
            "url_bruta": "https://example-clinica.med.br/",
            "status_coleta": "ok",
        },
        "verificacao": {
            **veredito(aprovadas=(), tipo_negocio="clinica"),
            "identidade": {
                "e_loja_do_lead": False,
                "motivo": "Página de terceiros",
                "trechos": [],
            },
        },
        "analise": None,
    }
    assert montar_loja(reg_rejeitado)["tipo_negocio"] is None

    reg_aprovado = {
        **reg_rejeitado,
        "verificacao": {
            **veredito(aprovadas=("comercial",), tipo_negocio="clinica"),
            "identidade": {"e_loja_do_lead": True, "motivo": "Ok", "trechos": []},
        },
    }
    assert montar_loja(reg_aprovado)["tipo_negocio"] == "clinica"
