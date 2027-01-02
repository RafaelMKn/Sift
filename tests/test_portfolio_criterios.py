"""Critérios por oferta: de 1 a 10, na API, na planilha e no `portfolio.json` (#585)."""

import json
from functools import partial

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.analise import analisar, carregar_produtos  # noqa: E402
from raio_x.pipeline import analisar_pasta  # noqa: E402
from raio_x.portfolio import OfertaInvalida, Portfolio, PortfolioCorrompido  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402

from test_analise import ClienteFalso, fit_llm, resposta_llm  # noqa: E402
from test_web import preparar_saida  # noqa: E402

LIMITE = "A oferta precisa de 1 a 10 critérios."
SEM_CRITERIO = "Informe ao menos um critério (criterio_1 a criterio_10)."
OS_DOIS = "Informe criterios ou criterio_3 e criterio_7, não os dois."
PAR_INCOMPLETO = "Informe criterios, ou criterio_3 e criterio_7 juntos."


def lista(quantos):
    return [f"Critério sintético {n}" for n in range(1, quantos + 1)]


def nova(**campos):
    return {"nome": "Revisão de contratos", "descricao": "Revisa contratos", **campos}


@pytest.fixture
def cliente(tmp_path):
    return TestClient(criar_app(saida=tmp_path, dist=tmp_path / "sem-front"))


def arquivo(saida):
    return saida / "workspace" / "portfolio.json"


def gravado(saida, id_="revisao-de-contratos"):
    ofertas = json.loads(arquivo(saida).read_text(encoding="utf-8"))["ofertas"]
    return next(oferta for oferta in ofertas if oferta["id"] == id_)


def criar(cliente, criterios):
    resposta = cliente.post("/api/portfolio", json=nova(criterios=criterios))
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


# ---------------------------------------------------------------- criação pela API
@pytest.mark.parametrize("quantos", [1, 2, 10])
def test_api_aceita_de_1_a_10_criterios(cliente, tmp_path, quantos):
    oferta = criar(cliente, lista(quantos))

    assert oferta["criterios"] == lista(quantos)
    assert oferta["criterio_3"] == "Critério sintético 1"
    assert oferta["criterio_7"] == (lista(quantos)[1] if quantos > 1 else "")
    salvo = gravado(tmp_path)
    assert salvo["criterios"] == lista(quantos)
    assert not {"criterio_3", "criterio_7"} & salvo.keys()


@pytest.mark.parametrize(
    "criterios,detalhe",
    [
        ([], LIMITE),
        (lista(11), LIMITE),
        ([""], "critério 1 é obrigatório."),
        (["Usa planilha", "   "], "critério 2 é obrigatório."),
        (
            ["Usa planilha", "  USA   planilha "],
            "Critérios repetidos: critério 1 e critério 2 são iguais: 'USA   planilha'.",
        ),
        (
            ["a", "b", "A"],
            "Critérios repetidos: critério 1 e critério 3 são iguais: 'A'.",
        ),
        (
            ["x" * 61, "X" * 61],
            f"Critérios repetidos: critério 1 e critério 2 são iguais: '{'X' * 60}…'.",
        ),
        (["x" * 2001], "critério 1 deve ter no máximo 2000 caracteres."),
    ],
)
def test_api_recusa_lista_fora_das_regras_sem_gravar(
    cliente, tmp_path, criterios, detalhe
):
    antes = cliente.get("/api/portfolio").json()

    resposta = cliente.post("/api/portfolio", json=nova(criterios=criterios))

    assert (resposta.status_code, resposta.json()) == (422, {"detail": detalhe})
    assert cliente.get("/api/portfolio").json() == antes


def test_api_aceita_criterio_de_2000_caracteres_e_tira_espacos_das_pontas(cliente):
    oferta = criar(cliente, [f"  {'x' * 2000}  ", "  Tem equipe  "])

    assert oferta["criterios"] == ["x" * 2000, "Tem equipe"]


@pytest.mark.parametrize(
    "criterios",
    [
        ["Nota > 4", "Nota < 4"],
        ["Faz entrega.", "Faz entrega?"],
        ["Tem experiência", "Tem experiencia"],
    ],
    ids=["sinal", "pontuacao", "acento"],
)
def test_api_aceita_criterios_que_so_diferem_num_sinal(cliente, tmp_path, criterios):
    oferta = criar(cliente, criterios)

    assert oferta["criterios"] == criterios
    assert [oferta["criterio_3"], oferta["criterio_7"]] == criterios
    assert gravado(tmp_path)["criterios"] == criterios


