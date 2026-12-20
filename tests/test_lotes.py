import csv
import json
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from raio_x import lotes


@pytest.mark.parametrize(
    ("texto", "codec", "separador", "coluna"),
    [
        ("Nome; DÓMÍNIO ;Link", "utf-8-sig", ";", " DÓMÍNIO "),
        ("Nome,website,Link", "utf-8", ",", "website"),
        ("Nome;SÍTE;Link", "latin-1", ";", "SÍTE"),
    ],
)
def test_le_csv_e_gera_ids_para_leads_com_url(texto, codec, separador, coluna):
    linhas = [
        ("Café", " exemplo.test ", "outro.test"),
        ("Vazio", " ", ""),
        ("Dois", "dois.test", ""),
        ("Três", "tres.test", ""),
        ("Quatro", "quatro.test", ""),
        ("Cinco", "cinco.test", ""),
    ]
    conteudo = "\n".join([texto, *(separador.join(linha) for linha in linhas)]).encode(
        codec
    )

    planilha = lotes.ler_csv_leads(conteudo)

    assert planilha.encoding == codec
    assert planilha.delimitador == separador
    assert planilha.coluna_url == coluna
    assert planilha.colunas == ["Nome", coluna, "Link"]
    assert planilha.ids_gerados is True
    assert planilha.ignoradas == 1
    assert planilha.itens == [
        {"id": "1", "url_bruta": "exemplo.test"},
        {"id": "2", "url_bruta": "dois.test"},
        {"id": "3", "url_bruta": "tres.test"},
        {"id": "4", "url_bruta": "quatro.test"},
        {"id": "5", "url_bruta": "cinco.test"},
    ]
    assert planilha.previa == [
        {"Nome": "Café", coluna: " exemplo.test ", "Link": "outro.test"},
        {"Nome": "Vazio", coluna: " ", "Link": ""},
        {"Nome": "Dois", coluna: "dois.test", "Link": ""},
        {"Nome": "Três", coluna: "tres.test", "Link": ""},
        {"Nome": "Quatro", coluna: "quatro.test", "Link": ""},
    ]


def test_escolhe_coluna_por_prioridade_ou_nome_normalizado():
    csv = "Link,URL, PÁGINA \nlink.test,url.test,pagina.test\n".encode()

    assert lotes.ler_csv_leads(csv).coluna_url == "URL"
    assert lotes.ler_csv_leads(csv, " página ").itens == [
        {"id": "1", "url_bruta": "pagina.test"},
    ]
    for conteudo, escolha, colunas in [
        (csv, "outra", ["Link", "URL", " PÁGINA "]),
        (b"Nome,Origem\nLead,exemplo.test\n", None, ["Nome", "Origem"]),
    ]:
        with pytest.raises(lotes.ErroPlanilha) as exc:
            lotes.ler_csv_leads(conteudo, escolha)
        assert exc.value.colunas == colunas
        assert [erro["linha"] for erro in exc.value.erros] == [1]


@pytest.mark.parametrize("colunas", [["url", "url"], ["URL", "url"]])
def test_rejeita_cabecalho_com_colunas_normalizadas_duplicadas(colunas):
    conteudo = (",".join(colunas) + "\nhttps://a.test,https://b.test\n").encode()

    with pytest.raises(lotes.ErroPlanilha) as exc:
        lotes.ler_csv_leads(conteudo)
    assert exc.value.erros == [
        {"linha": 1, "erro": "Há colunas duplicadas no cabeçalho."}
    ]
    assert exc.value.colunas == colunas


def test_aceita_colunas_vazias_no_fim_do_cabecalho():
    planilha = lotes.ler_csv_leads(b"url,,\nhttps://a.test,,\n")

    assert planilha.colunas == ["url", "", ""]
    assert planilha.coluna_url == "url"
    assert planilha.itens == [{"id": "1", "url_bruta": "https://a.test"}]
    assert planilha.previa[0]["url"] == "https://a.test"


