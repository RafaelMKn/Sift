"""`INSERT OR REPLACE` não troca registro imutável (#248). Só dados sintéticos (L-001).

A lista de gatilhos `BEFORE DELETE` é fixa (#267): gatilho removido, renomeado, movido ou novo faz
o teste falhar. Uma tabela nova entra em `GATILHOS_DE_DELETE` e ganha a linha em `LINHAS`.
"""

import sqlite3

import pytest

from raio_x.db.sqlite import (
    PASTA_MIGRACOES,
    ArmazenamentoSqlite,
    aplicar_migracoes,
)
from raio_x.erros import ErroPersistencia

WS = "ws-sintetico"
AGORA = "2026-01-15T12:00:00+00:00"
SHA = "a" * 64
GATES = (
    "identidade",
    "cadastro_ativo",
    "icp",
    "fit",
    "oportunidade",
    "contato",
    "abordagem",
    "bloqueios",
)


# Gatilho `BEFORE DELETE` -> tabela, nos dois arquivos.
GATILHOS_DE_DELETE = {
    "briefing_versao_imutavel_delete": "briefing_versao",
    "claim_evidence_imutavel_delete": "claim_evidence",
    "claim_evidence_ref_imutavel_delete": "claim_evidence_ref",
    "claim_imutavel_delete": "claim",
    "claim_revision_imutavel_delete": "claim_revision",
    "confirmacao_de_site_desfeita_sem_delete": "confirmacao_de_site_desfeita",
    "confirmacao_de_site_sem_delete": "confirmacao_de_site",
    "contact_block_imutavel_delete": "contact_block",
    "delivery_history_imutavel_delete": "delivery_history",
    "disjuntor_fonte_sem_delete": "disjuntor_fonte",
    "evidence_imutavel_delete": "evidence",
    "exclusao_de_contato_imutavel_delete": "exclusao_de_contato",
    "exclusao_de_contato_pagina_imutavel_delete": "exclusao_de_contato_pagina",
    "export_member_campo_imutavel_delete": "export_member_campo",
    "export_member_imutavel_delete": "export_member",
    "export_run_imutavel_delete": "export_run",
    "field_observation_imutavel_delete": "field_observation",
    "gate_result_claim_imutavel_delete": "gate_result_claim",
    "gate_result_evidencia_imutavel_delete": "gate_result_evidencia",
    "gate_result_imutavel_delete": "gate_result",
    "grafo_acao_imutavel_delete": "grafo_acao",
    "grafo_aresta_imutavel_delete": "grafo_aresta",
    "grafo_descarte_imutavel_delete": "grafo_descarte",
    "grafo_no_imutavel_delete": "grafo_no",
    "icp_ativacao_imutavel_delete": "icp_ativacao",
    "icp_imutavel_delete": "icp",
    "investigation_run_sem_delete": "investigation_run",
    "lead_list_imutavel_delete": "lead_list",
    "list_membership_evento_imutavel_delete": "list_membership_evento",
    "list_membership_imutavel_delete": "list_membership",
    "migracao_lead_imutavel_delete": "migracao_lead",
    "oportunidade_claim_evidencia_imutavel_delete": "oportunidade_claim_evidencia",
    "oportunidade_claim_imutavel_delete": "oportunidade_claim",
    "oportunidade_contraindicacao_claim_imutavel_delete": "oportunidade_contraindicacao_claim",
    "oportunidade_contraindicacao_imutavel_delete": "oportunidade_contraindicacao",
    "oportunidade_fit_criterio_imutavel_delete": "oportunidade_fit_criterio",
    "oportunidade_fit_evidencia_imutavel_delete": "oportunidade_fit_evidencia",
    "oportunidade_fit_imutavel_delete": "oportunidade_fit",
    "oportunidade_imutavel_delete": "oportunidade",
    "oportunidade_proposicao_imutavel_delete": "oportunidade_proposicao",
    "oportunidade_vigencia_imutavel_delete": "oportunidade_vigencia",
    "orcamento_gasto_imutavel_delete": "orcamento_gasto",
    "orcamento_sem_delete": "orcamento",
    "orcamento_violacao_imutavel_delete": "orcamento_violacao",
    "posse_orquestrador_sem_delete": "posse_orquestrador",
    "prospecting_candidate_nao_apaga": "prospecting_candidate",
    "prospecting_run_nao_apaga": "prospecting_run",
    "qualification_execucao_imutavel_delete": "qualification_execucao",
    "qualification_imutavel_delete": "qualification",
    "qualification_policy_ativacao_imutavel_delete": "qualification_policy_ativacao",
    "qualification_policy_imutavel_delete": "qualification_policy",
    "qualification_vigencia_imutavel_delete": "qualification_vigencia",
    "ranking_policy_imutavel_delete": "ranking_policy",
    "ranking_policy_ativacao_imutavel_delete": "ranking_policy_ativacao",
    "ranking_result_imutavel_delete": "ranking_result",
    "ranking_item_imutavel_delete": "ranking_item",
    "ranking_vigencia_imutavel_delete": "ranking_vigencia",
    "registro_legado_imutavel_delete": "registro_legado",
    "run_event_imutavel_delete": "run_event",
    "snapshot_imutavel_delete": "snapshot",
    "work_item_sem_delete": "work_item",
}

