"""Contrato HTTP de lotes, com coleta e verificação falsas."""

from threading import Event

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402
from test_web import _buscador_falso, _esperar, preparar_saida  # noqa: E402


@pytest.fixture
def cliente(tmp_path):
    tarefas = Tarefas(
        tmp_path, fabrica_buscador=_buscador_falso, verificar_fn=VerificadorFalso()
    )
    with TestClient(
        criar_app(tmp_path, dist=tmp_path / "sem-dist", tarefas=tarefas)
    ) as c:
        yield c


@pytest.mark.parametrize("coluna_url", [None, "", "  "])
def test_previa_utf8_sem_criar_tarefa_ou_lote(cliente, tmp_path, coluna_url):
    resposta = cliente.post(
        "/api/tarefas/lote/previa",
        files={
            "arquivo": (
                "Contatos.CSV",
                "nome,website\nClínica,https://example-a.com.br/\nSem URL,\n".encode(),
            )
        },
        data={} if coluna_url is None else {"coluna_url": coluna_url},
    )
    assert resposta.status_code == 200, resposta.text
    assert resposta.json() == {
        "arquivo": "Contatos.CSV",
        "encoding": "utf-8",
        "delimitador": ",",
        "colunas": ["nome", "website"],
        "coluna_url": "website",
        "previa": [
            {"nome": "Clínica", "website": "https://example-a.com.br/"},
            {"nome": "Sem URL", "website": ""},
        ],
        "total_urls": 1,
        "ignoradas": 1,
        "ids_gerados": True,
    }
    assert cliente.get("/api/tarefas").json() == []
    assert not (tmp_path / "lotes").exists()


def test_planilha_de_exemplo_cria_lote_ativo_e_alimenta_fila(cliente, tmp_path):
    resposta = cliente.post("/api/tarefas/lote", json={})
    assert resposta.status_code == 202, resposta.text
    tarefa = _esperar(cliente, resposta.json()["id"])
    assert tarefa["estado"] == "concluida", tarefa
    lote_id = tarefa["lote_id"]
    status = cliente.get("/api/status").json()
    assert status["tem_dados"] is True
    lote = status["lote_ativo"]
    assert lote["lote_id"] == lote_id and lote["tarefa_id"] == tarefa["id"]
    assert lote["estado"] == "concluido" and lote["ativo"] is True
    fila = cliente.get("/api/fila").json()
    assert fila["resumo"]["lote"] == lote
    assert len(fila["lojas"]) == 10
    assert (tmp_path / "lotes" / lote_id / "entrada.csv").is_file()
    assert not (tmp_path / "resultado.json").exists()


def _upload(cliente, conteudo, nome="leads.csv", coluna_url=None):
    return cliente.post(
        "/api/tarefas/lote/upload",
        files={"arquivo": (nome, conteudo)},
        data={} if coluna_url is None else {"coluna_url": coluna_url},
    )


def test_upload_latin1_usa_coluna_escolhida_e_preserva_bytes(cliente, tmp_path):
    conteudo = "id;Clínica;Destino\nlead-2;Saúde;https://example-a.com.br/\n".encode(
        "latin-1"
    )
    previa = cliente.post(
        "/api/tarefas/lote/previa",
        files={"arquivo": ("leads.csv", conteudo)},
        data={"coluna_url": "destino"},
    )
    assert previa.status_code == 200, previa.text
    assert (
        previa.json()["encoding"] == "latin-1" and previa.json()["delimitador"] == ";"
    )
    assert previa.json()["previa"] == [
        {"id": "lead-2", "Clínica": "Saúde", "Destino": "https://example-a.com.br/"}
    ]
    assert previa.json()["ids_gerados"] is False
    resposta = _upload(cliente, conteudo, coluna_url="destino")
    assert resposta.status_code == 202, resposta.text
    tarefa = _esperar(cliente, resposta.json()["id"])
    assert tarefa["estado"] == "concluida", tarefa
    assert (
        tmp_path / "lotes" / tarefa["lote_id"] / "entrada.csv"
    ).read_bytes() == conteudo
    fila = cliente.get("/api/fila").json()
    assert fila["resumo"]["lote"]["coluna_url"] == "Destino"
    assert [(loja["id"], loja["url_bruta"]) for loja in fila["lojas"]] == [
        ("lead-2", "https://example-a.com.br/")
    ]


def _submeter(cliente, csv, nome="leads.csv"):
    resposta = _upload(cliente, csv, nome)
    assert resposta.status_code == 202, resposta.text
    return _esperar(cliente, resposta.json()["id"])