@pytest.mark.parametrize("linhas_lidas, linha_da_falha", [(0, 2), (1, 3)])
def test_converte_erro_de_leitura_em_erro_planilha(
    monkeypatch, linhas_lidas, linha_da_falha
):
    def leitor_com_falha(*args, **kwargs):
        yield ["Nome", "URL"]
        for _ in range(linhas_lidas):
            yield ["Lead", "exemplo.test"]
        raise csv.Error("falha na leitura dos dados")

    monkeypatch.setattr(csv, "reader", leitor_com_falha)

    with pytest.raises(lotes.ErroPlanilha) as exc:
        lotes.ler_csv_leads(b"Nome,URL\nLead,exemplo.test\n")
    assert exc.value.erros == [
        {"linha": linha_da_falha, "erro": "Não foi possível ler a linha do CSV."}
    ]
    assert exc.value.colunas == ["Nome", "URL"]


def test_valida_ids_das_linhas_mantidas_e_reporta_todos_os_erros():
    valida = " ÍD ;URL\nA_-0;exemplo.test\nignorar; \nXYZ;outro.test\n".encode()
    planilha = lotes.ler_csv_leads(valida)
    assert not planilha.ids_gerados
    assert planilha.ignoradas == 1
    assert [item["id"] for item in planilha.itens] == ["A_-0", "XYZ"]

    invalida = (
        b"id,url\nok,um.test\n../fora,dois.test\n,\n,tres.test\nok,quatro.test\n"
        + (b"x" * 65 + b",cinco.test\n com_espaco,seis.test\n")
    )
    with pytest.raises(lotes.ErroPlanilha) as exc:
        lotes.ler_csv_leads(invalida)
    assert exc.value.colunas == ["id", "url"]
    assert [erro["linha"] for erro in exc.value.erros] == [3, 5, 6, 7, 8]


@pytest.mark.parametrize(
    ("conteudo", "mensagem", "colunas"),
    [
        (b"", "cabeçalho", None),
        (b" , \nexemplo.test,\n", "cabeçalho", None),
        (b"Nome,URL\nNome\n\n", "nenhuma URL", ["Nome", "URL"]),
        (b"URL\n" + b" " * (5 * 1024 * 1024), "5 MB", None),
        (b"url\n" + b"x.test\n" * 1001, "1000 URLs", ["url"]),
    ],
)
def test_rejeita_planilha_inutilizavel_sem_importacao_parcial(
    conteudo, mensagem, colunas
):
    with pytest.raises(lotes.ErroPlanilha) as exc:
        lotes.ler_csv_leads(conteudo)
    assert mensagem in exc.value.erros[0]["erro"]
    assert exc.value.colunas == colunas


def test_aceita_limites_inclusivos_e_linhas_sem_url():
    cabecalho = b"Nome,URL\n"
    linhas = b"Lead,x.test\n" * 1000
    linha_sem_url = b" " * (5 * 1024 * 1024 - len(cabecalho + linhas))
    planilha = lotes.ler_csv_leads(cabecalho + linhas + linha_sem_url)

    assert len(planilha.itens) == 1000
    assert planilha.ignoradas == 1


def test_registra_lote_e_reabre_historico(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saida = tmp_path / "saida"
    historico = lotes.HistoricoLotes(saida.relative_to(tmp_path))
    assert historico.listar() == []
    assert historico.ativo() is None
    assert historico.obter("inexistente") is None

    lote = historico.registrar(r"C:\planilhas\leads.csv", 3, 1, "URL")
    lote_id = lote["lote_id"]
    assert re.fullmatch(r"L[0-9]{14}[0-9a-f]{4}", lote_id)
    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", lote["criado_em"]
    )
    assert lote == {
        "lote_id": lote_id,
        "criado_em": lote["criado_em"],
        "arquivo_original": "leads.csv",
        "total_urls": 3,
        "ignoradas": 1,
        "coluna_url": "URL",
        "estado": "na_fila",
        "terminado_em": None,
        "erro": None,
        "tarefa_id": None,
        "pasta": f"lotes/{lote_id}",
        "ativo": False,
    }
    reaberto = lotes.HistoricoLotes(saida)
    assert reaberto.listar() == [lote]
    assert reaberto.obter(lote_id) == lote
    assert reaberto.ativo() is None
    assert reaberto.pasta(lote_id) == saida / "lotes" / lote_id
    assert reaberto.pasta(lote_id).is_dir()
    with pytest.raises(lotes.LoteNaoEncontrado):
        reaberto.pasta("inexistente")
    indice = json.loads((saida / "lotes" / "historico.json").read_text())
    assert indice["ativo"] is None
    assert [registro["lote_id"] for registro in indice["lotes"]] == [lote_id]


