"""Heuristica versionada e PriorityScheduler: ordem determinística e calibrável (#196)."""

import copy
import itertools
import math
from typing import Any

import pytest
from orquestracao_sinteticas import (
    CAPACIDADES,
    DADOS_DA_HEURISTICA,
    MANIFESTO_AGREGADOR,
    MANIFESTO_RFB,
    MANIFESTO_SITE,
    OUTRO_SITE,
    SITE,
    heuristica,
)

from raio_x.orquestracao import (
    Capacidades,
    ClasseDeCampo,
    ConfiguracaoInvalida,
    Heuristica,
    Lacuna,
    PriorityScheduler,
)
from raio_x.pistas import Action, Node

MARCADOR = "Marcador Recusado"
MANIFESTOS = {m.nome: m for m in (MANIFESTO_SITE, MANIFESTO_RFB, MANIFESTO_AGREGADOR)}
CNPJ_LACUNA = Lacuna("cnpj", ClasseDeCampo.COMERCIAL, ("ler_site",))


def dados(**trocas: Any) -> dict[str, Any]:
    copia = copy.deepcopy(DADOS_DA_HEURISTICA)
    for caminho, valor in trocas.items():
        *pais, folha = caminho.split("__")
        alvo = copia
        for pai in pais:
            alvo = alvo[pai]
        alvo[folha] = valor
    return copia


def sem(*caminho: str) -> dict[str, Any]:
    copia = copy.deepcopy(DADOS_DA_HEURISTICA)
    alvo = copia
    for pai in caminho[:-1]:
        alvo = alvo[pai]
    del alvo[caminho[-1]]
    return copia


def acao_site(recurso: Node = SITE) -> Action:
    return Action("ler_site", recurso, "completo", "leitor_site")


def acao_rfb() -> Action:
    cnpj = Node("cnpj", "11222333000181")
    return Action("consultar_cnpj", cnpj, "completo", "consulta_rfb")


# ---------------------------------------------------------------- carga e validação
def test_carregar_le_um_dicionario_e_guarda_a_versao() -> None:
    h = Heuristica.carregar(DADOS_DA_HEURISTICA)
    assert h.versao == "teste-1"
    assert (h.pesos.custo, h.pesos.novidade, h.pesos.utilidade, h.pesos.qualidade) == (
        1.0,
        0.5,
        3.0,
        1.0,
    )
    assert h.custo_de_referencia == 10
    assert h.qualidade_de("qualquer") == 0.5


def test_qualidade_por_adaptador_vale_sobre_a_padrao() -> None:
    h = Heuristica.carregar(dados(qualidade__por_adaptador={"leitor_site": 0.9}))
    assert h.qualidade_de("leitor_site") == 0.9
    assert h.qualidade_de("consulta_rfb") == 0.5


@pytest.mark.parametrize(
    ("entrada", "campo"),
    [
        (sem("versao"), "versao"),
        (sem("pesos"), "pesos"),
        (sem("pesos", "custo"), "custo"),
        (sem("limites"), "limites"),
        (sem("limites", "custo_de_referencia"), "custo_de_referencia"),
        (sem("pontos_por_classe", "opcional"), "opcional"),
        (sem("qualidade", "padrao"), "padrao"),
        (sem("qualidade", "por_adaptador"), "por_adaptador"),
    ],
)
def test_campo_ausente_nomeia_o_campo(entrada: dict[str, Any], campo: str) -> None:
    with pytest.raises(ConfiguracaoInvalida, match="ausentes") as erro:
        Heuristica.carregar(entrada)
    assert campo in str(erro.value)


