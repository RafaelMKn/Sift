"""O nome na prévia da estratégia segue a lista de empresas (#486). Só dados sintéticos."""

from base_sintetica import AGORA, POLITICA_RESTRITA, Base, company

from raio_x.web.estrategia import completar_previa


def _completar(base: Base, *pares) -> list:
    previa = {"estados": list(pares), "posicoes": [], "rankings": []}
    return completar_previa(base._arm, base.ws, previa, ofertas=(), agora=AGORA)[
        "estados"
    ]


def _par(alvo, oferta):
    return {"alvo_tipo": alvo.tipo, "alvo_id": alvo.id, "oferta_id": oferta}


def test_issue_486_leitura_restrita_do_nome_nao_entra_na_previa(tmp_path):
    with Base(tmp_path / "saida") as base:
        alvo = company(base.empresa("Dona Exemplo"))
        lido = base.ler(
            alvo, "osm", politica=POLITICA_RESTRITA, razao_social="Marcador Fechado"
        )
        base.marcar_restrita(lido)
        [par] = _completar(base, _par(alvo, "o"))
    assert par["nome_da_empresa"] == "Dona Exemplo"
    assert "Marcador Fechado" not in str(par)


def test_issue_486_mesma_empresa_em_duas_ofertas_recebe_o_nome_nas_duas(tmp_path):
    with Base(tmp_path / "saida") as base:
        alvo = company(base.empresa("Dona Exemplo"))
        pares = _completar(base, _par(alvo, "o-1"), _par(alvo, "o-2"))
    assert [p["nome_da_empresa"] for p in pares] == ["Dona Exemplo"] * 2