def test_historico_persiste_dois_lotes_sem_sobrescrever_o_primeiro(cliente, tmp_path):
    original = b"url\nhttps://example-a.com.br/\n"
    primeiro = _submeter(cliente, original, "primeiro.csv")
    assert primeiro["estado"] == "concluida", primeiro
    pasta = tmp_path / "lotes" / primeiro["lote_id"]
    resultado = (pasta / "resultado.json").read_bytes()
    segundo = _submeter(cliente, b"url\nhttps://example-b.com.br/\n", "segundo.csv")
    assert segundo["estado"] == "concluida", segundo
    resposta = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist")).get(
        "/api/lotes"
    )
    assert resposta.status_code == 200, resposta.text
    historico = resposta.json()
    assert historico["ativo"] == segundo["lote_id"]
    assert {lote["arquivo_original"]: lote["ativo"] for lote in historico["lotes"]} == {
        "primeiro.csv": False,
        "segundo.csv": True,
    }
    a, b = historico["lotes"]
    assert (a["criado_em"], a["lote_id"]) > (b["criado_em"], b["lote_id"])
    assert (pasta / "entrada.csv").read_bytes() == original
    assert (pasta / "resultado.json").read_bytes() == resultado


def test_leituras_por_lote_nao_trocam_o_ativo_nem_usam_consulta_avulsa(cliente):
    anterior = _submeter(cliente, b"id,url\nantigo,https://example-a.com.br/\n")
    atual = _submeter(cliente, b"id,url\nnovo,https://example-b.com.br/\n")
    assert anterior["estado"] == atual["estado"] == "concluida"
    consulta = cliente.post(
        "/api/tarefas/consulta", json={"url": "https://example-avulsa.com.br/"}
    )
    assert consulta.status_code == 202, consulta.text
    avulsa = _esperar(cliente, consulta.json()["id"])["resultado_id"]
    parametros = {"lote_id": anterior["lote_id"]}

    fila = cliente.get("/api/fila", params=parametros).json()
    assert fila["resumo"]["lote"]["lote_id"] == anterior["lote_id"]
    assert fila["resumo"]["lote"]["ativo"] is False
    assert [loja["id"] for loja in fila["lojas"]] == ["antigo"]
    loja = cliente.get("/api/lojas/antigo", params=parametros).json()
    assert loja["url_bruta"] == "https://example-a.com.br/" and loja["posicao"] == 1
    assert (
        "Camiseta" in cliente.get("/api/lojas/antigo/markdown", params=parametros).text
    )
    assert [
        linha["id"]
        for linha in cliente.get("/api/fit", params=parametros).json()["linhas"]
    ] == ["antigo"]
    for rota in (
        "/api/fila",
        "/api/fit",
        "/api/lojas/novo",
        "/api/lojas/novo/markdown",
    ):
        assert cliente.get(rota, params={"lote_id": "desconhecido"}).status_code == 404
    for id_ in ("novo", avulsa):
        for sufixo in ("", "/markdown"):
            assert (
                cliente.get(f"/api/lojas/{id_}{sufixo}", params=parametros).status_code
                == 404
            )
            assert cliente.get(f"/api/lojas/{id_}{sufixo}").status_code == 200
    assert cliente.get("/api/lojas/novo").json()["posicao"] == 1
    assert cliente.get(f"/api/lojas/{avulsa}").json()["posicao"] is None
    assert (
        cliente.get("/api/status").json()["lote_ativo"]["lote_id"] == atual["lote_id"]
    )


def test_ativar_lote_concluido_troca_a_fila_e_id_desconhecido_retorna_404(cliente):
    primeiro = _submeter(cliente, b"id,url\nprimeiro,https://example-a.com.br/\n")[
        "lote_id"
    ]
    _submeter(cliente, b"id,url\nsegundo,https://example-b.com.br/\n")
    resposta = cliente.post(f"/api/lotes/{primeiro}/ativar")
    assert resposta.status_code == 200, resposta.text
    ativado = resposta.json()
    assert ativado["lote_id"] == primeiro and ativado["ativo"] is True
    assert cliente.post("/api/lotes/desconhecido/ativar").status_code == 404
    assert cliente.get("/api/status").json()["lote_ativo"] == ativado
    assert [loja["id"] for loja in cliente.get("/api/fila").json()["lojas"]] == [
        "primeiro"
    ]


def test_lote_ativo_sobrevive_a_falha_e_disparos_em_conflito_nao_criam_orfaos(tmp_path):
    iniciou, liberar = Event(), Event()

    def buscador_lento_com_falha():
        iniciou.set()
        if not liberar.wait(5):
            raise TimeoutError("Teste não liberou a coleta")
        raise RuntimeError("Falha simulada na coleta")

    with TestClient(
        criar_app(
            tmp_path,
            dist=tmp_path / "sem-dist",
            tarefas=Tarefas(
                tmp_path,
                fabrica_buscador=_buscador_falso,
                verificar_fn=VerificadorFalso(),
            ),
        )
    ) as cliente:
        csv = b"url\nhttps://example-a.com.br/\n"
        ativo = _submeter(cliente, csv)["lote_id"]

    tarefas = Tarefas(
        tmp_path,
        fabrica_buscador=buscador_lento_com_falha,
        verificar_fn=VerificadorFalso(),
    )
    with TestClient(
        criar_app(tmp_path, dist=tmp_path / "sem-dist", tarefas=tarefas),
        raise_server_exceptions=False,
    ) as cliente:
        resposta = _upload(cliente, csv, "falha.csv")
        assert resposta.status_code == 202, resposta.text
        tarefa = resposta.json()
        try:
            assert iniciou.wait(5)
            assert _upload(cliente, csv).status_code == 409
            assert cliente.post("/api/tarefas/lote", json={}).status_code == 409
            historico = cliente.get("/api/lotes").json()
            estados = {lote["lote_id"]: lote["estado"] for lote in historico["lotes"]}
            assert estados == {ativo: "concluido", tarefa["lote_id"]: "rodando"}
            assert (
                cliente.post(f"/api/lotes/{tarefa['lote_id']}/ativar").status_code
                == 409
            )
        finally:
            liberar.set()
        fim = _esperar(cliente, tarefa["id"])
        assert fim["estado"] == "falhou"
        assert fim["erro"] == "RuntimeError: Falha simulada na coleta"
        historico = cliente.get("/api/lotes").json()
        assert historico["ativo"] == ativo
        falha = next(
            lote for lote in historico["lotes"] if lote["lote_id"] == tarefa["lote_id"]
        )
        assert falha["estado"] == "falhou" and falha["erro"] == fim["erro"]
        assert falha["terminado_em"] is not None
        assert cliente.get("/api/fila").json()["resumo"]["lote"]["lote_id"] == ativo


