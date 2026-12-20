"""Lotes no banco (#195): o JSON é derivado, os lotes antigos entram iguais e as rotas não mudam.

Só dados sintéticos (domínios e nomes reservados), sem rede.
"""

import json

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    Buscador,
    csv_de,
    esperar_estado,
    ligar,
    montar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402
from test_web import _buscador_falso, _esperar  # noqa: E402

CSV_A = b"id,url\nprimeiro,https://example-a.com.br/\n"
CSV_B = b"id,url\nsegundo,https://example-b.com.br/\n"


def _arquivo(tmp_path):
    return tmp_path / "saida" / "lotes" / "historico.json"


def _cliente(tmp_path, tarefas):
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    return TestClient(app)


def _upload(cliente, conteudo, nome="leads.csv"):
    return cliente.post("/api/tarefas/lote/upload", files={"arquivo": (nome, conteudo)})


def _historico_antigo(tmp_path):
    """Um `historico.json` de antes do banco, escrito pela classe que sempre o escreveu.

    Lotes concluído, que falhou, ainda na fila e com tarefa de antes da execução durável, com nomes
    com acento e caminho do Windows, e um deles ativo.
    """
    antigo = HistoricoLotes(tmp_path / "saida")
    a = antigo.registrar("Contatos Clínica.CSV", 10, 2, "website")
    antigo.atualizar(a["lote_id"], tarefa_id="tarefa-de-antes-1", estado="rodando")
    antigo.concluir(a["lote_id"])
    b = antigo.registrar("C:\\pasta\\Lojas São João.csv", 4, 0, "url")
    antigo.atualizar(b["lote_id"], estado="rodando")
    antigo.falhar(b["lote_id"], "A tarefa falhou: erro sintético")
    c = antigo.registrar("terceiro.csv", 1, 0, "site")
    d = antigo.registrar("quarto.csv", 7, 3, "website")
    antigo.atualizar(d["lote_id"], tarefa_id="tarefa-de-antes-2", estado="rodando")
    antigo.concluir(d["lote_id"])
    antigo.ativar(a["lote_id"])
    assert antigo.ativo()["lote_id"] == a["lote_id"]
    return [a["lote_id"], b["lote_id"], c["lote_id"], d["lote_id"]]


# ---------------------------------------------------------------- critério 4: lotes antigos iguais


def test_lotes_de_antes_do_banco_aparecem_iguais_depois_da_importacao(tmp_path):
    ids = _historico_antigo(tmp_path)
    antes_listar = HistoricoLotes(tmp_path / "saida").listar()
    antes_arquivo = json.loads(_arquivo(tmp_path).read_text(encoding="utf-8"))
    assert len(antes_listar) == 4 and antes_arquivo["ativo"] == ids[0]

    tarefas = montar(tmp_path)
    with _cliente(tmp_path, tarefas) as cliente:
        depois_rota = cliente.get("/api/lotes").json()
        depois_listar = tarefas.historico.listar()
        # A rota e a lista: campo a campo, lote a lote, na mesma ordem.
        assert depois_rota == {"ativo": ids[0], "lotes": antes_listar}
        assert len(depois_listar) == len(antes_listar)
        for antes, depois in zip(antes_listar, depois_listar, strict=True):
            assert list(depois) == list(
                antes
            )  # os onze campos e `ativo`, na mesma ordem
            for campo in antes:
                assert depois[campo] == antes[campo], campo
        for (
            lote_id
        ) in ids:  # cada lote, também pela rota de leitura da fila e pelo `obter`
            assert tarefas.historico.obter(lote_id) == next(
                x for x in antes_listar if x["lote_id"] == lote_id
            )
        assert cliente.get("/api/status").json()["lote_ativo"] == next(
            x for x in antes_listar if x["lote_id"] == ids[0]
        )
    # O arquivo regenerado tem o mesmo conteúdo que o antigo (a ordem dos lotes e o ponteiro).
    assert json.loads(_arquivo(tmp_path).read_text(encoding="utf-8")) == antes_arquivo
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_a_importacao_guarda_o_ponteiro_e_o_arquivo_deixa_de_ser_lido(tmp_path):
    ids = _historico_antigo(tmp_path)
    tarefas = montar(tmp_path)
    assert tarefas.historico.ativo()["lote_id"] == ids[0]  # importa na primeira leitura
    # Depois da importação o banco manda: mexer no arquivo não muda o que as rotas mostram.
    _arquivo(tmp_path).write_text('{"ativo": null, "lotes": []}', encoding="utf-8")
    assert tarefas.historico.ativo()["lote_id"] == ids[0]
    assert len(tarefas.historico.listar()) == 4
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