def test_ciclo_de_vida_e_troca_do_lote_ativo(tmp_path):
    historico = lotes.HistoricoLotes(tmp_path)
    a, b, c = [
        historico.registrar("/upload/leads.csv", 1, 0, "url")["lote_id"]
        for _ in range(3)
    ]
    rodando = historico.atualizar(a, estado="rodando", tarefa_id="t1")
    assert (rodando["estado"], rodando["tarefa_id"]) == ("rodando", "t1")
    with pytest.raises(ValueError):
        historico.atualizar(a, estado="falhou", pasta="outro")
    assert historico.obter(a) == rodando
    with pytest.raises(lotes.LoteNaoAtivavel):
        historico.ativar(b)
    with pytest.raises(lotes.LoteNaoEncontrado):
        historico.ativar("inexistente")
    with pytest.raises(lotes.LoteNaoEncontrado):
        historico.atualizar("inexistente", estado="rodando")

    concluido = historico.concluir(a)
    assert concluido["estado"] == "concluido"
    assert concluido["ativo"] is True
    assert concluido["arquivo_original"] == "leads.csv"
    assert historico.ativo() == concluido
    falho = historico.falhar(b, "Falha na leitura.")
    assert (falho["estado"], falho["erro"], falho["ativo"]) == (
        "falhou",
        "Falha na leitura.",
        False,
    )
    for lote in (concluido, falho):
        assert re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", lote["terminado_em"]
        )
    assert historico.ativo() == concluido

    assert historico.concluir(c)["ativo"] is True
    reaberto = lotes.HistoricoLotes(tmp_path)
    ativo = reaberto.ativo()
    assert ativo is not None and ativo["lote_id"] == c
    assert reaberto.ativar(a) == concluido
    registros = reaberto.listar()
    assert [lote["lote_id"] for lote in registros if lote["ativo"]] == [a]
    chaves = [(lote["criado_em"], lote["lote_id"]) for lote in registros]
    assert all(
        anterior > seguinte
        for anterior, seguinte in zip(chaves, chaves[1:], strict=False)
    )


@pytest.mark.parametrize(
    "conteudo",
    [
        b"{",
        b"\xff",
        b"[]",
        b'{"lotes": []}',
        b'{"ativo": null, "lotes": {}}',
        b'{"ativo": "inexistente", "lotes": []}',
        b'{"ativo": null, "lotes": [{}]}',
    ],
)
def test_historico_corrompido_nao_e_sobrescrito(tmp_path, conteudo):
    arquivo = tmp_path / "lotes" / "historico.json"
    arquivo.parent.mkdir()
    arquivo.write_bytes(conteudo)
    historico = lotes.HistoricoLotes(tmp_path)

    with pytest.raises(lotes.HistoricoCorrompido):
        historico.listar()
    with pytest.raises(lotes.HistoricoCorrompido):
        historico.registrar("leads.csv", 1, 0, "url")
    assert arquivo.read_bytes() == conteudo
    assert list(arquivo.parent.iterdir()) == [arquivo]


def test_substitui_indice_sem_alterar_versao_aberta_por_leitor(tmp_path):
    historico = lotes.HistoricoLotes(tmp_path)
    lote = historico.registrar("leads.csv", 1, 0, "url")
    arquivo = tmp_path / "lotes" / "historico.json"
    with arquivo.open(encoding="utf-8") as versao_anterior:
        historico.concluir(lote["lote_id"])
        assert json.load(versao_anterior)["ativo"] is None
        assert json.loads(arquivo.read_text())["ativo"] == lote["lote_id"]


def test_registros_em_threads_nao_perdem_lotes(tmp_path):
    partida = Barrier(8)

    def registrar(numero):
        historico = lotes.HistoricoLotes(tmp_path)
        partida.wait(timeout=5)
        return historico.registrar(f"{numero}.csv", 1, 0, "url")

    with ThreadPoolExecutor(max_workers=8) as pool:
        registrados = list(pool.map(registrar, range(8)))

    historico = lotes.HistoricoLotes(tmp_path)
    assert len({lote["lote_id"] for lote in registrados}) == 8
    assert {lote["lote_id"]: lote for lote in historico.listar()} == {
        lote["lote_id"]: lote for lote in registrados
    }
    assert all(historico.pasta(lote["lote_id"]).is_dir() for lote in registrados)