TABELAS_IMUTAVEIS = sorted(set(GATILHOS_DE_DELETE.values()))


@pytest.fixture
def esquema():
    """Os dois arquivos, em memória e já migrados."""
    conexoes = []
    for pasta in ("transacional", "snapshots"):
        conexao = sqlite3.connect(":memory:", isolation_level=None)
        aplicar_migracoes(conexao, PASTA_MIGRACOES / pasta)
        conexoes.append(conexao)
    yield conexoes
    for conexao in conexoes:
        conexao.close()


def _gatilhos_de_delete(conexoes: list[sqlite3.Connection]) -> dict[str, str]:
    return {
        nome: tabela
        for conexao in conexoes
        for nome, tabela, sql in conexao.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'"
        )
        if "BEFORE DELETE ON" in " ".join(sql.upper().split())
    }


def _conferir_gatilhos(conexoes: list[sqlite3.Connection]) -> None:
    assert _gatilhos_de_delete(conexoes) == GATILHOS_DE_DELETE


_RECURSO = {"recurso_tipo": "dominio", "recurso_valor": "example.com"}
_EXECUCAO = {"investigation_run_id": "run-1"}
_ANALISE = {"oportunidade_id": "op-1"}
_ICP = {"icp_id": "icp-1", "versao": 1}
_POLITICA = {"policy_id": "pol-1", "versao": 1}
_QUALIFICACAO = {"qualification_id": "q-1"}
_NO = {"tipo": "dominio", "valor": "example.com", "criado_em": AGORA}