@pytest.mark.parametrize(
    "criterios", [[1], [None], [["a"]], "Usa planilha", None, {"a": "b"}]
)
def test_api_recusa_criterios_que_nao_sao_lista_de_texto(cliente, criterios):
    resposta = cliente.post("/api/portfolio", json=nova(criterios=criterios))

    assert resposta.status_code == 422
    assert "criterios" in resposta.json()["detail"][0]["loc"]


def test_api_recusa_texto_que_nao_e_utf8(cliente):
    corpo = b'{"nome": "n", "descricao": "d", "criterios": ["\\ud800"]}'
    antes = cliente.get("/api/portfolio").json()

    resposta = cliente.post(
        "/api/portfolio", content=corpo, headers={"content-type": "application/json"}
    )

    assert resposta.status_code == 422
    assert cliente.get("/api/portfolio").json() == antes


def test_api_ainda_cria_oferta_com_o_par_antigo(cliente, tmp_path):
    resposta = cliente.post(
        "/api/portfolio", json=nova(criterio_3="Há contratos", criterio_7="Há revisão")
    )

    assert resposta.status_code == 201
    assert resposta.json()["criterios"] == ["Há contratos", "Há revisão"]
    assert resposta.json()["criterio_3"] == "Há contratos"
    assert resposta.json()["criterio_7"] == "Há revisão"
    assert gravado(tmp_path)["criterios"] == ["Há contratos", "Há revisão"]


@pytest.mark.parametrize(
    "campos,detalhe",
    [
        ({"criterios": ["a"], "criterio_3": "b", "criterio_7": "c"}, OS_DOIS),
        ({"criterios": ["a"], "criterio_3": "b"}, OS_DOIS),
        ({"criterios": ["a"], "criterio_7": "c"}, OS_DOIS),
        ({}, PAR_INCOMPLETO),
        ({"criterio_3": "b"}, PAR_INCOMPLETO),
        ({"criterio_7": "c"}, PAR_INCOMPLETO),
        ({"criterio_3": " ", "criterio_7": "c"}, "criterio_3 é obrigatório."),
        ({"criterio_3": "b", "criterio_7": ""}, "criterio_7 é obrigatório."),
        (
            {"criterio_3": "Mesmo texto", "criterio_7": "  mesmo   TEXTO "},
            "Critérios repetidos: criterio_3 e criterio_7 são iguais: 'mesmo   TEXTO'.",
        ),
    ],
)
def test_api_recusa_combinacao_invalida_na_criacao(cliente, campos, detalhe):
    resposta = cliente.post("/api/portfolio", json=nova(**campos))

    assert (resposta.status_code, resposta.json()) == (422, {"detail": detalhe})


def test_portfolio_em_processo_segue_as_mesmas_regras(tmp_path):
    portfolio = Portfolio(tmp_path)

    assert portfolio.criar("Um", "d", "a", "b")["criterios"] == ["a", "b"]
    assert portfolio.criar("Dois", "d", criterios=["c"])["criterios"] == ["c"]
    with pytest.raises(OfertaInvalida, match="não os dois"):
        portfolio.criar("Três", "d", "a", "b", criterios=["c"])
    with pytest.raises(OfertaInvalida, match="critério 1 deve ser texto"):
        portfolio.criar("Três", "d", criterios=[1])
    with pytest.raises(OfertaInvalida, match="criterios deve ser uma lista"):
        portfolio.criar("Três", "d", criterios="abc")


# ---------------------------------------------------------------- edição pela API
def editar(cliente, id_, **campos):
    return cliente.put(f"/api/portfolio/{id_}", json=campos)