@pytest.mark.parametrize(
    ("trocas", "campo"),
    [
        ({"pesos__custo": -1}, "pesos.custo"),
        ({"pesos__novidade": -0.001}, "pesos.novidade"),
        ({"pesos__utilidade": math.nan}, "pesos.utilidade"),
        ({"pesos__qualidade": math.inf}, "pesos.qualidade"),
        ({"pesos__custo": "1.0"}, "pesos.custo"),
        ({"pesos__custo": None}, "pesos.custo"),
        ({"pesos__custo": True}, "pesos.custo"),
        ({"pesos__custo": 10**400}, "pesos.custo"),
        (
            {"pontos_por_classe__gate_impeditivo": -3},
            "pontos_por_classe.gate_impeditivo",
        ),
        ({"pontos_por_classe__comercial": "dois"}, "pontos_por_classe.comercial"),
        ({"limites__custo_de_referencia": 0}, "limites.custo_de_referencia"),
        ({"limites__custo_de_referencia": 2.5}, "limites.custo_de_referencia"),
        ({"limites__custo_de_referencia": True}, "limites.custo_de_referencia"),
        ({"qualidade__padrao": 1.5}, "qualidade.padrao"),
        ({"qualidade__padrao": -0.1}, "qualidade.padrao"),
        (
            {"qualidade__por_adaptador": {"leitor_site": 2}},
            "qualidade.por_adaptador.leitor_site",
        ),
        ({"qualidade__por_adaptador": {"Nome Ruim": 0.5}}, "qualidade.por_adaptador"),
        ({"versao": ""}, "versao"),
        ({"versao": "Maiuscula"}, "versao"),
        ({"versao": "x" * 33}, "versao"),
        ({"versao": 1}, "versao"),
        ({"versao": None}, "versao"),
        ({"pesos": []}, "pesos"),
        ({"pesos": "texto"}, "pesos"),
        ({"qualidade__por_adaptador": []}, "qualidade.por_adaptador"),
    ],
)
def test_configuracao_invalida_nomeia_o_campo(
    trocas: dict[str, Any], campo: str
) -> None:
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Heuristica.carregar(dados(**trocas))
    assert campo in str(erro.value)


@pytest.mark.parametrize(
    "caminho",
    [
        "pesos__custo",
        "pontos_por_classe__opcional",
        "limites__custo_de_referencia",
        "qualidade__padrao",
        "versao",
    ],
)
def test_a_mensagem_nao_repete_o_valor_recusado(caminho: str) -> None:
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Heuristica.carregar(dados(**{caminho: MARCADOR}))
    assert MARCADOR not in str(erro.value)
    assert "marcador" not in str(erro.value).lower()


@pytest.mark.parametrize("valor", [-7.25, -987654.5, "Texto Recusado"])
def test_numero_recusado_nao_aparece_na_mensagem(valor: object) -> None:
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Heuristica.carregar(dados(pesos__custo=valor))
    assert str(valor) not in str(erro.value)


def test_campo_desconhecido_e_recusado_pelo_nome_se_o_nome_for_seguro() -> None:
    entrada = dados()
    entrada["peso_extra"] = 1
    with pytest.raises(
        ConfiguracaoInvalida, match="desconhecidos em heuristica: peso_extra"
    ):
        Heuristica.carregar(entrada)
    entrada = dados()
    entrada["pesos"]["sorte"] = 1
    with pytest.raises(ConfiguracaoInvalida, match="desconhecidos em pesos: sorte"):
        Heuristica.carregar(entrada)


def test_campo_desconhecido_com_nome_estranho_nao_e_repetido() -> None:
    entrada = dados()
    entrada["Nome Estranho Recusado"] = 1
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Heuristica.carregar(entrada)
    assert "Estranho" not in str(erro.value)
    assert "desconhecidos em heuristica" in str(erro.value)


def test_todos_os_pesos_zero_sao_recusados() -> None:
    zerados = dados(pesos={"custo": 0, "novidade": 0, "utilidade": 0, "qualidade": 0})
    with pytest.raises(ConfiguracaoInvalida, match="pesos"):
        Heuristica.carregar(zerados)
    um = dados(pesos={"custo": 0, "novidade": 0, "utilidade": 0, "qualidade": 1})
    assert Heuristica.carregar(um).pesos.qualidade == 1


@pytest.mark.parametrize("entrada", [None, [], "texto", 3])
def test_a_raiz_precisa_ser_um_objeto(entrada: object) -> None:
    with pytest.raises(ConfiguracaoInvalida, match="heuristica deve ser um objeto"):
        Heuristica.carregar(entrada)  # type: ignore[arg-type]


# ---------------------------------------------------------------- pontuação e ordem
def pontuar(h: Heuristica, acao: Action, **kw: Any) -> Any:
    return PriorityScheduler(h, CAPACIDADES).pontuar(
        acao,
        manifesto=MANIFESTOS[acao.adaptador],
        lacunas=kw.get("lacunas", (CNPJ_LACUNA,)),
        usos=kw.get("usos", {}),
    )


def test_os_quatro_componentes_e_a_versao_aparecem_na_pontuacao() -> None:
    p = pontuar(heuristica(), acao_site())
    assert p.versao == "teste-1"
    assert p.custo == pytest.approx(0.8)  # custo 2 de referência 10
    assert p.novidade == 1.0
    assert p.utilidade == 1.0  # a única lacuna aberta é preenchível por ler_site
    assert p.qualidade == 0.5
    assert p.total == pytest.approx(1.0 * 0.8 + 0.5 * 1.0 + 3.0 * 1.0 + 1.0 * 0.5)