# Na ordem das chaves estrangeiras. `None` no lugar da troca: tabela que só serve de apoio.
LINHAS: list[tuple[str, dict[str, object], dict[str, object] | None]] = [
    (
        "resource_identity",
        {"tipo": "dominio", "valor_canonico": "example.com", "criado_em": AGORA},
        None,
    ),
    (
        "source_occurrence",
        {
            "occurrence_id": "oc-1",
            **_RECURSO,
            "fonte": "site",
            "referencia_de_origem": "https://example.com/",
            "execucao": "exec-1",
            "politica_fonte": "livre",
            "criado_em": AGORA,
        },
        None,
    ),
    (
        "snapshot",
        {
            "snapshot_id": "snap-1",
            "occurrence_id": "oc-1",
            "sha256": SHA,
            "tamanho": 10,
            "capturado_em": AGORA,
            "criado_em": AGORA,
        },
        {"tamanho": 11},
    ),
    (
        "field_observation",
        {
            "observation_id": "obs-1",
            "snapshot_id": "snap-1",
            "occurrence_id": "oc-1",
            **_RECURSO,
            "campo": "horario",
            "valor": "9h",
            "politica_fonte": "livre",
            "versao_extracao": "1",
            "lido_em": AGORA,
            "registrado_em": AGORA,
        },
        {"valor": "10h"},
    ),
    (
        "company",
        {"company_id": "c-1", "nome": "Empresa Sintética", "criado_em": AGORA},
        None,
    ),
    (
        "migracao_lead",
        {
            "origem": "raiz",
            "id_legado": "1",
            "tipo_origem": "raiz",
            "company_id": "c-1",
            "migrado_em": AGORA,
        },
        {"dominio_legado": "example.org"},
    ),
    (
        "registro_legado",
        {
            "origem": "raiz",
            "id_legado": "1",
            "rodada_id": "r-1",
            "registro": "{}",
            "sha256": SHA,
            "migrado_em": AGORA,
        },
        {"registro": "[]"},
    ),
    (
        "evidence",
        {
            "evidence_id": "ev-1",
            "snapshot_id": "snap-1",
            "trecho": "trecho sintético",
            "tipo": "observado",
            "url_origem": "https://example.com/",
            "coletado_em": AGORA,
            "registrado_em": AGORA,
        },
        {"url_origem": "https://example.org/"},
    ),
    (
        "investigation_run",
        {
            **_EXECUCAO,
            "estado": "na_fila",
            "tipo_origem": "avulsa",
            "criada_em": AGORA,
        },
        {"criada_em": "2026-01-16T12:00:00+00:00"},
    ),
    (
        "work_item",
        {
            "work_item_id": "wi-1",
            **_EXECUCAO,
            "acao": "coletar",
            "recurso": "dominio:example.com",
            "escopo": "site",
            "estado": "pendente",
            "tentativas": 0,
            "limite_tentativas": 3,
            "criado_em": AGORA,
            "atualizado_em": AGORA,
        },
        {"limite_tentativas": 9},
    ),
    (
        "run_event",
        {
            "event_id": "evt-1",
            "tipo_execucao": "investigation_run",
            "execucao_id": "run-1",
            "sequencia": 1,
            "ts": AGORA,
            "evento": "criada",
            "carga": "{}",
        },
        # A sequência seguinte passa no gatilho de inserção; o conflito fica no `event_id`.
        {"sequencia": 2},
    ),
    (
        "prospecting_run",
        {
            "prospecting_run_id": "p-1",
            "estado": "previa_pronta",
            "plano_sha256": SHA,
            "plano": "{}",
            "impressao": "a" * 16,
            "versoes": "[]",
            "contagens": "{}",
            "recusas": "[]",
            "avisos": "[]",
            "orcamento_esgotado": 0,
            "total_candidatos": 1,
            "total_ambiguos": 0,
            "criada_em": AGORA,
        },
        {"impressao": "b" * 16},
    ),
    (
        "prospecting_candidate",
        {
            "prospecting_run_id": "p-1",
            "grupo": "candidato",
            "posicao": 0,
            "identidade": "dominio:example.com",
            "dados": "{}",
            "selecionado": 0,
        },
        {"dados": '{"nome": "outro"}'},
    ),
    ("grafo_no", {**_EXECUCAO, **_NO}, {"criado_em": "2026-01-16T12:00:00+00:00"}),
    ("grafo_no", {**_EXECUCAO, **_NO, "valor": "example.org"}, None),
    (
        "grafo_aresta",
        {
            **_EXECUCAO,
            "relacao": "links_to",
            "de_tipo": "dominio",
            "de_valor": "example.com",
            "para_tipo": "dominio",
            "para_valor": "example.org",
            "origem_adaptador": "sintetico",
            "origem_fonte": "site",
            "origem_recurso_tipo": "dominio",
            "origem_recurso_valor": "example.com",
            "evidence_id": "ev-1",
            "escopo": "site",
            "identidades": "[]",
            "criada_em": AGORA,
        },
        {"criada_em": "2026-01-16T12:00:00+00:00"},
    ),
    (
        "grafo_acao",
        {
            **_EXECUCAO,
            "acao": "coletar",
            **_RECURSO,
            "escopo": "site",
            "adaptador": "sintetico",
            "work_item_id": "wi-1",
            "criada_em": AGORA,
        },
        {"adaptador": "outro"},
    ),
    (
        "grafo_descarte",
        {
            **_EXECUCAO,
            "decisao": "negada",
            "codigo": "fora_do_escopo",
            "recurso_tipo": "dominio",
            "recurso_sha256": SHA,
            "criado_em": AGORA,
        },
        {"criado_em": "2026-01-16T12:00:00+00:00"},
    ),
    (
        "claim",
        {
            "claim_id": "cl-1",
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "campo": "horario",
            "valor": "9h",
            "dimensao": "comercial",
            "natureza": "fato",
            "criado_em": AGORA,
        },
        {"valor": "10h"},
    ),
    (
        "claim_evidence",
        {
            "evidence_id": "ce-1",
            "snapshot_id": "snap-1",
            "url_origem": "https://example.com/",
            "coletada_em": AGORA,
            "tipo": "observado",
            "trecho": "trecho sintético",
            "trecho_sha256": SHA,
            "restrita": 0,
            "criado_em": AGORA,
        },
        {"trecho": "outro trecho"},
    ),
    (
        "claim_evidence_ref",
        {
            "claim_id": "cl-1",
            "evidence_id": "ce-1",
            "relevancia": "sustenta",
            "metodo": "nenhum",
            "criado_em": AGORA,
        },
        {"relevancia": "nao_sustenta"},
    ),
    (
        "claim_revision",
        {
            "claim_id": "cl-1",
            "versao": 2,
            "revisor": "revisora-1",
            "motivo": "ajuste",
            "valor_corrigido": "10h",
            "revisado_em": AGORA,
        },
        {"valor_corrigido": "11h"},
    ),
    (
        "orcamento",
        {
            "orcamento_id": "orc-1",
            "limite_acoes": 1,
            "limite_ms": 1,
            "limite_bytes": 1,
            "limite_tokens": 1,
            "criado_em": AGORA,
        },
        {"limite_acoes": 9},
    ),
    (
        "orcamento_gasto",
        {
            "orcamento_id": "orc-1",
            "reserva_id": 1,
            "dono": "run-1",
            "gasto_acoes": 2,
            "gasto_ms": 0,
            "gasto_bytes": 0,
            "gasto_tokens": 0,
            "confirmado_em": AGORA,
        },
        {"gasto_ms": 1},
    ),
    (
        "orcamento_violacao",
        {
            "orcamento_id": "orc-1",
            "reserva_id": 1,
            "dimensao": "acoes",
            "reservado": 1,
            "gasto": 2,
            "registrada_em": AGORA,
        },
        {"gasto": 3},
    ),
    ("disjuntor_fonte", {"fonte": "site", "falhas": 1, "geracao": 0}, {"falhas": 0}),
    (
        "posse_orquestrador",
        {"investigation_run_id": "run-1", "geracao": 2, "expira_us": 0},
        {"geracao": 1},
    ),
    (
        "oportunidade",
        {
            **_ANALISE,
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "oferta_id": "o-1",
            "oferta_sha256": SHA,
            "chave_de_entrada": SHA,
            "chave_da_ia": "sem_ia",
            "versao_regras": "1",
            "estado": "contraindicada",
            "motivos": "[]",
            "criada_em": AGORA,
            "conteudo_sha256": SHA,
        },
        {"estado": "pendente"},
    ),
    (
        "oportunidade_fit",
        {
            **_ANALISE,
            "estado": "pontuado",
            "nota": 7,
            "chave_do_fit": SHA,
            "codigo": "calculado",
        },
        {"nota": 10},
    ),
    ("oportunidade_fit_evidencia", {**_ANALISE, "evidence_id": "ce-1"}, {}),
    (
        "oportunidade_fit_criterio",
        {
            **_ANALISE,
            "posicao": 1,
            "criterio": "Atende por telefone.",
            "situacao": "atende",
            "evidence_id": "ce-1",
        },
        {"situacao": "nao_atende"},
    ),
    (
        "oportunidade_proposicao",
        {**_ANALISE, "codigo": "proposta", "condicoes": "[]"},
        {"hipotese": "Outra."},
    ),
    (
        "oportunidade_claim",
        {
            **_ANALISE,
            "claim_id": "cl-1",
            "papel": "contraindicacao",
            "marca": SHA,
            "citado": 1,
        },
        {"citado": 0},
    ),
    (
        "oportunidade_claim_evidencia",
        {**_ANALISE, "claim_id": "cl-1", "evidence_id": "ce-1"},
        {},
    ),
    (
        "oportunidade_contraindicacao",
        {**_ANALISE, "posicao": 0, "descricao": "Já resolvido."},
        {"descricao": "Outra."},
    ),
    (
        "oportunidade_contraindicacao_claim",
        {**_ANALISE, "posicao": 0, "claim_id": "cl-1"},
        {},
    ),
    (
        "oportunidade_vigencia",
        {**_ANALISE, "sequencia": 1, "em": AGORA},
        {"em": "outra"},
    ),
    (
        "briefing_versao",
        {
            **_ANALISE,
            "versao": 2,
            "autor": "revisora-1",
            "motivo": "ajuste",
            "texto_da_pessoa": "Texto sintético.",
            "em": AGORA,
            "conteudo_sha256": SHA,
        },
        {"texto_da_pessoa": "Outro."},
    ),
    (
        "icp",
        {
            **_ICP,
            "obrigatorios": '["a"]',
            "impeditivos": "[]",
            "opcionais": "[]",
            "criado_em": AGORA,
        },
        {"obrigatorios": '["b"]'},
    ),
    (
        "qualification_policy",
        {**_POLITICA, "limiar_de_fit": 7, "criado_em": AGORA},
        {"limiar_de_fit": 1},
    ),
    (
        "icp_ativacao",
        {**_ICP, "sequencia": 1, "autor": "revisora-1", "em": AGORA},
        {"autor": "outra"},
    ),
    (
        "qualification_policy_ativacao",
        {**_POLITICA, "sequencia": 1, "autor": "revisora-1", "em": AGORA},
        {"autor": "outra"},
    ),
    *(
        (
            "gate_result",
            {
                **_QUALIFICACAO,
                "gate_result_id": f"g-{gate}",
                "gate": gate,
                "resultado": "desconhecido",
                "codigo": "sem_dado",
            },
            {"resultado": "passou", "codigo": "atendido"},
        )
        for gate in GATES
    ),
    (
        "gate_result_claim",
        {"gate_result_id": "g-contato", "claim_id": "cl-1", "marca": SHA},
        {"marca": "b" * 64},
    ),
    (
        "gate_result_evidencia",
        {"gate_result_id": "g-fit", "evidence_id": "ce-1", "marca": SHA},
        {"marca": "b" * 64},
    ),
    (
        "qualification",
        {
            **_QUALIFICACAO,
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "oferta_id": "o-1",
            "icp_id": "icp-1",
            "icp_versao": 1,
            "policy_id": "pol-1",
            "policy_versao": 1,
            "chave_da_entrada": SHA,
            "estado": "pending",
            "criada_em": AGORA,
            "valida_ate": AGORA,
            "conteudo_sha256": SHA,
        },
        {"estado": "actionable"},
    ),
    (
        "qualification_vigencia",
        {**_QUALIFICACAO, "sequencia": 1, "em": AGORA},
        {"em": "2026-01-02T00:00:00+00:00"},
    ),
    (
        "qualification_execucao",
        {**_QUALIFICACAO, "investigation_run_id": "run-1", "em": AGORA},
        {"em": "2026-01-02T00:00:00+00:00"},
    ),
    (
        "lead_list",
        {"list_id": "l-1", "oferta_id": "o-1", "nome": "Lista", "criada_em": AGORA},
        {"nome": "Outra"},
    ),
    (
        "list_membership",
        {
            "membership_id": "m-1",
            "list_id": "l-1",
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "oferta_id": "o-1",
            "escopo": "geral",
        },
        {"membership_id": "m-2"},
    ),
    (
        "list_membership_evento",
        {
            "membership_id": "m-1",
            "sequencia": 1,
            "presente": 1,
            "motivo": "selecao",
            "em": AGORA,
        },
        {"motivo": "inclusao_manual"},
    ),
    (
        "delivery_history",
        {
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "oferta_id": "o-1",
            "escopo": "geral",
            "entregue_em": AGORA,
        },
        {"entregue_em": "2026-01-16T12:00:00+00:00"},
    ),
    (
        "contact_block",
        {
            "bloqueio_id": "b-1",
            "tipo": "dominio",
            "valor": "example.com",
            "motivo": "reclamacao",
            "criado_em": AGORA,
            "criado_por": "revisora-1",
        },
        {"motivo": "contato_errado"},
    ),
    # Uma segunda qualificação, `actionable`, para o item do ranking (0015).
    *(
        (
            "gate_result",
            {
                "qualification_id": "q-2",
                "gate_result_id": f"g2-{gate}",
                "gate": gate,
                "resultado": "passou",
                "codigo": "atendido",
            },
            None,
        )
        for gate in GATES
    ),
    # Gate `passou` precisa de referência, menos o de bloqueios.
    *(
        (
            "gate_result_claim",
            {"gate_result_id": f"g2-{gate}", "claim_id": "cl-1", "marca": SHA},
            None,
        )
        for gate in GATES
        if gate != "bloqueios"
    ),
    (
        "qualification",
        {
            "qualification_id": "q-2",
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "oferta_id": "o-1",
            "icp_id": "icp-1",
            "icp_versao": 1,
            "policy_id": "pol-1",
            "policy_versao": 1,
            "chave_da_entrada": "b" * 64,
            "estado": "actionable",
            "criada_em": AGORA,
            "valida_ate": AGORA,
            "conteudo_sha256": SHA,
        },
        None,
    ),
    (
        "ranking_policy",
        {
            "policy_id": "pesos",
            "versao": 1,
            "fit": 40,
            "icp_opcional": 25,
            "forca_da_oportunidade": 20,
            "cobertura": 15,
            "criado_em": AGORA,
        },
        {"fit": 41, "cobertura": 14},
    ),
    (
        "ranking_policy_ativacao",
        {
            "sequencia": 1,
            "policy_id": "pesos",
            "versao": 1,
            "autor": "sistema",
            "em": AGORA,
        },
        {"autor": "outra"},
    ),
    (
        "ranking_item",
        {
            "ranking_id": "rk-1",
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "qualification_id": "q-2",
            "posicao": 1,
            "incompleto": 0,
            "pontos": "1.0000",
            "nota": "1.00",
            "contribuicoes": "[]",
        },
        {"nota": "2.00"},
    ),
    (
        "ranking_result",
        {
            "ranking_id": "rk-1",
            "oferta_id": "o-1",
            "chave_da_coorte": SHA,
            "policy_id": "pesos",
            "versao": 1,
            "icp_id": "icp-1",
            "icp_versao": 1,
            "icp_tem_opcional": 0,
            "qualificacao_policy_id": "pol-1",
            "qualificacao_policy_versao": 1,
            "criado_em": AGORA,
            "conteudo_sha256": SHA,
        },
        {"chave_da_coorte": "b" * 64},
    ),
    (
        "ranking_vigencia",
        {"sequencia": 1, "ranking_id": "rk-1", "em": AGORA},
        {"em": "2026-01-02T00:00:00+00:00"},
    ),
    (
        "export_run",
        {
            "export_id": "x-1",
            "finalidade": "revisao_interna",
            "direitos": "contato_institucional",
            "versao_das_colunas": 1,
            "incluidos": 1,
            "excluidos": 0,
            "campos_omitidos": 0,
            "criado_em": AGORA,
            "criado_por": "revisora-1",
        },
        {"criado_por": "revisora-2"},
    ),
    (
        "export_member",
        {
            "export_id": "x-1",
            "ordem": 1,
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "oferta_id": "o-1",
        },
        {"oferta_id": "o-2"},
    ),
    (
        "export_member_campo",
        {"export_id": "x-1", "ordem": 1, "sequencia": 1, "campo": "nome"},
        {"campo": "cnpj"},
    ),
    ("company", {"company_id": "emp-1", "nome": "Empresa", "criado_em": AGORA}, None),
    (
        "establishment",
        {
            "establishment_id": "est-1",
            "company_id": "emp-1",
            "cnpj_completo": "11222333000181",
            "endereco": "Rua Exemplo, 1",
            "criado_em": AGORA,
        },
        None,
    ),
    (
        "confirmacao_de_site",
        {
            "establishment_id": "est-1",
            "dominio": "example.com",
            "ordem": 1,
            "confirmacao_id": "conf-1",
            "evidence_id": "ce-1",
            "confirmado_por": "pessoa-1",
            "motivo": "motivo sintético",
            "criado_em": AGORA,
            "leitura": "inv-1",
        },
        {"motivo": "outro"},
    ),
    (
        "confirmacao_de_site_desfeita",
        {
            "confirmacao_id": "conf-1",
            "desfeito_por": "pessoa-1",
            "motivo": "motivo sintético",
            "criado_em": AGORA,
        },
        {"motivo": "outro"},
    ),
    (
        "exclusao_de_contato",
        {
            "exclusao_id": "excl-1",
            "alvo_tipo": "company",
            "alvo_id": "c-1",
            "autor": "pessoa-1",
            "criada_em": AGORA,
            "concluida_em": AGORA,
        },
        {"autor": "pessoa-2"},
    ),
    ("exclusao_de_contato_pagina", {"exclusao_id": "excl-1", "sha256": SHA}, {}),
]


