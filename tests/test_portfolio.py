"""Contrato público do portfólio do workspace, com arquivos reais."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from raio_x.portfolio import (
    ErroImportacao,
    NomeDuplicado,
    OfertaInvalida,
    OfertaNaoEncontrada,
    Portfolio,
    PortfolioCorrompido,
)


def test_primeira_leitura_cria_seed_fluxmind_no_workspace(tmp_path):
    portfolio = Portfolio(tmp_path)
    ofertas = portfolio.listar()

    assert [(o["id"], o["nome"], o["categoria"]) for o in ofertas] == [
        ("automacao-de-processos-n8n", "Automação de processos (n8n)", "Automação"),
        (
            "agentes-de-ia-sob-medida",
            "Agentes de IA sob medida",
            "Inteligência Artificial",
        ),
        ("integracoes-crm-erp", "Integrações CRM/ERP", "Integrações"),
        (
            "producao-de-video-em-motion",
            "Produção de vídeo em motion",
            "Conteúdo & Motion",
        ),
    ]
    assert [o["ordem"] for o in ofertas] == [1, 2, 3, 4]
    assert all(o["ativo"] is True and o["versao_matriz"] == "v1" for o in ofertas)
    assert ofertas[0]["descricao"] == (
        "Orquestra fluxos operacionais, atendimento e rotinas repetitivas em n8n sem trabalho manual"
    )
    assert (
        ofertas[0]["criterio_3"]
        == "Operação possui processos digitais ou formulários de captação online"
    )
    assert ofertas[0]["criterio_7"] == (
        "Operação evidencia volume de atendimentos, pedidos ou integrações entre canais"
    )
    arq = tmp_path / "workspace" / "portfolio.json"
    assert json.loads(arq.read_text(encoding="utf-8")) == {
        "versao_esquema": 1,
        "ofertas": ofertas,
    }


def test_criar_persiste_entre_instancias_e_slug_colidido_recebe_sufixo(tmp_path):
    primeira = Portfolio(tmp_path)
    segunda = Portfolio(tmp_path)

    um = primeira.criar("  Café & Dados  ", "Diagnóstico", "Tem CRM", "Vende online")
    dois = segunda.criar(
        "Cafe Dados", "Consultoria", "Integra canais", "Automatiza vendas"
    )
    tres = primeira.criar("Câfe Dados", "Implantação", "Tem equipe", "Atende em escala")

    assert um == {
        "id": "cafe-dados",
        "nome": "Café & Dados",
        "categoria": "",
        "descricao": "Diagnóstico",
        "criterio_3": "Tem CRM",
        "criterio_7": "Vende online",
        "ativo": True,
        "ordem": 5,
        "versao_matriz": "v1",
    }
    assert dois["id"] == "cafe-dados-2"
    assert tres["id"] == "cafe-dados-3"
    assert Portfolio(tmp_path).listar()[-3:] == [um, dois, tres]


def test_editar_arquivar_e_reativar_preserva_id_e_versiona_apenas_a_matriz(tmp_path):
    portfolio = Portfolio(tmp_path)
    oferta = portfolio.listar()[0]
    id_ = oferta["id"]

    editada = portfolio.atualizar(
        id_, descricao="Nova descrição", categoria="Serviço", ordem=8
    )
    assert editada["versao_matriz"] == "v1"
    assert portfolio.listar()[-1] == editada
    arquivada = portfolio.arquivar(id_)
    assert arquivada == {**editada, "ativo": False}
    assert len(portfolio.listar()) == 3
    assert portfolio.listar(incluir_arquivadas=True)[-1] == arquivada

    reativada = portfolio.atualizar(id_, ativo=True, nome=f"  {oferta['nome']}  ")
    assert reativada == editada
    renomeada = portfolio.atualizar(
        id_, nome="Automação operacional", criterio_3="Já tem CRM"
    )
    assert renomeada["id"] == id_
    assert renomeada["versao_matriz"] == "v2"
    assert portfolio.atualizar(id_, criterio_3="Já tem CRM")["versao_matriz"] == "v2"
    assert (
        portfolio.atualizar(id_, criterio_7="Integra CRM e ERP")["versao_matriz"]
        == "v3"
    )


@pytest.mark.parametrize(
    "conteudo",
    [
        b"{",
        b"\xff",
        b"[]",
        b'{"versao_schema": 2, "ofertas": []}',
        b'{"versao_schema": 1, "ofertas": [{}]}',
    ],
)
def test_json_corrompido_nao_e_sobrescrito(tmp_path, conteudo):
    portfolio = Portfolio(tmp_path)
    arquivo = tmp_path / "workspace" / "portfolio.json"
    arquivo.write_bytes(conteudo)

    with pytest.raises(PortfolioCorrompido):
        portfolio.criar("Nova oferta", "Descrição", "Critério 3", "Critério 7")
    with pytest.raises(PortfolioCorrompido):
        Portfolio(tmp_path).listar()
    assert arquivo.read_bytes() == conteudo


def test_csv_com_bom_mescla_por_nome_reativa_e_nao_remove_ausentes(tmp_path):
    portfolio = Portfolio(tmp_path)
    original = portfolio.listar()
    portfolio.arquivar(original[0]["id"])
    texto = (
        "\ufeffproduto;descricao;criterio_3;criterio_7\r\n"
        'automação de processos / n8n;"Nova; descrição, em português";Tem fluxo;Integra canais\r\n'
        'Nova oferta;"Descrição\r\nem duas linhas";Tem site;Tem equipe\r\n'
        f"{original[1]['nome']};{original[1]['descricao']};"
        f"{original[1]['criterio_3']};{original[1]['criterio_7']}\r\n"
    )

    assert portfolio.importar_csv(texto) == {
        "criadas": 1,
        "atualizadas": 1,
        "inalteradas": 1,
    }
    ofertas = Portfolio(tmp_path).listar()
    assert ofertas[0] == {
        **original[0],
        "nome": "automação de processos / n8n",
        "ativo": True,
        "descricao": "Nova; descrição, em português",
        "criterio_3": "Tem fluxo",
        "criterio_7": "Integra canais",
        "versao_matriz": "v2",
    }
    assert ofertas[1:4] == original[1:]
    assert ofertas[-1] == {
        "id": "nova-oferta",
        "nome": "Nova oferta",
        "descricao": "Descrição\r\nem duas linhas",
        "criterio_3": "Tem site",
        "criterio_7": "Tem equipe",
        "categoria": "",
        "ativo": True,
        "ordem": 5,
        "versao_matriz": "v1",
    }
    assert portfolio.importar_csv(texto) == {
        "criadas": 0,
        "atualizadas": 0,
        "inalteradas": 3,
    }


def test_csv_invalido_reporta_linhas_e_nao_grava_nem_reativa(tmp_path):
    portfolio = Portfolio(tmp_path)
    portfolio.arquivar("integracoes-crm-erp")
    arquivo = tmp_path / "workspace" / "portfolio.json"
    antes = arquivo.read_bytes()
    texto = (
        "nome,descricao,criterio_3,criterio_7,categoria\n"
        "Integrações CRM/ERP,Descrição,Critério 3,Critério 7,Consultoria\n"
        'Oferta,"Descrição\nem duas linhas",Critério 3,Critério 7,\n'
        "OFERTA!,Descrição,Critério 3,Critério 7,\n"
        "Inválida, ,Critério 3,Critério 7,\n"
        "Faltam colunas,Descrição\n"
    )

    with pytest.raises(ErroImportacao) as erro:
        portfolio.importar_csv(texto)
    assert [e["linha"] for e in erro.value.erros] == [5, 6, 7]
    assert all(e["erro"] for e in erro.value.erros)
    assert arquivo.read_bytes() == antes


def test_produtos_ativos_expoe_so_campos_de_analise_na_ordem(tmp_path):
    portfolio = Portfolio(tmp_path)
    originais = portfolio.listar()
    for oferta in originais:
        portfolio.arquivar(oferta["id"])
    assert portfolio.produtos_ativos() == []

    portfolio.criar("Oferta final", "Descrição final", "A", "B", ordem=10)
    portfolio.criar(
        "Oferta inicial", "Descrição inicial", "C", "D", categoria="Serviço", ordem=1
    )
    assert portfolio.produtos_ativos() == [
        {
            "nome": "Oferta inicial",
            "categoria": "Serviço",
            "descricao": "Descrição inicial",
            "criterio_3": "C",
            "criterio_7": "D",
            "versao_matriz": "v1",
        },
        {
            "nome": "Oferta final",
            "categoria": "",
            "descricao": "Descrição final",
            "criterio_3": "A",
            "criterio_7": "B",
            "versao_matriz": "v1",
        },
    ]


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("nome", " "),
        ("descricao", " "),
        ("criterio_3", " "),
        ("criterio_7", " "),
        ("nome", "x" * 121),
        ("categoria", "x" * 2001),
        ("descricao", "x" * 2001),
        ("criterio_3", "x" * 2001),
        ("criterio_7", "x" * 2001),
        ("descricao", "\ud800"),
    ],
)
def test_criacao_e_atualizacao_rejeitam_campos_invalidos(tmp_path, campo, valor):
    portfolio = Portfolio(tmp_path)
    ofertas = portfolio.listar()
    campos = dict(
        nome="Nova", descricao="Descrição", criterio_3="A", criterio_7="B", categoria=""
    )
    campos[campo] = valor
    with pytest.raises(OfertaInvalida, match=campo):
        portfolio.criar(
            campos["nome"],
            campos["descricao"],
            campos["criterio_3"],
            campos["criterio_7"],
            categoria=campos["categoria"],
        )
    with pytest.raises(OfertaInvalida, match=campo):
        portfolio.atualizar(ofertas[0]["id"], **{campo: valor})
    assert portfolio.listar() == ofertas


def test_nome_unico_inclui_arquivadas_e_id_inexistente_da_erro(tmp_path):
    portfolio = Portfolio(tmp_path)
    portfolio.arquivar("integracoes-crm-erp")
    with pytest.raises(NomeDuplicado):
        portfolio.criar("INTEGRAÇÕES — CRM   ERP", "Descrição", "A", "B")
    with pytest.raises(NomeDuplicado):
        portfolio.atualizar("agentes-de-ia-sob-medida", nome="Integrações CRM ERP!")
    with pytest.raises(OfertaNaoEncontrada):
        portfolio.arquivar("inexistente")


def test_limite_de_ofertas_inclui_arquivadas_e_importacao_nao_grava_parcial(tmp_path):
    portfolio = Portfolio(tmp_path)
    portfolio.arquivar("integracoes-crm-erp")
    cabecalho = "nome,descricao,criterio_3,criterio_7\n"
    linhas = "".join(f"Oferta {i},Descrição,A,B\n" for i in range(195))
    assert portfolio.importar_csv(cabecalho + linhas)["criadas"] == 195

    with pytest.raises(ErroImportacao) as erro:
        portfolio.importar_csv(
            cabecalho + "Oferta nova,Descrição,A,B\nOferta extra,Descrição,A,B\n"
        )
    assert [e["linha"] for e in erro.value.erros] == [3]
    assert len(portfolio.listar(incluir_arquivadas=True)) == 199
    portfolio.criar("Última oferta", "Descrição", "A", "B")
    with pytest.raises(OfertaInvalida, match="200"):
        portfolio.criar("Oferta extra", "Descrição", "A", "B")
    assert len(portfolio.listar(incluir_arquivadas=True)) == 200


@pytest.mark.parametrize(
    ("texto", "linha"),
    [
        ("nome,descricao\nOferta,Descrição\n", 1),
        ('nome,descricao,criterio_3,criterio_7\nOferta,"aspas abertas', 2),
        ("é" * 524_289, 1),  # Ultrapassa 1 MB em UTF-8, mas não em caracteres.
    ],
)
def test_csv_rejeita_cabecalho_sintaxe_e_tamanho_invalidos(tmp_path, texto, linha):
    portfolio = Portfolio(tmp_path)
    original = portfolio.listar()
    with pytest.raises(ErroImportacao) as erro:
        portfolio.importar_csv(texto)
    assert [e["linha"] for e in erro.value.erros] == [linha]
    assert portfolio.listar() == original


def test_threads_em_instancias_distintas_nao_perdem_edicoes(tmp_path):
    barreira = Barrier(8, timeout=5)

    def editar(i):
        barreira.wait()
        portfolio = Portfolio(tmp_path)
        for j in range(4):
            portfolio.criar(f"Oferta {i}-{j}", "Descrição", "A", "B")

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(editar, range(8)))

    ofertas = Portfolio(tmp_path).listar()
    assert [o["ordem"] for o in ofertas] == list(range(1, 37))
    assert {o["id"] for o in ofertas[4:]} == {
        f"oferta-{i}-{j}" for i in range(8) for j in range(4)
    }


def test_gravacao_substitui_arquivo_em_vez_de_reescrever_o_original(tmp_path):
    portfolio = Portfolio(tmp_path)
    arquivo = tmp_path / "workspace" / "portfolio.json"
    with arquivo.open(encoding="utf-8") as anterior:
        criada = portfolio.criar("Nova", "Descrição", "A", "B")
        assert len(json.load(anterior)["ofertas"]) == 4

    assert json.loads(arquivo.read_text(encoding="utf-8"))["ofertas"][-1] == criada
    assert list(arquivo.parent.iterdir()) == [arquivo]
