"""Paridade do QueryPlan com a validação do formulário web (#182).

A tabela `web/src/prospeccao/paridade-plano.json` é lida por este teste, contra o
`QueryPlan` real, e por `web/src/prospeccao/paridade.test.ts`, contra `validarPlano`.
Cada caso traz a entrada, o veredito e, nos recusados, o campo que o QueryPlan aponta.
Aceito aqui e recusado lá (ou o contrário) quebra um dos dois testes.

Os casos de dígito Unicode não ASCII no CNAE e na exclusão são recusados nos dois lados:
o `QueryPlan` os recusa desde a #185 (`re.ASCII`), e o cliente só aceita 0-9.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from discovery_sintetico import (
    WS,
    AdaptadorFalso,
    ArmazenamentoFalso,
    candidato,
    pagina,
    plano,
)

from raio_x.discovery import (
    Descobridor,
    PlanoInvalido,
    QueryPlan,
    ResolvedorDeEmpresas,
)

TABELA = (
    Path(__file__).resolve().parents[2]
    / "web"
    / "src"
    / "prospeccao"
    / "paridade-plano.json"
)
CASOS: list[dict[str, Any]] = json.loads(TABELA.read_text(encoding="utf-8"))
IDS = [f"{i:03d} {caso['nome']}" for i, caso in enumerate(CASOS)]


def _criar(entrada: object) -> QueryPlan:
    """Mesmo caminho do JSON do plano: `de_dict`, que também cobre meta e orçamento ausentes."""
    if isinstance(entrada, dict):
        return QueryPlan.de_dict({"versao_plano": 1, **entrada})
    return QueryPlan.de_dict(entrada)


@pytest.mark.parametrize("caso", CASOS, ids=IDS)
def test_issue_182_queryplan_da_o_veredito_da_tabela(caso: dict[str, Any]) -> None:
    if caso["aceito"]:
        dados = _criar(caso["entrada"]).como_dict()
        for campo, esperado in caso.get("normalizado", {}).items():
            assert dados[campo] == esperado
        return
    with pytest.raises(PlanoInvalido) as erro:
        _criar(caso["entrada"])
    assert str(erro.value).startswith(f"Plano recusado: `{caso['campo']}` ")


def test_issue_182_tabela_tem_os_casos_do_laudo() -> None:
    por_nome = {caso["nome"]: caso for caso in CASOS}
    assert len(por_nome) == len(CASOS)
    cnae = por_nome["cnae com digitos arabe-indicos"]
    assert cnae["aceito"] is False  # recusado desde a #185
    assert cnae["entrada"]["cnaes"] == ["\u0661\u0662\u0663\u0664\u0665\u0666\u0667"]
    eszett = por_nome["uf eszett (vira SS so em maiusculas)"]
    assert eszett["aceito"] is False
    assert eszett["entrada"]["ufs"] == ["\u00df"]
    assert {c["campo"] for c in CASOS if not c["aceito"]} >= {
        "texto",
        "ufs",
        "municipios",
        "cnaes",
        "tipos_negocio",
        "icp",
        "oferta",
        "meta",
        "orcamento",
        "escopo",
        "exclusoes",
        "filtros",
        "plano",
    }


def test_issue_182_lote_inteiro_conta_em_lidos_com_a_meta_no_primeiro_item() -> None:
    """Mesmos números do teste da fixture web (fixtures.test.ts): lote de 2, meta 1, orçamento 10."""
    adaptador = AdaptadorFalso("a", ("rfb",), [pagina(candidato(1), candidato(2))])
    resolvedor = ResolvedorDeEmpresas(ArmazenamentoFalso(), WS)  # type: ignore[arg-type]
    d = Descobridor([adaptador], resolvedor).descobrir(  # type: ignore[list-item]
        plano(texto="x", meta=1, orcamento=10)
    )
    assert len(d.candidatos) == 1
    assert d.contagens.lidos == 2
    assert d.contagens.unicos == 1  # o item depois da meta não é processado
    assert d.orcamento_esgotado is False
