"""Atalhos sintéticos da ProspectingRun (#154). Sem rede e sem dado real."""

import json
import sqlite3
from typing import Any

from execucao_sintetica import AGORA, WS_A

PLANO_JSON = json.dumps(
    {
        "versao_plano": 1,
        "texto": "",
        "ufs": ["RJ"],
        "municipios": [],
        "cnaes": [],
        "tipos_negocio": [],
        "icp": None,
        "oferta": None,
        "meta": 5,
        "orcamento": 50,
        "escopo": "ambas",
        "exclusoes": [],
    },
    sort_keys=True,
    separators=(",", ":"),
)
SHA = "a" * 64


def inserir_prospeccao(
    conexao: sqlite3.Connection,
    ws: str = WS_A,
    prospecting_run_id: str = "p-1",
    **sobre: Any,
) -> None:
    """Grava uma ProspectingRun `previa_pronta` direto por SQL, só para provar o esquema."""
    valores: dict[str, Any] = {
        "workspace_id": ws,
        "prospecting_run_id": prospecting_run_id,
        "estado": "previa_pronta",
        "plano_sha256": SHA,
        "plano": PLANO_JSON,
        "duplicada_de": None,
        "impressao": "0123456789abcdef",
        "versoes": "[]",
        "contagens": "{}",
        "recusas": "[]",
        "avisos": "[]",
        "orcamento_esgotado": 0,
        "total_candidatos": 2,
        "total_ambiguos": 0,
        "modo_selecao": None,
        "total_selecionados": None,
        "criada_em": AGORA,
        "selecionada_em": None,
    }
    valores.update(sobre)
    colunas = ", ".join(valores)
    marcas = ", ".join("?" for _ in valores)
    conexao.execute(
        f"INSERT INTO prospecting_run ({colunas}) VALUES ({marcas})",  # noqa: S608 — colunas fixas.
        tuple(valores.values()),
    )


def inserir_candidato(
    conexao: sqlite3.Connection,
    ws: str = WS_A,
    prospecting_run_id: str = "p-1",
    grupo: str = "candidato",
    posicao: int = 0,
    identidade: str = "osm:node:1",
    **sobre: Any,
) -> None:
    valores: dict[str, Any] = {
        "workspace_id": ws,
        "prospecting_run_id": prospecting_run_id,
        "grupo": grupo,
        "posicao": posicao,
        "identidade": identidade,
        "dados": "{}",
        "selecionado": 0,
        "investigation_run_id": None,
    }
    valores.update(sobre)
    colunas = ", ".join(valores)
    marcas = ", ".join("?" for _ in valores)
    conexao.execute(
        f"INSERT INTO prospecting_candidate ({colunas}) VALUES ({marcas})",  # noqa: S608 — colunas fixas.
        tuple(valores.values()),
    )


def dados_do_candidato(n: int) -> dict[str, Any]:
    """O candidato resolvido, como o serviço o grava (campos de catálogo; nada de coleta)."""
    return {
        "candidato": {
            "fonte": "osm",
            "chave": f"node:{n}",
            "nome": f"Ponto Sintético {n:04d}",
            "cnpj": None,
            "dominio": None,
            "uf": "RJ",
            "municipio_codigo": "6001",
            "municipio_nome": "Rio de Janeiro",
            "cnae_principal": None,
            "tipo_negocio": "ecommerce",
            "latitude": -22.9,
            "longitude": -43.2,
            "origens": [{"fonte": "osm", "chave": f"node:{n}"}],
        },
        "resolucao": {
            "situacao": "nova",
            "criterio": "sem_cnpj",
            "company_ids": [],
            "establishment_id": None,
        },
    }