@pytest.mark.parametrize(
    "quantos,campos,esperado",
    [
        (5, {"criterio_7": "Novo"}, [1, "Novo", 3, 4, 5]),
        (5, {"criterio_3": "Novo"}, ["Novo", 2, 3, 4, 5]),
        (5, {"criterio_3": "Um", "criterio_7": "Dois"}, ["Um", "Dois", 3, 4, 5]),
        (1, {"criterio_7": "Novo"}, [1, "Novo"]),
        (1, {"criterio_3": "Novo"}, ["Novo"]),
        (1, {"criterio_3": "Um", "criterio_7": "Dois"}, ["Um", "Dois"]),
        (5, {"criterios": ["Só este"]}, ["Só este"]),
    ],
)
def test_api_edita_a_lista_ou_os_dois_primeiros(cliente, quantos, campos, esperado):
    oferta = criar(cliente, lista(quantos))
    esperado = [
        f"Critério sintético {item}" if isinstance(item, int) else item
        for item in esperado
    ]

    resposta = editar(cliente, oferta["id"], **campos)

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["criterios"] == esperado
    assert resposta.json()["criterio_3"] == esperado[0]
    assert resposta.json()["criterio_7"] == (esperado[1] if len(esperado) > 1 else "")


@pytest.mark.parametrize(
    "campos,detalhe",
    [
        ({"criterios": ["a"], "criterio_3": "b"}, OS_DOIS),
        ({"criterios": ["a"], "criterio_7": "b"}, OS_DOIS),
        ({"criterios": []}, LIMITE),
        ({"criterios": lista(11)}, LIMITE),
        ({"criterio_7": ""}, "criterio_7 é obrigatório."),
        ({"criterio_3": "x" * 2001}, "criterio_3 deve ter no máximo 2000 caracteres."),
        (
            {"criterio_7": "critério sintético 3"},
            "Critérios repetidos: critério 2 e critério 3 são iguais: "
            "'Critério sintético 3'.",
        ),
    ],
)
def test_api_recusa_edicao_invalida_sem_gravar(cliente, tmp_path, campos, detalhe):
    oferta = criar(cliente, lista(3))
    antes = arquivo(tmp_path).read_bytes()

    resposta = editar(cliente, oferta["id"], **campos)

    assert (resposta.status_code, resposta.json()) == (422, {"detail": detalhe})
    assert arquivo(tmp_path).read_bytes() == antes


@pytest.mark.parametrize(
    "campos,sobe",
    [
        ({"criterios": ["Usa planilha", "Tem equipe", "Vende online"]}, True),
        ({"criterios": ["Usa planilha"]}, True),
        ({"criterios": ["Usa planilha", "Vende online"]}, True),
        ({"criterios": ["Tem equipe", "Usa planilha"]}, True),
        ({"criterio_3": "Vende online"}, True),
        ({"criterio_7": "Vende online"}, True),
        ({"nome": "Outro nome"}, True),
        ({"criterios": ["  Usa planilha ", "Tem equipe"]}, False),
        ({"criterio_3": "Usa planilha", "criterio_7": "Tem equipe"}, False),
        ({"descricao": "Outra descrição"}, False),
        ({"categoria": "Outra"}, False),
        ({"ordem": 99}, False),
    ],
)
def test_versao_da_matriz_sobe_so_quando_muda_nome_ou_lista(cliente, campos, sobe):
    oferta = criar(cliente, ["Usa planilha", "Tem equipe"])

    resposta = editar(cliente, oferta["id"], **campos)

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["versao_matriz"] == ("v2" if sobe else "v1")


# ---------------------------------------------------------------- respostas
def test_todas_as_respostas_trazem_a_lista_e_o_par_antigo(cliente):
    oferta = criar(cliente, ["Só um critério"])
    esperado = {
        "criterios": ["Só um critério"],
        "criterio_3": "Só um critério",
        "criterio_7": "",
    }

    def achar(ofertas):
        return next(o for o in ofertas if o["nome"] == oferta["nome"])

    respostas = [
        oferta,
        achar(cliente.get("/api/portfolio").json()),
        achar(cliente.get("/api/produtos").json()),
        achar(cliente.get("/api/fit").json()["produtos"]),
        editar(cliente, oferta["id"], categoria="Nova").json(),
        cliente.delete(f"/api/portfolio/{oferta['id']}").json(),
    ]

    for resposta in respostas:
        assert {campo: resposta[campo] for campo in esperado} == esperado


def test_analise_recebe_a_lista_e_o_par_da_ponte(tmp_path):
    portfolio = Portfolio(tmp_path)
    portfolio.criar("Um", "d", criterios=["só este"])
    portfolio.criar("Dez", "d", criterios=lista(10))

    produtos = {p["nome"]: p for p in portfolio.produtos_ativos()}

    assert produtos["Um"]["criterios"] == ["só este"]
    assert (produtos["Um"]["criterio_3"], produtos["Um"]["criterio_7"]) == (
        "só este",
        "só este",
    )
    assert produtos["Dez"]["criterios"] == lista(10)
    assert produtos["Dez"]["criterio_7"] == "Critério sintético 2"


