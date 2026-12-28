"""Gatilhos que a 0020 (#539) troca de propósito.

Os testes de preservação das migrações anteriores comparam o resto, byte a byte. A lista é
conferida contra o banco em `persistencia_sqlite/test_exclusao_de_contato_gatilhos_539.py`.
"""

from __future__ import annotations

TROCADOS_PELA_0020 = frozenset(
    {
        "briefing_versao_imutavel_update",
        "claim_evidence_imutavel_update",
        "claim_evidence_ref_imutavel_update",
        "claim_imutavel_update",
        "claim_revision_imutavel_update",
        "confirmacao_de_site_desfeita_sem_update",
        "confirmacao_de_site_sem_update",
        "delivery_history_imutavel_update",
        "evidence_imutavel_update",
        "export_run_sem_update",
        "field_observation_imutavel_update",
        "gate_result_claim_imutavel_update",
        "gate_result_evidencia_imutavel_update",
        "grafo_acao_imutavel_update",
        "grafo_aresta_imutavel_update",
        "grafo_descarte_imutavel_update",
        "grafo_no_imutavel_update",
        "icp_ativacao_imutavel_update",
        "investigation_run_identidade_imutavel",
        "lead_list_imutavel_update",
        "list_membership_imutavel_update",
        "migracao_lead_imutavel_update",
        "oportunidade_claim_imutavel_update",
        "oportunidade_contraindicacao_imutavel_update",
        "oportunidade_fit_imutavel_update",
        "oportunidade_imutavel_update",
        "oportunidade_proposicao_imutavel_update",
        "prospecting_candidate_identidade_imutavel",
        "prospecting_run_identidade_imutavel",
        "qualification_imutavel_update",
        "qualification_policy_ativacao_imutavel_update",
        "ranking_policy_ativacao_imutavel_update",
        "registro_legado_imutavel_update",
        "run_event_imutavel_update",
        "work_item_identidade_imutavel",
    }
)


def sem_os_trocados(dump: set[str]) -> set[str]:
    """O `iterdump` sem o `CREATE TRIGGER` de cada gatilho que a 0020 troca."""
    return {
        linha
        for linha in dump
        if not (
            linha.startswith("CREATE TRIGGER ")
            and linha.split()[2] in TROCADOS_PELA_0020
        )
    }
