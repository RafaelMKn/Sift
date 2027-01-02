"""Quem usa só a página inicial continua igual com páginas extras (#586). Só dados sintéticos."""

import pytest
from fastapi.testclient import TestClient

from raio_x.arquivos import ler_json_resultado
from raio_x.pipeline import coletar_csv, verificar_pasta
from raio_x.web.app import criar_app
from test_issue_586_paginas_extras import BASE, INICIAL, Busca, pagina, resposta
from test_pipeline import VerificadorFalso, escrever_csv

DA_INICIAL = "atendimento@example-a.com.br"
DA_EXTRA = "garantia@example-a.com.br"
FRASE_EXTRA = "Trecho que apenas a pagina sobre tem"
TEXTO_INICIAL = f"{INICIAL}\nEscreva para {DA_INICIAL}."


@pytest.fixture
def saida(tmp_path):
    valor = resposta(pagina("/sobre", FRASE_EXTRA + "."))
    valor["markdown"] = valor["paginas"][0]["markdown"] = TEXTO_INICIAL
    pasta = tmp_path / "saida"
    entrada = escrever_csv(tmp_path, [(1, BASE + "/")])
    coletar_csv(entrada, pasta, Busca({BASE + "/": valor}))
    verificar_pasta(pasta, verificar_fn=VerificadorFalso())
    [registro] = ler_json_resultado(pasta / "resultado.json")
    [extra] = registro["coleta"]["evidencia"]["paginas"]
    # Um contato posto direto no arquivo da extra: quem o lesse o mostraria.
    arquivo = pasta / extra["arquivo"]
    texto = arquivo.read_text(encoding="utf-8")
    arquivo.write_text(f"{texto}\n{DA_EXTRA}", encoding="utf-8")
    return pasta


def test_issue_586_rotas_da_loja_usam_so_a_inicial(saida, tmp_path):
    cliente = TestClient(criar_app(saida, dist=tmp_path / "sem-dist"))
    assert cliente.get("/api/lojas/1/markdown").text == TEXTO_INICIAL
    detalhe = cliente.get("/api/lojas/1").text
    assert DA_INICIAL in detalhe  # controle: os contatos da loja vêm da inicial
    assert DA_EXTRA not in detalhe and FRASE_EXTRA not in detalhe
    fila = cliente.get("/api/fila").text
    assert DA_EXTRA not in fila and FRASE_EXTRA not in fila


@pytest.mark.db
@pytest.mark.integracao
def test_issue_586_importacao_para_o_banco_usa_so_a_inicial(conn, saida):
    from raio_x.db.importar import importar_pasta
    from raio_x.db.migracoes import migrar

    migrar(conn)
    assert importar_pasta(conn, saida, lote=("planilha_kit", "teste.csv")) == 1
    assert conn.execute("SELECT markdown FROM execucao").fetchall() == [
        (TEXTO_INICIAL,)
    ]
    tabelas = conn.execute(
        "SELECT quote_ident(table_name) FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
    ).fetchall()
    tudo = ""
    for (tabela,) in tabelas:
        consulta = f"SELECT row_to_json(t)::text FROM {tabela} t"  # noqa: S608 — nomes do esquema
        tudo += "".join(linha for (linha,) in conn.execute(consulta))
    assert DA_INICIAL in tudo  # controle: a busca enxerga o que o banco guarda
    assert DA_EXTRA not in tudo and FRASE_EXTRA not in tudo