def test_portfolio_padrao_entrega_a_lista_e_o_par(tmp_path):
    for produto in [*carregar_produtos(), *Portfolio(tmp_path).produtos_ativos()]:
        assert len(produto["criterios"]) == 2
        assert [produto["criterio_3"], produto["criterio_7"]] == produto["criterios"]


def test_analise_da_fila_funciona_com_ofertas_de_1_2_e_10_criterios(tmp_path):
    saida = preparar_saida(tmp_path)
    portfolio = Portfolio(saida)
    for oferta in portfolio.listar():
        portfolio.arquivar(oferta["id"])
    nomes = [f"Oferta com {quantos}" for quantos in (1, 2, 10)]
    for nome, quantos in zip(nomes, (1, 2, 10), strict=True):
        portfolio.criar(nome, "Descrição sintética", criterios=lista(quantos))
    trecho = "Frete grátis acima de R$ 199."
    ia = ClienteFalso(
        resposta_llm(fits=[fit_llm(n, "pontuado", 7, [trecho]) for n in nomes])
    )

    registros = analisar_pasta(saida, analisar_fn=partial(analisar, cliente=ia))

    contexto = ia.chamadas[0][1].split("Contexto (gerado pelo sistema):\n", 1)[1]
    um, dois = "Critério sintético 1", "Critério sintético 2"
    assert json.JSONDecoder().raw_decode(contexto)[0]["produtos"] == [
        {"nome": nomes[0], "criterio_3": um, "criterio_7": um},
        {"nome": nomes[1], "criterio_3": um, "criterio_7": dois},
        {"nome": nomes[2], "criterio_3": um, "criterio_7": dois},
    ]
    analisados = [r for r in registros if r["analise"]]
    assert analisados
    for registro in analisados:
        assert registro["analise"]["erro"] is None
        assert [(f["produto"], f["nota"]) for f in registro["fit"]] == [
            (nome, 7) for nome in nomes
        ]


# ---------------------------------------------------------------- versão 1 do arquivo
def oferta_v1(id_, criterio_3, criterio_7, **campos):
    return {
        "id": id_,
        "nome": id_.title(),
        "categoria": "",
        "descricao": "Oferta sintética",
        "criterio_3": criterio_3,
        "criterio_7": criterio_7,
        "ativo": True,
        "ordem": 1,
        "versao_matriz": "v3",
        **campos,
    }


def escrever(saida, dados):
    arquivo(saida).parent.mkdir(parents=True, exist_ok=True)
    arquivo(saida).write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize(
    "versao",
    [
        {"versao_esquema": 1},
        {"versao_schema": 1},
        {"versao_esquema": 1, "versao_schema": 1},
    ],
)
def test_versao_1_abre_sem_mudar_um_byte_e_a_proxima_gravacao_sai_na_2(
    cliente, tmp_path, versao
):
    ofertas = [
        oferta_v1("diferentes", " Tem loja ", "Vende online"),
        oferta_v1("iguais", "Tem loja", "Tem loja", ordem=2, ativo=False),
        oferta_v1("so-a-grafia", "Tem  loja", "tem LOJA", ordem=3),
        oferta_v1("so-um-sinal", "Nota > 4", "Nota < 4", ordem=4),
    ]
    escrever(tmp_path, {**versao, "ofertas": ofertas})
    antes = arquivo(tmp_path).read_bytes()

    lidas = cliente.get("/api/portfolio?incluir_arquivadas=true").json()
    cliente.get("/api/produtos")

    assert arquivo(tmp_path).read_bytes() == antes
    assert [(o["id"], o["criterios"]) for o in lidas] == [
        ("diferentes", ["Tem loja", "Vende online"]),
        ("iguais", ["Tem loja"]),
        ("so-a-grafia", ["Tem  loja"]),
        ("so-um-sinal", ["Nota > 4", "Nota < 4"]),
    ]
    assert [(o["ordem"], o["ativo"], o["versao_matriz"]) for o in lidas] == [
        (1, True, "v3"),
        (2, False, "v3"),
        (3, True, "v3"),
        (4, True, "v3"),
    ]

    editar(cliente, "diferentes", categoria="Nova")

    dados = json.loads(arquivo(tmp_path).read_text(encoding="utf-8"))
    assert set(dados) == {"versao_esquema", "ofertas"}
    assert dados["versao_esquema"] == 2
    for antiga, atual in zip(ofertas, dados["ofertas"], strict=True):
        assert not {"criterio_3", "criterio_7"} & atual.keys()
        assert (atual["id"], atual["versao_matriz"]) == (antiga["id"], "v3")