def test_custo_acima_da_referencia_zera_o_componente_de_custo() -> None:
    h = Heuristica.carregar(dados(limites__custo_de_referencia=1))
    assert pontuar(h, acao_site()).custo == 0.0


def test_novidade_cai_a_cada_uso_do_mesmo_adaptador() -> None:
    h = heuristica()
    assert [
        pontuar(h, acao_site(), usos={"leitor_site": n}).novidade for n in (0, 1, 3)
    ] == [
        1.0,
        0.5,
        0.25,
    ]


def test_utilidade_pesa_as_lacunas_pelas_classes() -> None:
    lacunas = (
        Lacuna("cnpj", ClasseDeCampo.COMERCIAL, ("ler_site",)),
        Lacuna("dominio", ClasseDeCampo.OPCIONAL, ("consultar_cnpj",)),
    )
    h = heuristica()
    assert pontuar(h, acao_site(), lacunas=lacunas).utilidade == pytest.approx(2 / 3)
    assert pontuar(h, acao_rfb(), lacunas=lacunas).utilidade == pytest.approx(1 / 3)
    assert pontuar(h, acao_site(), lacunas=()).utilidade == 0.0


def test_utilidade_zero_quando_os_pontos_das_lacunas_sao_zero() -> None:
    h = Heuristica.carregar(
        dados(pontos_por_classe={"gate_impeditivo": 0, "comercial": 0, "opcional": 0})
    )
    assert pontuar(h, acao_site()).utilidade == 0.0


def ordem(h: Heuristica, acoes: list[Action], **kw: Any) -> list[Action]:
    pontuadas = PriorityScheduler(h, CAPACIDADES).ordenar(
        acoes,
        manifestos=MANIFESTOS,
        lacunas=kw.get("lacunas", (CNPJ_LACUNA,)),
        usos=kw.get("usos", {}),
    )
    return [p.acao for p in pontuadas]


def test_trocar_os_pesos_muda_a_ordem() -> None:
    acoes = [acao_site(), acao_rfb()]
    so_utilidade = heuristica(custo=0, novidade=0, utilidade=1, qualidade=0)
    so_custo = heuristica(custo=1, novidade=0, utilidade=0, qualidade=0)
    # ler_site preenche o cnpj (lacuna aberta); consultar_cnpj é mais barata.
    assert ordem(so_utilidade, acoes)[0].acao == "ler_site"
    assert ordem(so_custo, acoes)[0].acao == "consultar_cnpj"


def test_empate_de_pontuacao_se_resolve_pela_chave_da_acao() -> None:
    neutro = heuristica(custo=0, novidade=0, utilidade=0, qualidade=1)
    acoes = [acao_site(OUTRO_SITE), acao_site(SITE)]
    pontos = PriorityScheduler(neutro, CAPACIDADES).ordenar(
        acoes, manifestos=MANIFESTOS, lacunas=(), usos={}
    )
    assert pontos[0].total == pontos[1].total
    assert [p.acao for p in pontos] == sorted(acoes, key=lambda a: a.chave)
    assert pontos[0].acao.recurso == SITE


def test_a_ordem_nao_depende_da_ordem_de_entrada() -> None:
    h = heuristica()
    acoes = [
        acao_site(SITE),
        acao_site(OUTRO_SITE),
        acao_rfb(),
        Action(
            "ler_perfil",
            Node("perfil_plataforma", "agregador/exemplo"),
            "completo",
            "leitor_agregador",
        ),
    ]
    esperado = ordem(h, acoes)
    for permutacao in itertools.permutations(acoes):
        assert ordem(h, list(permutacao)) == esperado


def test_mesma_entrada_da_a_mesma_ordem_em_chamadas_repetidas() -> None:
    h = heuristica()
    acoes = [acao_site(), acao_rfb(), acao_site(OUTRO_SITE)]
    assert [ordem(h, acoes) for _ in range(5)] == [ordem(h, acoes)] * 5


def test_o_agendador_expoe_a_versao_e_a_heuristica() -> None:
    h = heuristica()
    agendador = PriorityScheduler(h, CAPACIDADES)
    assert agendador.versao == "teste-1"
    assert agendador.heuristica is h


