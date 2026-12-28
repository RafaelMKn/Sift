"""Nome com contato bloqueado nas prévias da estratégia (#529).

Só dados sintéticos: o prefixo 555 não é distribuído.
"""

from itertools import count

import pytest
from fastapi.testclient import TestClient
from qualificacao_gravada_suporte import VIZINHA, WS_A, WS_B, Banco
from test_previa_de_nomes import ofertas, ordenar, rascunhar

from raio_x import cli
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.listas.servico import ListasGravadas
from raio_x.observacoes import ServicoObservacoes
from raio_x.web.app import criar_app
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO

pytestmark = pytest.mark.integracao

ALVO = f"empresa-{WS_A}"
TELEFONE = "(11) 5555-0529"
COM_TELEFONE = f"Oficina {TELEFONE}"
SEM_BLOQUEIO = {ALVO: COM_TELEFONE, VIZINHA.id: "Empresa Sintética"}
COM_BLOQUEIO = {ALVO: TEXTO_BLOQUEADO, VIZINHA.id: "Empresa Sintética"}


@pytest.fixture
def clientes(banco: Banco, monkeypatch):
    monkeypatch.setattr(cli, "_ofertas_do_portfolio", lambda _, ws: lambda: ofertas(ws))
    saida = banco.pasta.parent

    def de(ws):
        return TestClient(
            criar_app(
                saida,
                dist=saida / "dist",
                estrategia=cli.ligar_estrategia(saida, ws),
                empresas=cli.ligar_empresas(saida, ws),
                listas=cli.ligar_listas(saida, ws),
            )
        )

    for ws in (WS_A, WS_B):
        ordenar(banco, ws)
    banco.arm.tx.execute(
        "UPDATE company SET nome = ? WHERE workspace_id = ? AND company_id = ?",
        (COM_TELEFONE, WS_A, ALVO),
    )
    return de(WS_A), de(WS_B)


def rascunhos(cliente) -> tuple[int, int]:
    """Um rascunho de pesos e um de política, que trazem `posicoes` e `estados`."""
    politica = cliente.post(
        "/api/estrategia/politica/rascunho", json={"limiar_de_fit": 10}
    ).json()
    return rascunhar(cliente, fit=100), politica["versao"]


def nas_previas(cliente, versoes) -> tuple[dict, dict]:
    pesos, politica = (
        cliente.get(f"/api/estrategia/{qual}/previa", params={"versao": versao})
        for qual, versao in zip(("pesos", "politica"), versoes, strict=True)
    )
    assert pesos.status_code == politica.status_code == 200, pesos.text + politica.text
    return (
        {p["alvo_id"]: p["nome_da_empresa"] for p in pesos.json()["posicoes"]},
        {p["alvo_id"]: p["nome_da_empresa"] for p in politica.json()["estados"]},
    )


def na_lista(cliente) -> dict:
    """O nome de cada Lead na pesquisa de uma lista com os dois."""
    lista = {"list_id": "lista-529", "nome": "Lista sintética", "oferta_id": "oferta"}
    assert cliente.post("/api/listas", json=lista).status_code == 200
    leads = [
        {"alvo_tipo": "company", "alvo_id": a, "escopo": "geral"}
        for a in (ALVO, VIZINHA.id)
    ]
    incluidos = cliente.post(
        "/api/listas/lista-529/leads", json={"motivo": "selecao", "leads": leads}
    )
    assert incluidos.status_code == 200, incluidos.text
    itens = cliente.get("/api/listas/lista-529/pesquisa").json()["itens"]
    return {x["alvo_id"]: x["empresa"]["nome"]["valor"] for x in itens}


def lido_do_site(banco: Banco, dominio: str) -> None:
    """Um Claim do alvo apoiado numa página lida do domínio, como a fila grava."""
    ids = count(1)

    def novo_id() -> str:
        return f"p529-{next(ids)}"

    empresas = ServicoEmpresas(banco.arm.empresas, novo_id=novo_id)
    observacoes = ServicoObservacoes(banco.arm.observacoes, novo_id=novo_id)
    pagina = f"https://{dominio}/perfil-sintetico"
    recurso = empresas.registrar_recurso(WS_A, "dominio", dominio).entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="site",
        referencia_de_origem=pagina,
        execucao="exec-529",
        politica_fonte="politica-livre",
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, b"Conteudo sintetico", capturado_em=banco.agora
    ).entidade
    claim = banco.evidencias.registrar_claim(
        WS_A,
        alvo=Alvo("company", ALVO),
        campo="canal_de_atendimento",
        valor="Conteudo sintetico",
        dimensao="comercial",
        natureza="fato",
    ).entidade
    prova = banco.evidencias.registrar_evidencia(
        WS_A,
        snapshot_id=snapshot.snapshot_id,
        trecho="Conteudo sintetico",
        url_origem=pagina,
        tipo="observado",
    ).entidade
    banco.evidencias.vincular(WS_A, claim.claim_id, prova.evidence_id)