@pytest.mark.parametrize(
    "defeito",
    [
        {"criterios": None},
        {"criterios": []},
        {"criterios": lista(11)},
        {"criterios": ["a", "A"]},
        {"criterios": [""]},
        {"criterios": "a"},
    ],
)
def test_arquivo_da_versao_2_fora_das_regras_e_recusado_sem_mudar(tmp_path, defeito):
    oferta = oferta_v1("quebrada", "a", "b")
    del oferta["criterio_3"], oferta["criterio_7"]
    escrever(tmp_path, {"versao_esquema": 2, "ofertas": [{**oferta, **defeito}]})
    antes = arquivo(tmp_path).read_bytes()

    with pytest.raises(PortfolioCorrompido):
        Portfolio(tmp_path)

    assert arquivo(tmp_path).read_bytes() == antes


@pytest.mark.parametrize("falta", ["criterio_3", "criterio_7"])
def test_versao_1_sem_um_dos_textos_continua_corrompida(tmp_path, falta):
    oferta = oferta_v1("quebrada", "a", "b")
    del oferta[falta]
    escrever(tmp_path, {"versao_esquema": 1, "ofertas": [oferta]})

    with pytest.raises(PortfolioCorrompido):
        Portfolio(tmp_path)


# ---------------------------------------------------------------- planilha
def importar(cliente, texto):
    return cliente.post(
        "/api/portfolio/importar-csv",
        content=texto.encode("utf-8"),
        headers={"content-type": "text/csv"},
    )


def por_nome(cliente, nome):
    ofertas = cliente.get("/api/portfolio").json()
    return next(oferta for oferta in ofertas if oferta["nome"] == nome)


def test_planilha_antiga_importa_como_antes(cliente):
    resposta = importar(
        cliente,
        "nome,categoria,descricao,criterio_3,criterio_7\n"
        "Antiga,Cat,Descrição,Há contratos,Há revisão\n",
    )

    assert resposta.json() == {"criadas": 1, "atualizadas": 0, "inalteradas": 0}
    assert por_nome(cliente, "Antiga")["criterios"] == ["Há contratos", "Há revisão"]


@pytest.mark.parametrize("separador", [",", ";"])
def test_planilha_com_10_colunas_fora_de_ordem_entra_na_ordem_do_numero(
    cliente, separador
):
    ordem = [10, 3, 1, 7, 2, 9, 4, 8, 6, 5]
    cabecalho = ["produto", "descricao", *(f"criterio_{n}" for n in ordem)]
    linha = ["Dez", "Descrição", *(f"texto {n}" for n in ordem)]

    resposta = importar(
        cliente, f"{separador.join(cabecalho)}\n{separador.join(linha)}\n"
    )

    assert resposta.status_code == 200, resposta.text
    assert por_nome(cliente, "Dez")["criterios"] == [f"texto {n}" for n in range(1, 11)]


def test_planilha_pula_celula_vazia_e_ignora_outras_colunas(cliente):
    resposta = importar(
        cliente,
        "nome,descricao,criterio_1,criterio_2,criterio_3,observacao,meu_criterio\n"
        "Furos,Descrição,primeiro,   ,terceiro,ignorado,ignorado\n",
    )

    assert resposta.status_code == 200, resposta.text
    assert por_nome(cliente, "Furos")["criterios"] == ["primeiro", "terceiro"]


def test_planilha_substitui_a_lista_inteira_da_oferta_existente(cliente):
    oferta = criar(cliente, lista(5))

    resposta = importar(
        cliente, f"nome,descricao,criterio_2\n{oferta['nome']},Nova,único\n"
    )

    assert resposta.json() == {"criadas": 0, "atualizadas": 1, "inalteradas": 0}
    atual = por_nome(cliente, oferta["nome"])
    assert (atual["criterios"], atual["versao_matriz"]) == (["único"], "v2")


def coluna_recusada(nome):
    texto = f"Coluna '{nome}' não reconhecida. Use de criterio_1 a criterio_10."
    return {"detail": {"erros": [{"linha": 1, "erro": texto}]}}