def _inserir(
    conexao: sqlite3.Connection,
    tabela: str,
    linha: dict[str, object],
    verbo: str = "INSERT",
) -> None:
    colunas = ", ".join(linha)
    marcas = ", ".join("?" * len(linha))
    conexao.execute(
        f"{verbo} INTO {tabela} ({colunas}) VALUES ({marcas})",  # noqa: S608 — nomes fixos do teste.
        tuple(linha.values()),
    )


def _todas(conexao: sqlite3.Connection, tabela: str) -> list[tuple[object, ...]]:
    return conexao.execute(f"SELECT * FROM {tabela} ORDER BY 1, 2").fetchall()  # noqa: S608


@pytest.fixture
def pasta(tmp_path):
    # Uma transação só: os gates entram antes da qualificação que os fecha (0013).
    with ArmazenamentoSqlite.abrir(tmp_path) as arm, arm.transacao_unica():
        for tabela, linha, _ in LINHAS:
            _inserir(arm.tx, tabela, {"workspace_id": WS, **linha})
    return tmp_path


@pytest.mark.parametrize("tabela", TABELAS_IMUTAVEIS)
def test_issue_248_insert_or_replace_recusado_em_tabela_imutavel(pasta, tabela):
    linha, troca = next(
        (linha, troca)
        for nome, linha, troca in LINHAS
        if nome == tabela and troca is not None
    )
    # Reabre um banco que já existe: o PRAGMA é da conexão, não do arquivo.
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        antes = _todas(arm.tx, tabela)
        for _ in range(2):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                _inserir(
                    arm.tx,
                    tabela,
                    {"workspace_id": WS, **linha, **troca},
                    "INSERT OR REPLACE",
                )
            assert _todas(arm.tx, tabela) == antes