def gravar_prospeccao(
    arm: Any,
    ws: str = WS_A,
    run_id: str = "p-1",
    n_candidatos: int = 3,
    n_ambiguos: int = 1,
    **sobre: Any,
) -> None:
    """Grava uma prospecção pelo adaptador; os candidatos são `osm:node:1..N` e os ambíguos, `5001..`."""
    args: dict[str, Any] = {
        "plano_sha256": SHA,
        "plano": json.loads(PLANO_JSON),
        "duplicada_de": None,
        "impressao": "0123456789abcdef",
        "versoes": [{"adaptador": "catalogo", "versao": "v1"}],
        "contagens": {"lidos": 7, "unicos": 4},
        "recusas": [],
        "avisos": [],
        "orcamento_esgotado": False,
        "candidatos": [
            (f"osm:node:{n}", dados_do_candidato(n)) for n in range(1, n_candidatos + 1)
        ],
        "ambiguos": [
            (f"osm:node:{5000 + n}", dados_do_candidato(5000 + n))
            for n in range(1, n_ambiguos + 1)
        ],
        "criada_em": AGORA,
    }
    args.update(sobre)
    arm.prospeccao.inserir_prospeccao(ws, run_id, **args)


# ------------------------------------------------------------------ o serviço sobre o catálogo sintético
CONHECIDO = 1  # CNPJ completo igual ao de uma unidade do Workspace
AMBIGUO = 2  # a raiz tem duas Companies no Workspace
NOVOS = (3, 4, 5, 6)
PLANO = {"ufs": ["RJ"], "meta": 10, "orcamento": 100}
CONFIRMACAO = {"meta": 10, "orcamento": 100}


def publicar_catalogo(raiz: Any) -> None:
    from catalogo_sintetico import FONTE_RFB, estabelecimento

    from raio_x.catalogo import publicar

    registros = [estabelecimento(n) for n in (CONHECIDO, AMBIGUO, *NOVOS)]
    publicar(raiz, estabelecimentos=registros, fonte_estabelecimentos=FONTE_RFB)


def preparar_workspace(arm: Any, ws: str) -> None:
    """Uma unidade conhecida e uma raiz com duas Companies (ambígua), só dados sintéticos."""
    from catalogo_sintetico import cnpj_sintetico

    from raio_x.empresas import ServicoEmpresas

    servico = ServicoEmpresas(arm.empresas)
    cnpj = cnpj_sintetico(CONHECIDO)
    empresa = servico.registrar_company(
        ws, "Empresa Sintética 0001", cnpj_raiz=cnpj[:8]
    )
    servico.registrar_estabelecimento(
        ws, empresa.entidade.company_id, cnpj_completo=cnpj
    )
    raiz = cnpj_sintetico(AMBIGUO)[:8]
    servico.registrar_company(ws, "Empresa Sintética 0002 A", cnpj_raiz=raiz)
    servico.registrar_company(ws, "Empresa Sintética 0002 B", cnpj_raiz=raiz)


def identidade(n: int) -> str:
    from catalogo_sintetico import cnpj_sintetico

    return f"cnpj:{cnpj_sintetico(n)}"


class Contador:
    """Gerador de ids determinístico, para os testes poderem citar o id de cada execução."""

    def __init__(self, prefixo: str = "id") -> None:
        self._n = 0
        self._prefixo = prefixo

    def __call__(self) -> str:
        self._n += 1
        return f"{self._prefixo}-{self._n:03d}"


def novo_servico(arm: Any, catalogo: Any, ws: str = WS_A, **sobre: Any) -> Any:
    """O `ServicoProspeccao` sobre o armazenamento e o catálogo sintéticos."""
    from contextlib import contextmanager
    from datetime import UTC, datetime

    from raio_x.catalogo import abrir
    from raio_x.discovery import AdaptadorCatalogo, Descobridor, ResolvedorDeEmpresas
    from raio_x.execucao.prospeccao import ServicoProspeccao

    @contextmanager
    def fabrica():
        with abrir(catalogo) as versao:
            yield Descobridor(
                [AdaptadorCatalogo(versao)], ResolvedorDeEmpresas(arm.empresas, ws)
            )

    args: dict[str, Any] = {
        "workspace_id": ws,
        "execucao": arm.execucao,
        "prospeccao": arm.prospeccao,
        "fabrica": fabrica,
        "agora": lambda: datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        "gerar_id": Contador(f"{ws}-g"),
    }
    args.update(sobre)
    return ServicoProspeccao(**args)
