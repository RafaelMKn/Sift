"""O dossiê traz o resultado por critério, como no contrato (#584). Só dados inventados."""

from base_sintetica import AGORA, CPF_SINTETICO
from dossie_sintetico import Dossie
from fastapi.testclient import TestClient

from raio_x.cli import ligar_empresas
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app

ROTA = "/api/empresas/empresa-dossie/dossie"


def analise_pela_rota(tmp_path, monkeypatch, **analise):
    saida = tmp_path / "saida"
    dossie = Dossie(saida)
    try:
        company = dossie.empresa("Dossiê Exemplo", "empresa-dossie")
        run = dossie.investigacao()
        claim = dossie.afirmar(
            company, "canal_de_atendimento", "somente por telefone", run=run
        )
        dossie.analisar(company, [claim], **analise)
    finally:
        dossie.fechar()
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(saida, dist=saida / "dist", empresas=ligar_empresas(saida))
    with TestClient(app) as cliente:
        resposta = cliente.get(ROTA)
    assert resposta.status_code == 200, resposta.text
    (oferta,) = resposta.json()["ofertas"]
    (lida,) = oferta["analises"]
    return lida, resposta.text


def test_issue_584_dossie_traz_cada_criterio_com_a_evidencia(tmp_path, monkeypatch):
    analise, corpo = analise_pela_rota(
        tmp_path,
        monkeypatch,
        criterios=(
            ("Atende só por telefone.", "atende"),
            ("Tem loja virtual.", "nao_atende"),
            (f"Responde ao CPF {CPF_SINTETICO}.", "sem_informacao"),
        ),
    )
    (prova,) = analise["fit_evidencias"]
    assert analise["fit_nota"] == 3
    assert analise["fit_criterios"][:2] == [
        {
            "posicao": 1,
            "criterio": "Atende só por telefone.",
            "situacao": "atende",
            "evidencia": prova,
        },
        {
            "posicao": 2,
            "criterio": "Tem loja virtual.",
            "situacao": "nao_atende",
            "evidencia": prova,
        },
    ]
    ultimo = analise["fit_criterios"][2]
    assert (ultimo["posicao"], ultimo["situacao"], ultimo["evidencia"]) == (
        3,
        "sem_informacao",
        None,
    )
    # O texto do critério passa pela mesma máscara das condições.
    assert ultimo["criterio"] == "Responde ao CPF ***.***.***-**."
    assert CPF_SINTETICO not in corpo


def test_issue_584_dossie_de_analise_antiga_traz_a_lista_vazia(tmp_path, monkeypatch):
    analise, _ = analise_pela_rota(tmp_path, monkeypatch)
    assert analise["fit_nota"] == 7
    assert analise["fit_criterios"] == []