def bloquear(cliente, valor=TELEFONE, tipo="telefone") -> str:
    pedido = {"tipo": tipo, "valor": valor, "motivo": "pedido_do_contato"}
    resposta = cliente.post("/api/bloqueios", json=pedido)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()["bloqueio_id"]


def test_issue_529_previa_mostra_o_mesmo_nome_das_listas_e_da_ficha(clientes):
    cliente, _ = clientes
    versoes = rascunhos(cliente)
    antes = nas_previas(cliente, versoes)
    assert antes == (SEM_BLOQUEIO, SEM_BLOQUEIO)
    assert na_lista(cliente) == SEM_BLOQUEIO

    bloquear(cliente)

    assert nas_previas(cliente, versoes) == (COM_BLOQUEIO, COM_BLOQUEIO)
    assert na_lista(cliente) == COM_BLOQUEIO
    ficha = cliente.get(f"/api/empresas/{ALVO}").json()["nome"]["valor"]
    assert ficha == TEXTO_BLOQUEADO
    for qual, versao in zip(("pesos", "politica"), versoes, strict=True):
        resposta = cliente.get(
            f"/api/estrategia/{qual}/previa", params={"versao": versao}
        )
        assert TELEFONE not in resposta.text


@pytest.mark.parametrize(
    ("dominio", "esperado"),
    [("example.com", COM_BLOQUEIO), ("instagram.com", SEM_BLOQUEIO)],
    ids=["site-da-empresa", "plataforma"],
)
def test_issue_529_previa_le_os_dominios_como_as_listas(
    clientes, banco, dominio, esperado
):
    cliente, _ = clientes
    versoes = rascunhos(cliente)
    lido_do_site(banco, dominio)

    bloquear(cliente, dominio, "dominio")

    assert na_lista(cliente) == esperado
    assert nas_previas(cliente, versoes) == (esperado, esperado)


def test_issue_529_previa_volta_ao_nome_quando_o_bloqueio_e_desfeito(clientes):
    cliente, _ = clientes
    versoes = rascunhos(cliente)
    bloqueio = bloquear(cliente)
    assert nas_previas(cliente, versoes) == (COM_BLOQUEIO, COM_BLOQUEIO)

    desfeito = cliente.post(f"/api/bloqueios/{bloqueio}/desfazer")

    assert desfeito.status_code == 200, desfeito.text
    assert nas_previas(cliente, versoes) == (SEM_BLOQUEIO, SEM_BLOQUEIO)


def test_issue_529_previa_nao_muda_com_bloqueio_de_outro_workspace(clientes):
    cliente, outro = clientes
    versoes = rascunhos(cliente)

    bloquear(outro)

    assert nas_previas(cliente, versoes) == (SEM_BLOQUEIO, SEM_BLOQUEIO)


@pytest.mark.parametrize(
    ("falha", "status", "codigo"),
    [
        (BancoOcupado("detalhe interno"), 503, "banco_ocupado"),
        (ErroPersistencia("detalhe interno"), 500, "estrategia_falhou"),
    ],
)
def test_issue_529_falha_ao_ler_os_bloqueios_nao_entrega_a_previa(
    clientes, monkeypatch, falha, status, codigo
):
    cliente, _ = clientes
    pesos, _politica = rascunhos(cliente)
    bloquear(cliente)

    def quebrar(*_, **__):
        raise falha

    monkeypatch.setattr(ListasGravadas, "bloqueios_ativos", quebrar)

    resposta = cliente.get("/api/estrategia/pesos/previa", params={"versao": pesos})

    assert resposta.status_code == status, resposta.text
    assert resposta.json()["detail"]["codigo"] == codigo
    assert TELEFONE not in resposta.text
    assert "detalhe interno" not in resposta.text