# ---------------------------------------------------------------- critério 3: o JSON é regenerado


@pytest.mark.parametrize("estrago", ["apagado", "corrompido", "vazio"])
def test_json_apagado_ou_corrompido_e_regenerado_do_banco_na_subida(tmp_path, estrago):
    primeiro = montar(tmp_path)
    tarefa = primeiro.processar_planilha(_csv(tmp_path))
    assert esperar_estado(primeiro, tarefa["id"])["estado"] == "concluida"
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    valido = _arquivo(tmp_path).read_bytes()
    assert json.loads(valido)["ativo"] == tarefa["lote_id"]

    if estrago == "apagado":
        _arquivo(tmp_path).unlink()
    elif estrago == "corrompido":
        _arquivo(tmp_path).write_bytes(b'{"ativo": "L1", "lotes": [')
    else:
        _arquivo(tmp_path).write_bytes(b"")

    reiniciada = montar(tmp_path)  # um processo novo, sobre o mesmo banco
    reiniciada.na_subida()
    assert _arquivo(tmp_path).read_bytes() == valido  # igual ao que o banco manda
    assert [x["lote_id"] for x in HistoricoLotes(tmp_path / "saida").listar()] == [
        tarefa["lote_id"]
    ]
    with _cliente(tmp_path, reiniciada) as cliente:
        assert cliente.get("/api/lotes").json()["ativo"] == tarefa["lote_id"]
    reiniciada._exec.shutdown(wait=True)  # noqa: SLF001


def test_json_apagado_e_regenerado_na_proxima_gravacao_sem_subida(tmp_path):
    tarefas = montar(tmp_path)
    primeira = tarefas.processar_planilha(_csv(tmp_path))
    esperar_estado(tarefas, primeira["id"])
    _arquivo(tmp_path).unlink()
    segunda = tarefas.processar_planilha(_csv(tmp_path))
    esperar_estado(tarefas, segunda["id"])
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
    antigo = HistoricoLotes(tmp_path / "saida").listar()
    assert {x["lote_id"] for x in antigo} == {primeira["lote_id"], segunda["lote_id"]}


def test_json_corrompido_antes_da_importacao_e_recusado_e_nao_e_alterado(tmp_path):
    arquivo = _arquivo(tmp_path)
    arquivo.parent.mkdir(parents=True)
    arquivo.write_bytes(b'{"ativo": "L1", "lotes": [')
    tarefas = montar(tmp_path)
    tarefas.na_subida()  # a subida não derruba o app: só registra e deixa a rota recusar
    with _cliente(tmp_path, tarefas) as cliente:
        resposta = cliente.get("/api/lotes")
        assert resposta.status_code == 500
        assert "Histórico de lotes corrompido" in resposta.json()["detail"]
    assert arquivo.read_bytes() == b'{"ativo": "L1", "lotes": ['  # nada foi sobrescrito
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def _csv(tmp_path):
    return csv_de(tmp_path, [URL_A])


def test_arquivo_derivado_reflete_o_banco_a_cada_escrita(tmp_path):
    tarefas = montar(tmp_path, buscador=Buscador(parar_na=1))
    tarefa = tarefas.processar_planilha(_csv(tmp_path))
    tarefas.fabrica_buscador.chegou.wait(10)
    dados = json.loads(_arquivo(tmp_path).read_text(encoding="utf-8"))
    assert [x["estado"] for x in dados["lotes"]] == ["rodando"]
    assert dados["ativo"] is None
    tarefas.fabrica_buscador.liberar.set()
    assert esperar_estado(tarefas, tarefa["id"])["estado"] == "concluida"
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
    dados = json.loads(_arquivo(tmp_path).read_text(encoding="utf-8"))
    assert dados["ativo"] == tarefa["lote_id"]
    assert [x["estado"] for x in dados["lotes"]] == ["concluido"]
    assert dados["versao_esquema"] == 1  # o formato do arquivo não mudou