@pytest.mark.parametrize(
    "coluna",
    [
        "criterio_11",
        "criterio_0",
        "criterio_03",
        "Criterio_3",
        "critério_3",
        "criterio 3",
        "criterio3",
        "criterios",
        "Critério 3",
        "criterio_100",
        "criterio_l",
        "criterio_obs",
    ],
)
def test_planilha_com_coluna_de_criterio_de_nome_errado_recusa_o_arquivo(
    cliente, tmp_path, coluna
):
    oferta = criar(cliente, ["Primeiro", "Segundo"])
    antes = cliente.get("/api/portfolio").json()
    bytes_antes = arquivo(tmp_path).read_bytes()

    resposta = importar(
        cliente, f"nome,descricao,criterio_7,{coluna}\n{oferta['nome']},Nova,a,b\n"
    )

    assert resposta.status_code == 422
    assert resposta.json() == coluna_recusada(coluna)
    assert arquivo(tmp_path).read_bytes() == bytes_antes
    assert cliente.get("/api/portfolio").json() == antes


def test_recusa_da_coluna_cita_so_o_comeco_do_nome(cliente):
    coluna = "criterio_" + "x" * 100

    resposta = importar(
        cliente, f"nome,descricao,criterio_1,{coluna}\nNova,Descrição,a,b\n"
    )

    assert resposta.json() == coluna_recusada("criterio_" + "x" * 51 + "…")


def test_planilha_com_ponto_e_virgula_que_comeca_por_criterio_1_importa(cliente):
    # Lida com vírgula, a linha de cabeçalho inteira seria uma coluna só.
    resposta = importar(
        cliente, "criterio_1;nome;descricao\nPrimeiro;Invertida;Descrição\n"
    )

    assert resposta.status_code == 200, resposta.text
    assert por_nome(cliente, "Invertida")["criterios"] == ["Primeiro"]


@pytest.mark.parametrize(
    "cabecalho,erro",
    [
        ("nome,descricao,categoria", "criterio_1 a criterio_10"),
        ("nome,criterio_1", "criterio_1 a criterio_10"),
        ("descricao,criterio_1", "criterio_1 a criterio_10"),
        ("nome,descricao,criterio_11", "Colunas obrigatórias"),
        ("nome,descricao,Critério 3", "Colunas obrigatórias"),
        ("nome;descricao;criterio3", "Colunas obrigatórias"),
        ("nome,descricao,criterio_1,criterio_1", "colunas duplicadas"),
    ],
)
def test_planilha_sem_as_colunas_certas_e_recusada(cliente, cabecalho, erro):
    resposta = importar(cliente, f"{cabecalho}\na,b,c,d\n")

    assert resposta.status_code == 422
    assert erro in resposta.json()["detail"]["erros"][0]["erro"]


def test_recusa_no_meio_da_planilha_nao_grava_nada(cliente, tmp_path):
    cliente.get("/api/portfolio")
    antes = arquivo(tmp_path).read_bytes()

    resposta = importar(
        cliente,
        "nome,descricao,criterio_1,criterio_2\n"
        "Boa,Descrição,a,b\n"
        "Sem nada,Descrição,, \n"
        "Repetida,Descrição,Mesmo,mesmo\n"
        f"Longa,Descrição,a,{'x' * 2001}\n"
        "Outra boa,Descrição,,b\n",
    )

    assert resposta.status_code == 422
    assert resposta.json()["detail"]["erros"] == [
        {"linha": 3, "erro": SEM_CRITERIO},
        {
            "linha": 4,
            "erro": "Critérios repetidos: criterio_1 e criterio_2 são iguais: 'mesmo'.",
        },
        {"linha": 5, "erro": "criterio_2 deve ter no máximo 2000 caracteres."},
    ]
    assert arquivo(tmp_path).read_bytes() == antes


def test_planilha_aceita_criterios_que_so_diferem_num_sinal(cliente):
    resposta = importar(
        cliente,
        "nome,descricao,criterio_1,criterio_2\nSinais,Descrição,Nota > 4,Nota < 4\n",
    )

    assert resposta.json() == {"criadas": 1, "atualizadas": 0, "inalteradas": 0}
    assert por_nome(cliente, "Sinais")["criterios"] == ["Nota > 4", "Nota < 4"]