@pytest.mark.parametrize(
    "metodo,rota,kwargs",
    [
        ("GET", "/api/lotes", {}),
        ("POST", "/api/lotes/desconhecido/ativar", {}),
        ("GET", "/api/status", {}),
        ("GET", "/api/fila", {}),
        ("GET", "/api/lojas/1", {}),
        ("GET", "/api/lojas/1/markdown", {}),
        ("GET", "/api/fit", {}),
        ("POST", "/api/tarefas/lote", {"json": {}}),
        (
            "POST",
            "/api/tarefas/lote/upload",
            {"files": {"arquivo": ("leads.csv", b"url\nhttps://example-a.com.br/\n")}},
        ),
    ],
)
def test_historico_corrompido_retorna_500_sem_sobrescrever(
    tmp_path, metodo, rota, kwargs
):
    arquivo = tmp_path / "lotes" / "historico.json"
    arquivo.parent.mkdir()
    original = b'{"ativo": null, "lotes": ['
    arquivo.write_bytes(original)
    cliente = TestClient(
        criar_app(tmp_path, dist=tmp_path / "sem-dist"), raise_server_exceptions=False
    )
    resposta = cliente.request(metodo, rota, **kwargs)
    assert resposta.status_code == 500, resposta.text
    assert "Histórico de lotes corrompido" in resposta.json()["detail"]
    assert arquivo.read_bytes() == original


@pytest.mark.parametrize("rota", ["previa", "upload"])
@pytest.mark.parametrize(
    "nome,conteudo,mensagem,colunas",
    [
        ("leads.txt", b"url\nhttps://example-a.com.br/\n", "extensão .csv", None),
        (
            "leads.csv",
            b"nome,contato\nLoja,https://example-a.com.br/\n",
            "Coluna de URL",
            ["nome", "contato"],
        ),
        ("leads.csv", b"x" * (5 * 1024 * 1024 + 1), "5 MB", None),
        (
            "leads.csv",
            b"url\n" + b"https://example-a.com.br/\n" * 1001,
            "1000 URLs",
            ["url"],
        ),
        (
            "leads.csv",
            b"id,url\nmesmo,https://example-a.com.br/\nmesmo,https://example-b.com.br/\n",
            "ID duplicado",
            ["id", "url"],
        ),
    ],
    ids=["extensao", "coluna", "tamanho", "urls", "id"],
)
def test_multipart_invalido_retorna_422_sem_criar_lote(
    cliente, rota, nome, conteudo, mensagem, colunas
):
    resposta = cliente.post(
        f"/api/tarefas/lote/{rota}", files={"arquivo": (nome, conteudo)}
    )
    assert resposta.status_code == 422, resposta.text
    detalhe = resposta.json()["detail"]
    if nome == "leads.txt":
        assert mensagem in detalhe
    else:
        assert detalhe["colunas"] == colunas
        [erro] = detalhe["erros"]
        assert isinstance(erro["linha"], int) and mensagem in erro["erro"]
    assert cliente.get("/api/lotes").json() == {"ativo": None, "lotes": []}
    assert cliente.get("/api/tarefas").json() == []


def test_sem_historico_api_le_resultado_da_raiz(tmp_path):
    saida = preparar_saida(tmp_path)
    cliente = TestClient(criar_app(saida, dist=tmp_path / "sem-dist"))
    assert cliente.get("/api/lotes").json() == {"ativo": None, "lotes": []}
    status = cliente.get("/api/status").json()
    assert status["tem_dados"] is True and status["lote_ativo"] is None
    fila = cliente.get("/api/fila").json()
    assert fila["resumo"]["lote"] is None and fila["resumo"]["total"] == 3
    assert cliente.get("/api/lojas/1").json()["posicao"] == 1
    assert "Camiseta" in cliente.get("/api/lojas/1/markdown").text
    assert [linha["id"] for linha in cliente.get("/api/fit").json()["linhas"]] == [
        "1",
        "2",
    ]