# ---------------------------------------------------------------- critério 5: as rotas não mudam


def _normalizar(valor, ids):
    """Troca ids de lote e instantes por marcadores, para comparar a forma e os valores estáveis."""
    if isinstance(valor, dict):
        return {
            chave: (
                "<instante>"
                if chave in ("criado_em", "terminado_em") and item is not None
                else "<tarefa>"
                if chave == "tarefa_id" and item is not None
                else _normalizar(item, ids)
            )
            for chave, item in valor.items()
        }
    if isinstance(valor, list | tuple):
        return [_normalizar(item, ids) for item in valor]
    if isinstance(valor, str):
        for numero, lote_id in enumerate(ids):
            valor = valor.replace(lote_id, f"<L{numero}>")
    return valor


def _roteiro(cliente):
    """As rotas antigas de lote, de ponta a ponta; devolve o que cada uma respondeu."""
    visto = {"vazio": cliente.get("/api/lotes").json()}
    ids = []
    for conteudo in (CSV_A, CSV_B):
        resposta = _upload(cliente, conteudo)
        assert resposta.status_code == 202, resposta.text
        tarefa = _esperar(cliente, resposta.json()["id"])
        assert tarefa["estado"] == "concluida", tarefa
        ids.append(tarefa["lote_id"])
    primeiro, segundo = ids
    visto["lotes"] = cliente.get("/api/lotes").json()
    ativar = cliente.post(f"/api/lotes/{primeiro}/ativar")
    visto["ativar"] = (ativar.status_code, ativar.json())
    desconhecido = cliente.post("/api/lotes/desconhecido/ativar")
    visto["ativar_desconhecido"] = (desconhecido.status_code, desconhecido.json())
    visto["depois_de_ativar"] = cliente.get("/api/lotes").json()
    visto["status_lote_ativo"] = cliente.get("/api/status").json()["lote_ativo"]
    visto["fila_lote"] = cliente.get("/api/fila").json()["resumo"]["lote"]
    visto["ativo_segundo"] = cliente.post(f"/api/lotes/{segundo}/ativar").json()
    normalizado = _normalizar(visto, ids)
    for chave in (
        "lotes",
        "depois_de_ativar",
    ):  # lotes do mesmo segundo: a ordem depende do sufixo
        normalizado[chave]["lotes"].sort(key=lambda lote: lote["lote_id"])
    return normalizado, ids


def test_rotas_de_lote_respondem_no_mesmo_formato_em_memoria_e_no_banco(tmp_path):
    memoria = Tarefas(
        tmp_path / "memoria" / "saida",
        fabrica_buscador=_buscador_falso,
        verificar_fn=VerificadorFalso(),
    )
    app = criar_app(
        tmp_path / "memoria" / "saida", dist=tmp_path / "sem-dist", tarefas=memoria
    )
    with TestClient(app) as cliente:
        esperado, _ = _roteiro(cliente)

    duravel = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=_buscador_falso,
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path),
    )
    with _cliente(tmp_path, duravel) as cliente:
        obtido, ids = _roteiro(cliente)

    assert obtido == esperado
    assert esperado["ativar_desconhecido"] == [
        404,
        {"detail": "Lote não encontrado: desconhecido."},
    ]
    lote = esperado["lotes"]["lotes"][0]
    assert list(lote) == [
        "lote_id",
        "arquivo_original",
        "criado_em",
        "terminado_em",
        "total_urls",
        "ignoradas",
        "coluna_url",
        "estado",
        "erro",
        "tarefa_id",
        "pasta",
        "ativo",
    ]
    assert set(esperado["lotes"]) == {"ativo", "lotes"}
    assert len(ids) == 2
    memoria._exec.shutdown(wait=True)  # noqa: SLF001
    duravel._exec.shutdown(wait=True)  # noqa: SLF001


def test_a_pasta_do_lote_continua_em_saida_lotes_id(tmp_path):
    tarefas = montar(tmp_path)
    tarefa = tarefas.processar_planilha(_csv(tmp_path))
    esperar_estado(tarefas, tarefa["id"])
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
    pasta = tarefas.historico.pasta(tarefa["lote_id"])
    assert pasta == (tmp_path / "saida" / "lotes" / tarefa["lote_id"]).resolve()
    assert (pasta / "entrada.csv").is_file()