def test_issue_267_banco_integro_tem_os_gatilhos_esperados(esquema):
    _conferir_gatilhos(esquema)


@pytest.mark.parametrize("renomear", [False, True], ids=["removido", "renomeado"])
@pytest.mark.parametrize("gatilho", sorted(GATILHOS_DE_DELETE))
def test_issue_267_gatilho_removido_ou_renomeado_e_percebido(
    esquema, gatilho, renomear
):
    tx = esquema[0]
    (sql,) = tx.execute(
        "SELECT sql FROM sqlite_master WHERE name = ?", (gatilho,)
    ).fetchone()
    tx.execute(f"DROP TRIGGER {gatilho}")
    if renomear:
        tx.execute(sql.replace(gatilho, f"{gatilho}_outro", 1))
    with pytest.raises(AssertionError):
        _conferir_gatilhos(esquema)


def test_issue_248_replace_por_chave_unica_secundaria_recusado(pasta):
    """Chave primária nova e a mesma `UNIQUE`: o REPLACE apagaria a linha antiga."""
    linha = next(linha for nome, linha, _ in LINHAS if nome == "evidence")
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        antes = _todas(arm.tx, "evidence")
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            _inserir(
                arm.tx,
                "evidence",
                {"workspace_id": WS, **linha, "evidence_id": "ev-2"},
                "INSERT OR REPLACE",
            )
        assert _todas(arm.tx, "evidence") == antes