# ---------------------------------------------------------------- aritmética finita (L-101)
DOIS_CAMPOS = Capacidades.carregar(
    {"ler_site": ["cnpj", "telefone"], "consultar_cnpj": ["cnpj", "telefone"]}
)
LACUNAS_COMERCIAIS = (
    Lacuna("cnpj", ClasseDeCampo.COMERCIAL, ("ler_site", "consultar_cnpj")),
    Lacuna("telefone", ClasseDeCampo.COMERCIAL, ("ler_site", "consultar_cnpj")),
)
LIMITE_DA_CALIBRACAO = 1_000_000.0


def ordem_por_chave(h: Heuristica, acoes: list[Action]) -> tuple[list[Any], list[Any]]:
    pontuadas = PriorityScheduler(h, DOIS_CAMPOS).ordenar(
        acoes, manifestos=MANIFESTOS, lacunas=LACUNAS_COMERCIAIS, usos={}
    )
    return [p.acao.chave for p in pontuadas], [p.total for p in pontuadas]


def duas_acoes_que_cobrem_os_dois_campos() -> list[Action]:
    return [acao_site(SITE), acao_site(OUTRO_SITE)]


@pytest.mark.parametrize(
    "trocas",
    [
        {"pontos_por_classe__comercial": 1e308},
        {"pontos_por_classe__gate_impeditivo": 1e308},
        {"pontos_por_classe__opcional": 1e308},
        {"pesos__utilidade": 1e308},
        {"pesos__custo": 1e308, "pesos__novidade": 1e308, "pesos__qualidade": 1e308},
        {"pesos__utilidade": 1e308, "pontos_por_classe__comercial": 1e308},
        {"pontos_por_classe__comercial": LIMITE_DA_CALIBRACAO},
        {
            "pesos__utilidade": LIMITE_DA_CALIBRACAO,
            "pesos__custo": LIMITE_DA_CALIBRACAO,
        },
    ],
)
def test_calibracao_aceita_nunca_gera_pontuacao_nao_finita_nem_ordem_instavel(
    trocas: dict[str, Any],
) -> None:
    try:
        h = Heuristica.carregar(dados(**trocas))
    except ConfiguracaoInvalida:
        return  # recusar na carga também vale: o valor não chega à aritmética.
    acoes = duas_acoes_que_cobrem_os_dois_campos()
    chaves_a, totais = ordem_por_chave(h, acoes)
    chaves_b, _ = ordem_por_chave(h, list(reversed(acoes)))
    assert all(math.isfinite(t) for t in totais)
    assert chaves_a == chaves_b == sorted(chaves_a)  # empate: desempate pela chave


@pytest.mark.parametrize(
    ("trocas", "campo"),
    [
        ({"pontos_por_classe__comercial": 1e308}, "pontos_por_classe.comercial"),
        ({"pontos_por_classe__opcional": 1e308}, "pontos_por_classe.opcional"),
        ({"pesos__utilidade": 1e308}, "pesos.utilidade"),
        ({"pesos__custo": 10**30}, "pesos.custo"),
        (
            {"pontos_por_classe__comercial": LIMITE_DA_CALIBRACAO * 2},
            "pontos_por_classe.comercial",
        ),
    ],
)
def test_valor_acima_do_limite_e_recusado_pelo_campo_sem_repetir_o_valor(
    trocas: dict[str, Any], campo: str
) -> None:
    valor = next(iter(trocas.values()))
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Heuristica.carregar(dados(**trocas))
    assert campo in str(erro.value)
    assert str(valor) not in str(erro.value)


def test_o_limite_exato_da_calibracao_vale_e_a_pontuacao_continua_finita() -> None:
    h = Heuristica.carregar(
        dados(
            pontos_por_classe={
                "gate_impeditivo": LIMITE_DA_CALIBRACAO,
                "comercial": LIMITE_DA_CALIBRACAO,
                "opcional": LIMITE_DA_CALIBRACAO,
            },
            pesos={
                "custo": LIMITE_DA_CALIBRACAO,
                "novidade": LIMITE_DA_CALIBRACAO,
                "utilidade": LIMITE_DA_CALIBRACAO,
                "qualidade": LIMITE_DA_CALIBRACAO,
            },
        )
    )
    chaves_a, totais = ordem_por_chave(h, duas_acoes_que_cobrem_os_dois_campos())
    assert all(math.isfinite(t) and t > 0 for t in totais)
    assert chaves_a == sorted(chaves_a)