def test_desfazer_conclusao_devolve_o_lote_e_o_ponteiro_ao_que_eram(tmp_path):
    historico = lotes.HistoricoLotes(tmp_path)
    a, b = (historico.registrar("leads.csv", 1, 0, "url")["lote_id"] for _ in range(2))
    historico.concluir(a)
    historico.concluir(b)
    desfeito = historico.desfazer_conclusao(b, a)
    assert desfeito["estado"] == "rodando" and desfeito["terminado_em"] is None
    assert desfeito["ativo"] is False
    ativo = historico.ativo()
    assert ativo is not None and ativo["lote_id"] == a
    historico.concluir(b)
    historico.desfazer_conclusao(b, None)  # sem ativo antes da conclusão
    assert historico.ativo() is None


def test_desfazer_conclusao_nao_tira_o_ponteiro_que_outro_lote_tomou(tmp_path):
    historico = lotes.HistoricoLotes(tmp_path)
    a, b = (historico.registrar("leads.csv", 1, 0, "url")["lote_id"] for _ in range(2))
    historico.concluir(a)
    historico.concluir(b)
    historico.ativar(a)  # alguém ativou outro lote depois da conclusão de `b`
    historico.desfazer_conclusao(b, None)
    ativo = historico.ativo()
    assert ativo is not None and ativo["lote_id"] == a
    assert historico.obter(b)["estado"] == "rodando"  # type: ignore[index]


def test_lote_que_falhou_nunca_fica_como_o_ativo(tmp_path):
    historico = lotes.HistoricoLotes(tmp_path)
    a = historico.registrar("leads.csv", 1, 0, "url")["lote_id"]
    historico.concluir(a)
    falho = historico.falhar(a, "Falha depois de concluir.")
    assert falho["estado"] == "falhou" and falho["ativo"] is False
    assert historico.ativo() is None


def test_desfazer_conclusao_nao_move_o_ponteiro_quando_o_anterior_e_o_proprio_lote(
    tmp_path,
):
    """Duas instâncias concluindo o mesmo lote: o `anterior` de uma delas já é o lote."""
    historico = lotes.HistoricoLotes(tmp_path)
    a, b = (historico.registrar("leads.csv", 1, 0, "url")["lote_id"] for _ in range(2))
    historico.concluir(a)
    historico.concluir(b)  # a primeira instância moveu o ponteiro de `a` para `b`
    historico.desfazer_conclusao(b, b)  # a segunda viu `b` como o ativo de antes
    ativo = historico.ativo()
    assert (
        ativo is not None and ativo["lote_id"] == b
    )  # fica para o desfazer de quem sabe o anterior
    historico.desfazer_conclusao(b, a)
    ativo = historico.ativo()
    assert ativo is not None and ativo["lote_id"] == a


def test_concluir_de_lote_ja_concluido_nao_move_o_ponteiro_nem_o_horario(tmp_path):
    """Duas instâncias concluindo o mesmo lote: a segunda não toma o ponteiro de volta."""
    historico = lotes.HistoricoLotes(tmp_path)
    a, b = (historico.registrar("leads.csv", 1, 0, "url")["lote_id"] for _ in range(2))
    historico.concluir(a)
    primeira = historico.concluir(b)
    historico.ativar(a)  # escolha manual depois da conclusão de `b`
    segunda = lotes.HistoricoLotes(tmp_path)
    repetida = segunda.concluir(b)
    ativo = historico.ativo()
    assert ativo is not None and ativo["lote_id"] == a
    assert repetida["estado"] == "concluido" and repetida["ativo"] is False
    assert repetida["terminado_em"] == primeira["terminado_em"]
    assert (
        segunda.ativo_encontrado == a
    )  # o que a segunda chamada viu, na mesma escrita


def test_concluir_guarda_o_ativo_que_encontrou_para_o_desfazer(tmp_path):
    historico = lotes.HistoricoLotes(tmp_path)
    a, b = (historico.registrar("leads.csv", 1, 0, "url")["lote_id"] for _ in range(2))
    historico.concluir(a)
    assert historico.ativo_encontrado is None
    historico.concluir(b)
    assert historico.ativo_encontrado == a
    historico.desfazer_conclusao(b, historico.ativo_encontrado)
    ativo = historico.ativo()
    assert ativo is not None and ativo["lote_id"] == a