def test_issue_248_recusa_desfaz_a_transacao_unica(pasta):
    linha = next(linha for nome, linha, _ in LINHAS if nome == "claim")
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        antes = _todas(arm.tx, "claim")
        with pytest.raises(ErroPersistencia), arm.transacao_unica():
            _inserir(arm.tx, "claim", {"workspace_id": WS, **linha, "claim_id": "cl-2"})
            _inserir(
                arm.tx, "claim", {"workspace_id": WS, **linha}, "INSERT OR REPLACE"
            )
        assert _todas(arm.tx, "claim") == antes


def test_issue_248_replace_em_tabela_mutavel_segue_funcionando(pasta):
    oferta = {"workspace_id": WS, "oferta_id": "o-1", "migrado_em": AGORA}
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        _inserir(arm.tx, "oferta", {**oferta, "registro": "{}"})
        _inserir(arm.tx, "oferta", {**oferta, "registro": "[]"}, "INSERT OR REPLACE")
        assert arm.tx.execute("SELECT registro FROM oferta").fetchall() == [("[]",)]


def test_issue_248_recursive_triggers_ligado_nas_duas_conexoes(tmp_path):
    for _ in range(2):  # banco novo e banco existente
        with ArmazenamentoSqlite.abrir(tmp_path) as arm:
            for conexao in (arm.tx, arm.snap):
                assert conexao.execute("PRAGMA recursive_triggers").fetchone() == (1,)
