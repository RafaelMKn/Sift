"""O nome na prévia da estratégia segue a lista de empresas (#486). Só dados sintéticos."""

from base_sintetica import AGORA, POLITICA_RESTRITA, Base, company

from raio_x.web.estrategia import completar_previa

# A política desconhecida conta como restrita: a leitura aberta precisa de uma do catálogo.
ABERTA = "Dados abertos RFB/CNPJ"


def _completar(base: Base, *pares) -> list:
    previa = {"estados": list(pares), "posicoes": [], "rankings": []}
    return completar_previa(base._arm, base.ws, previa, ofertas=(), agora=AGORA)[
        "estados"
    ]


def _par(alvo, oferta):
    return {"alvo_tipo": alvo.tipo, "alvo_id": alvo.id, "oferta_id": oferta}


def test_issue_486_nome_da_previa_e_o_do_cadastro_nunca_o_de_uma_leitura(tmp_path):
    with Base(tmp_path / "saida") as base:
        alvo = company(base.empresa("Dona Exemplo"))
        base.ler(alvo, politica=ABERTA, razao_social="Marcador Aberto")
        lido = base.ler(
            alvo, "osm", politica=POLITICA_RESTRITA, razao_social="Marcador Fechado"
        )
        base.marcar_restrita(lido)
        [par] = _completar(base, _par(alvo, "o"))
    assert par["nome_da_empresa"] == "Dona Exemplo"
    assert "Marcador" not in str(par)


def test_issue_486_mesma_empresa_em_duas_ofertas_recebe_o_nome_nas_duas(tmp_path):
    with Base(tmp_path / "saida") as base:
        alvo = company(base.empresa("Dona Exemplo"))
        pares = _completar(base, _par(alvo, "o-1"), _par(alvo, "o-2"))
    assert [p["nome_da_empresa"] for p in pares] == ["Dona Exemplo"] * 2
