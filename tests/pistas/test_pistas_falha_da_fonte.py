"""Falha da fonte no contrato de pistas (#275): `Result.falha`, manifesto e domínio do nó.

Só dados sintéticos, em memória e sem rede.
"""

from typing import Any

import pytest
from pistas_sinteticas import (
    CNPJ,
    MANIFESTO_SITE,
    SITE,
    AdaptadorFalso,
    AvaliadorSintetico,
    aresta,
)

from raio_x.pistas import (
    Action,
    FalhaDaFonte,
    Manifesto,
    ManifestoInvalido,
    Node,
    PistaInvalida,
    Relacao,
    Result,
    Roteador,
)

ACAO = Action("ler_site", SITE, "completo", "leitor_site")
DADOS: dict[str, Any] = {
    "nome": "leitor_site",
    "accepts": ["dominio"],
    "emits": ["cnpj"],
    "capabilities": ["ler_site"],
    "custo": 2,
    "limite": 10,
    "politica": "Sites das empresas (HTTPX + lxml, Extruct)",
}


# ------------------------------------------------------------------ Result.falha
def test_issue_275_a_lista_de_codigos_e_fechada() -> None:
    assert [f.value for f in FalhaDaFonte] == [
        "tempo_esgotado",
        "conexao_recusada",
        "nome_nao_resolvido",
        "erro_do_servidor",
        "limite_de_requisicoes",
    ]


@pytest.mark.parametrize("falha", list(FalhaDaFonte))
def test_issue_275_result_com_falha_nao_traz_arestas(falha: FalhaDaFonte) -> None:
    ligacao = aresta(ACAO, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ)
    assert Result(ACAO, (), falha).falha is falha
    assert Result(ACAO, (ligacao,)).falha is None  # par oposto
    with pytest.raises(PistaInvalida, match="falha não pode trazer arestas"):
        Result(ACAO, (ligacao,), falha)


@pytest.mark.parametrize("falha", ["", "tempo_esgotado", "outro", 0, False, 503])
def test_issue_275_falha_fora_da_lista_e_recusada_sem_repetir_o_valor(
    falha: Any,
) -> None:
    with pytest.raises(PistaInvalida, match="deve ser uma FalhaDaFonte") as erro:
        Result(ACAO, (), falha)
    assert "503" not in str(erro.value) and "outro" not in str(erro.value)


def test_issue_275_falha_distingue_o_resultado_vazio() -> None:
    assert Result(ACAO) == Result(ACAO, (), None)
    assert Result(ACAO) != Result(ACAO, (), FalhaDaFonte.TEMPO_ESGOTADO)


class SemResposta(AdaptadorFalso):
    def executar(self, acao: Action) -> Result:
        self.chamadas.append(acao)
        return Result(acao, (), FalhaDaFonte.ERRO_DO_SERVIDOR)


def test_issue_275_o_roteador_sozinho_so_guarda_a_falha() -> None:
    """Sem o orquestrador, o roteamento é o de um resultado vazio."""

    def rodar(adaptador: AdaptadorFalso) -> Any:
        return Roteador(
            alvo="alvo_exemplo",
            adaptadores=[adaptador],
            avaliador=AvaliadorSintetico(),
            limite_de_acoes=5,
        ).executar([SITE])

    fora, vazio = (
        rodar(SemResposta(MANIFESTO_SITE)),
        rodar(AdaptadorFalso(MANIFESTO_SITE)),
    )
    assert [r.falha for r in fora.resultados] == [FalhaDaFonte.ERRO_DO_SERVIDOR]
    assert [r.falha for r in vazio.resultados] == [None]
    for campo in ("acoes", "nos", "arestas", "descartes", "custo_total", "completo"):
        assert getattr(fora, campo) == getattr(vazio, campo), campo


# ------------------------------------------------------------------ manifesto
def test_issue_275_manifesto_sem_o_campo_vale_como_um_servico_so() -> None:
    assert Manifesto.carregar(DADOS).servidor_por_recurso is False


@pytest.mark.parametrize("valor", [True, False])
@pytest.mark.parametrize("aceita", [["dominio"], ["dominio", "url_canonica"]])
def test_issue_275_manifesto_declara_servidor_por_recurso(
    valor: bool, aceita: list[str]
) -> None:
    dados = {**DADOS, "accepts": aceita, "servidor_por_recurso": valor}
    assert Manifesto.carregar(dados).servidor_por_recurso is valor


@pytest.mark.parametrize("valor", [None, "", "true", 1, 0, []])
def test_issue_275_valor_que_nao_e_booleano_e_recusado(valor: Any) -> None:
    with pytest.raises(ManifestoInvalido, match="servidor_por_recurso deve ser"):
        Manifesto.carregar({**DADOS, "servidor_por_recurso": valor})


@pytest.mark.parametrize(
    "aceita", [["cnpj"], ["perfil_plataforma"], ["dominio", "cnpj"]]
)
def test_issue_275_recurso_que_nao_e_servidor_nao_combina_com_o_campo(
    aceita: list[str],
) -> None:
    dados = {**DADOS, "accepts": aceita}
    with pytest.raises(ManifestoInvalido, match="exige accepts só com"):
        Manifesto.carregar({**dados, "servidor_por_recurso": True})
    Manifesto.carregar({**dados, "servidor_por_recurso": False})  # par oposto


# ------------------------------------------------------------------ domínio do nó
@pytest.mark.parametrize(
    ("no", "dominio"),
    [
        (Node("dominio", "www.example.com"), "example.com"),
        (Node("url_canonica", "https://example.com/"), "example.com"),
        (Node("url_canonica", "http://loja.example.com:8080/a?b=1"), "example.com"),
        (Node("url_canonica", "https://www.example.com.br/x"), "example.com.br"),
        (Node("url_canonica", "https://loja.example/"), "loja.example"),
        (Node("url_canonica", "https://192.0.2.10/"), "192.0.2.10"),
        (Node("perfil_plataforma", "agregador/exemplo"), None),
        (CNPJ, None),
    ],
)
def test_issue_275_dominio_do_no(no: Node, dominio: str | None) -> None:
    assert no.dominio == dominio
