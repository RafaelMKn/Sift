"""Um banco do Beta que cresceu versão a versão, com ao menos uma linha em cada tabela (#323).

`LINHAS` diz o que gravar logo depois de cada migração, no formato que a tabela tinha naquela versão.
Assim as migrações seguintes rodam sobre dados, como num banco que passou por todas as versões.
Migração nova que cria tabela: acrescente aqui uma linha sintética, na versão dela.

Só dados sintéticos (domínios reservados e CNPJs de `sinteticos`).
"""

import hashlib
import json
import shutil
import sqlite3
import zlib
from pathlib import Path

from sinteticos import CNPJ_MATRIZ, CNPJ_RAIZ_NORTE_SUL, INICIO

from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite

PASTA_REAL = banco.PASTA_MIGRACOES
PASTAS = ("transacional", "snapshots")
WS = "ws-bateria"
EM = INICIO.isoformat()
DEPOIS = "2026-12-01T12:05:00+00:00"
PAGINA = "<html><body>Contato sintético: açaí, 日本 e 🙂</body></html>".encode()
SHA_PAGINA = hashlib.sha256(PAGINA).hexdigest()
SITE = "example.com"
URL = f"https://{SITE}/contato"
# Texto que uma cópia por texto (e não por página) estragaria: aspas, quebras de linha e acentos.
TEXTO = "linha 1\nlinha 2\r\n\t'aspas' \"duplas\"; ação 🙂"


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


# A restauração reaplica a retenção de 90 dias (#353) com o relógio de agora: a página que fica
# guardada precisa de uma coleta que não vença, senão o teste passa a reprovar com o tempo.
COLETA_QUE_NAO_VENCE = "2099-01-01T12:00:00+00:00"

# Uma página já descartada: a referência continua, o conteúdo não, e o comprovante confere.
SHA_DESCARTADA = _sha("página descartada sintética")
COLETA_ANTIGA = "2026-01-01T12:00:00+00:00"
DESCARTADA_EM = "2026-06-01T12:00:00+00:00"
_PROVA_DA_REFERENCIA = hashlib.sha256(json.dumps([WS, SHA_DESCARTADA]).encode())
_PROVA_DA_REFERENCIA.update(
    json.dumps(["snap-descartado", "oco-1", 1, COLETA_ANTIGA, "site"]).encode()
)
COMPROVANTE = _sha(f"{_PROVA_DA_REFERENCIA.hexdigest()}:{DESCARTADA_EM}")

Linha = tuple[str, dict[str, object]]

_RECURSO = {"recurso_tipo": "dominio", "recurso_valor": SITE}
_NO_SITE = {"investigation_run_id": "exec-avulsa", "tipo": "dominio", "valor": SITE}
_NO_CNPJ = {
    "investigation_run_id": "exec-avulsa",
    "tipo": "cnpj",
    "valor": CNPJ_MATRIZ,
}

_FUNDACAO: list[Linha] = [
    (
        "company",
        {
            "company_id": "emp-1",
            "nome": f"Empresa Exemplo {TEXTO}",
            "cnpj_raiz": CNPJ_RAIZ_NORTE_SUL,
            "criado_em": EM,
        },
    ),
    (
        "company",
        {"company_id": "emp-2", "nome": "Sem CNPJ", "cnpj_raiz": None, "criado_em": EM},
    ),
    (
        "establishment",
        {
            "establishment_id": "est-1",
            "company_id": "emp-1",
            "cnpj_completo": CNPJ_MATRIZ,
            "endereco": "Rua Exemplo, 1",
            "criado_em": EM,
        },
    ),
    (
        "alias",
        {
            "alias_id": "alias-1",
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "nome": "Exemplo",
            "nome_normalizado": "exemplo",
            "origem": "site",
            "criado_em": EM,
        },
    ),
    (
        "resource_identity",
        {"tipo": "dominio", "valor_canonico": SITE, "criado_em": EM},
    ),
    (
        "source_occurrence",
        {
            "occurrence_id": "oco-1",
            **_RECURSO,
            "fonte": "site",
            "referencia_de_origem": URL,
            "execucao": "exec-1",
            "politica_fonte": "politica-v1",
            "criado_em": EM,
        },
    ),
    (
        "snapshot",
        {
            "snapshot_id": "snap-1",
            "occurrence_id": "oco-1",
            "sha256": SHA_PAGINA,
            "tamanho": len(PAGINA),
            "capturado_em": COLETA_QUE_NAO_VENCE,
            "criado_em": EM,
        },
    ),
    (
        "field_observation",
        {
            "observation_id": "obs-1",
            "snapshot_id": "snap-1",
            "occurrence_id": "oco-1",
            **_RECURSO,
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "campo": "telefone",
            "valor": "(11) 5555-0101",
            "politica_fonte": "politica-v1",
            "versao_extracao": "1",
            "lido_em": EM,
            "registrado_em": EM,
        },
    ),
]

_MIGRACAO_BETA: list[Linha] = [
    (
        "lote_legado",
        {"lote_id": "l-1", "registro": '{"lote": 1}', "ativo": 1, "migrado_em": EM},
    ),
    ("oferta", {"oferta_id": "of-1", "registro": '{"nome": "x"}', "migrado_em": EM}),
    (
        "migracao_lead",
        {
            "origem": "lotes/l-1",
            "id_legado": "1",
            "tipo_origem": "lote",
            "lote_id": "l-1",
            "company_id": "emp-1",
            "dominio_legado": SITE,
            "arquivo_markdown": None,
            "migrado_em": EM,
        },
    ),
    # Sem `estado` nem `tipo_origem`: é a forma da 0002, que a 0003 refaz como 'migrada'.
    (
        "investigation_run",
        {
            "investigation_run_id": "exec-migrada",
            "origem": "lotes/l-1",
            "id_legado": "1",
            "rodada_id": "rodada-1",
            "iniciada_em": EM,
            "versao_codigo": "0.1.0",
            "migrado_em": EM,
        },
    ),
    (
        "registro_legado",
        {
            "origem": "lotes/l-1",
            "id_legado": "1",
            "rodada_id": "rodada-1",
            "registro": TEXTO,
            "sha256": _sha(TEXTO),
            "migrado_em": EM,
        },
    ),
    (
        "evidence",
        {
            "evidence_id": "ev-1",
            "snapshot_id": "snap-1",
            "trecho": TEXTO,
            "tipo": "observado",
            "url_origem": URL,
            "coletado_em": EM,
            "registrado_em": EM,
        },
    ),
]

_EXECUCAO: list[Linha] = [
    (
        "investigation_run",
        {
            "investigation_run_id": "exec-avulsa",
            "estado": "rodando",
            "tipo_origem": "avulsa",
            "iniciada_em": EM,
            "criada_em": EM,
        },
    ),
    (
        "work_item",
        {
            "work_item_id": "item-1",
            "investigation_run_id": "exec-avulsa",
            "acao": "abrir_site",
            "recurso": f"dominio:{SITE}",
            "escopo": "pagina",
            "estado": "em_execucao",
            "tentativas": 1,
            "limite_tentativas": 3,
            "dono": "processo-1",
            "lease_expira_em": DEPOIS,
            "checkpoint": '{"pagina": 2}',
            "resultado_parcial": json.dumps({"texto": TEXTO}),
            "criado_em": EM,
            "atualizado_em": EM,
        },
    ),
    *(
        (
            "run_event",
            {
                "event_id": f"evento-{n}",
                "tipo_execucao": "investigation_run",
                "execucao_id": "exec-avulsa",
                "sequencia": n,
                "ts": EM,
                "evento": "item_iniciado",
                "carga": json.dumps({"n": n}),
            },
        )
        for n in (1, 2)
    ),
]

_PROSPECCAO: list[Linha] = [
    (
        "prospecting_run",
        {
            "prospecting_run_id": "prosp-1",
            "estado": "previa_pronta",
            "plano_sha256": _sha("{}"),
            "plano": "{}",
            "impressao": "0123456789abcdef",
            "versoes": "[]",
            "contagens": "{}",
            "recusas": "[]",
            "avisos": "[]",
            "orcamento_esgotado": 0,
            "total_candidatos": 1,
            "total_ambiguos": 0,
            "criada_em": EM,
        },
    ),
    (
        "prospecting_candidate",
        {
            "prospecting_run_id": "prosp-1",
            "grupo": "candidato",
            "posicao": 0,
            "identidade": f"cnpj:{CNPJ_MATRIZ}",
            "dados": json.dumps({"nome": "Empresa Exemplo"}),
        },
    ),
    (
        "investigation_run",
        {
            "investigation_run_id": "exec-prospeccao",
            "estado": "na_fila",
            "tipo_origem": "prospeccao",
            "prospecting_run_id": "prosp-1",
            "criada_em": EM,
        },
    ),
]

_GRAFO: list[Linha] = [
    ("grafo_no", {**_NO_SITE, "criado_em": EM}),
    ("grafo_no", {**_NO_CNPJ, "criado_em": EM}),
    (
        "grafo_aresta",
        {
            "investigation_run_id": "exec-avulsa",
            "relacao": "declara",
            "de_tipo": "dominio",
            "de_valor": SITE,
            "para_tipo": "cnpj",
            "para_valor": CNPJ_MATRIZ,
            "origem_adaptador": "site",
            "origem_fonte": "site",
            "origem_recurso_tipo": "dominio",
            "origem_recurso_valor": SITE,
            "evidence_id": "ev-1",
            "escopo": "pagina",
            "identidades": "[]",
            "criada_em": EM,
        },
    ),
    (
        "grafo_acao",
        {
            "investigation_run_id": "exec-avulsa",
            "acao": "abrir_site",
            **_RECURSO,
            "escopo": "pagina",
            "adaptador": "site",
            "work_item_id": "item-1",
            "criada_em": EM,
        },
    ),
    (
        "grafo_descarte",
        {
            "investigation_run_id": "exec-avulsa",
            "decisao": "negada",
            "codigo": "host_privado",
            "recurso_tipo": "url_canonica",
            "recurso_sha256": _sha("recurso negado"),
            "criado_em": EM,
        },
    ),
]

_LOTES: list[Linha] = [
    (
        "lote",
        {
            "lote_id": "lote-1",
            "arquivo_original": "leads.csv",
            "criado_em": EM,
            "terminado_em": DEPOIS,
            "total_urls": 2,
            "ignoradas": 0,
            "coluna_url": "url",
            "estado": "concluido",
            "tarefa_id": "exec-avulsa",
            "pasta": "lotes/lote-1",
        },
    ),
    ("lote_ativo", {"lote_id": "lote-1", "importado_em": EM}),
]

_EVIDENCIAS: list[Linha] = [
    (
        "claim",
        {
            "claim_id": "claim-1",
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "campo": "telefone",
            "valor": "(11) 5555-0101",
            "dimensao": "comercial",
            "natureza": "fato",
            "criado_em": EM,
        },
    ),
    (
        "claim_evidence",
        {
            "evidence_id": "cev-1",
            "snapshot_id": "snap-1",
            "observation_id": "obs-1",
            "url_origem": URL,
            "coletada_em": EM,
            "tipo": "observado",
            "trecho": TEXTO,
            "trecho_sha256": _sha(TEXTO),
            "restrita": 0,
            "criado_em": EM,
        },
    ),
    (
        "claim_evidence_ref",
        {
            "claim_id": "claim-1",
            "evidence_id": "cev-1",
            "relevancia": "sustenta",
            "metodo": "campo",
            "valor_evidenciado": "(11) 5555-0101",
            "valor_sha256": _sha("(11) 5555-0101"),
            "criado_em": EM,
        },
    ),
    (
        "claim_revision",
        {
            "claim_id": "claim-1",
            "versao": 2,
            "revisor": "pessoa-revisora",
            "motivo": "correção sintética",
            "valor_corrigido": "(11) 5555-0102",
            "revisado_em": DEPOIS,
        },
    ),
]

_ORCAMENTO: list[Linha] = [
    (
        "orcamento",
        {
            "orcamento_id": "orc-1",
            "limite_acoes": 10,
            "limite_ms": 1000,
            "limite_bytes": 1000,
            "limite_tokens": 0,
            "confirmado_acoes": 1,
            "confirmado_ms": 20,
            "criado_em": EM,
        },
    ),
    (
        "orcamento_reserva",
        {
            "orcamento_id": "orc-1",
            "reserva_id": 2,
            "dono": "exec-avulsa",
            "estimativa_acoes": 1,
            "estimativa_ms": 10,
            "estimativa_bytes": 10,
            "estimativa_tokens": 0,
            "expira_em": DEPOIS,
            "work_item_id": "item-1",
            "dono_do_lease": "processo-1",
            "tentativa": 1,
            "criada_em": EM,
        },
    ),
    (
        "orcamento_gasto",
        {
            "orcamento_id": "orc-1",
            "reserva_id": 1,
            "dono": "exec-avulsa",
            "work_item_id": "item-1",
            "gasto_acoes": 1,
            "gasto_ms": 20,
            "gasto_bytes": 0,
            "gasto_tokens": 0,
            "confirmado_em": EM,
        },
    ),
    (
        "orcamento_violacao",
        {
            "orcamento_id": "orc-1",
            "reserva_id": 1,
            "dimensao": "ms",
            "reservado": 10,
            "gasto": 20,
            "registrada_em": EM,
        },
    ),
    (
        "orcamento_vez",
        {"orcamento_id": "orc-1", "dono": "exec-avulsa", "base": 1, "ate": DEPOIS},
    ),
]

_ANALISE = {"oportunidade_id": "opo-1"}

# A ordem é a dos gatilhos: a análise, as partes dela e só então a vigência, que a fecha.
_OPORTUNIDADES: list[Linha] = [
    (
        "oportunidade",
        {
            **_ANALISE,
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "oferta_id": "of-1",
            "oferta_sha256": _sha("oferta"),
            "chave_de_entrada": _sha("entrada"),
            "chave_da_ia": "sem_ia",
            "versao_regras": "1",
            "estado": "contraindicada",
            "motivos": '["contraindicacao"]',
            "criada_em": EM,
            "conteudo_sha256": _sha("análise"),
        },
    ),
    (
        "oportunidade_fit",
        {
            **_ANALISE,
            "estado": "pontuado",
            "nota": 3,
            "chave_do_fit": _sha("fit"),
            "codigo": "fit_sintetico",
        },
    ),
    ("oportunidade_fit_evidencia", {**_ANALISE, "evidence_id": "cev-1"}),
    (
        "oportunidade_proposicao",
        {
            **_ANALISE,
            "codigo": "sem_ia",
            "hipotese": TEXTO,
            "pergunta": TEXTO,
            "condicoes": "[]",
        },
    ),
    (
        "oportunidade_claim",
        {
            **_ANALISE,
            "claim_id": "claim-1",
            "papel": "contraindicacao",
            "marca": _sha("telefone"),
            "citado": 0,
        },
    ),
    (
        "oportunidade_claim_evidencia",
        {**_ANALISE, "claim_id": "claim-1", "evidence_id": "cev-1"},
    ),
    ("oportunidade_contraindicacao", {**_ANALISE, "posicao": 0, "descricao": TEXTO}),
    (
        "oportunidade_contraindicacao_claim",
        {**_ANALISE, "posicao": 0, "claim_id": "claim-1"},
    ),
    ("oportunidade_vigencia", {**_ANALISE, "sequencia": 1, "em": EM}),
    (
        "briefing_versao",
        {
            **_ANALISE,
            "versao": 2,
            "autor": "pessoa-revisora",
            "motivo": "ajuste sintético",
            "texto_da_pessoa": TEXTO,
            "em": DEPOIS,
            "conteudo_sha256": _sha(TEXTO),
        },
    ),
]

_ICP = {"icp_id": "icp-1", "versao": 1}
_POLITICA = {"policy_id": "politica-1", "versao": 1}
_QUALIFICACAO = {"qualification_id": "qual-1"}
_ATIVADA = {"sequencia": 1, "autor": "pessoa-revisora", "em": EM}
# Os dois que passam são os que citam referência; os outros seis ficam desconhecidos.
_GATES = {
    "identidade": "passou",
    "cadastro_ativo": "desconhecido",
    "icp": "desconhecido",
    "fit": "desconhecido",
    "oportunidade": "desconhecido",
    "contato": "passou",
    "abordagem": "desconhecido",
    "bloqueios": "desconhecido",
}

# A ordem é a dos gatilhos: os gates e as referências deles antes da qualificação, que os fecha.
_QUALIFICACOES: list[Linha] = [
    (
        "icp",
        {
            **_ICP,
            "obrigatorios": json.dumps([TEXTO]),
            "impeditivos": "[]",
            "opcionais": "[]",
            "criado_em": EM,
        },
    ),
    ("qualification_policy", {**_POLITICA, "limiar_de_fit": 7, "criado_em": EM}),
    ("icp_ativacao", {**_ICP, **_ATIVADA}),
    ("qualification_policy_ativacao", {**_POLITICA, **_ATIVADA}),
    *(
        (
            "gate_result",
            {
                **_QUALIFICACAO,
                "gate_result_id": f"gate-{gate}",
                "gate": gate,
                "resultado": resultado,
                "codigo": "atendido" if resultado == "passou" else "sem_dado",
            },
        )
        for gate, resultado in _GATES.items()
    ),
    (
        "gate_result_claim",
        {
            "gate_result_id": "gate-identidade",
            "claim_id": "claim-1",
            "marca": _sha("telefone"),
        },
    ),
    (
        "gate_result_evidencia",
        {
            "gate_result_id": "gate-contato",
            "evidence_id": "cev-1",
            "marca": _sha(TEXTO),
        },
    ),
    (
        "qualification",
        {
            **_QUALIFICACAO,
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "oferta_id": "of-1",
            "icp_id": "icp-1",
            "icp_versao": 1,
            "policy_id": "politica-1",
            "policy_versao": 1,
            "chave_da_entrada": _sha("entrada"),
            "estado": "pending",
            "criada_em": EM,
            "valida_ate": DEPOIS,
            "conteudo_sha256": _sha("qualificação"),
        },
    ),
    ("qualification_vigencia", {**_QUALIFICACAO, "sequencia": 1, "em": EM}),
    (
        "qualification_execucao",
        {**_QUALIFICACAO, "investigation_run_id": "exec-avulsa", "em": EM},
    ),
]

_LISTA = {"list_id": "lista-1"}
_VINCULO = {"membership_id": "vinculo-1"}
_ENTREGUE = {
    "alvo_tipo": "company",
    "alvo_id": "emp-1",
    "oferta_id": "of-1",
    "escopo": "geral",
}
_BLOQUEIO = {
    "tipo": "email",
    "valor": "contato@example.com",
    "motivo": "pedido_do_contato",
    "criado_em": EM,
    "criado_por": "operador sintético",
}
_LISTAS: list[Linha] = [
    (
        "lead_list",
        {**_LISTA, "oferta_id": "of-1", "nome": "Lista açaí 🙂", "criada_em": EM},
    ),
    ("list_membership", {**_LISTA, **_VINCULO, **_ENTREGUE}),
    (
        "list_membership_evento",
        {**_VINCULO, "sequencia": 1, "presente": 1, "motivo": "selecao", "em": EM},
    ),
    ("delivery_history", {**_ENTREGUE, "entregue_em": EM}),
    # Um bloqueio ativo e um já desfeito: a volta precisa devolver os dois como estavam.
    ("contact_block", {**_BLOQUEIO, "bloqueio_id": "bloqueio-ativo"}),
    (
        "contact_block",
        {
            **_BLOQUEIO,
            "bloqueio_id": "bloqueio-desfeito",
            "tipo": "company",
            "valor": "emp-2",
            "desfeito_em": DEPOIS,
            "desfeito_por": "operador sintético",
        },
    ),
]

_RANKING = {"ranking_id": "rank-1"}
_PESOS = {"policy_id": "pesos", "versao": 1}
_ACIONAVEL = {"qualification_id": "qual-2"}

# O item do ranking só aceita qualificação `actionable`; os gates dela entram antes, como na 0013.
_RANKINGS: list[Linha] = [
    *(
        (
            "gate_result",
            {
                **_ACIONAVEL,
                "gate_result_id": f"g2-{gate}",
                "gate": gate,
                "resultado": "passou",
                "codigo": "atendido",
            },
        )
        for gate in _GATES
    ),
    *(
        (
            "gate_result_claim",
            {
                "gate_result_id": f"g2-{gate}",
                "claim_id": "claim-1",
                "marca": _sha("telefone"),
            },
        )
        for gate in _GATES
        if gate != "bloqueios"
    ),
    (
        "qualification",
        {
            **_ACIONAVEL,
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "oferta_id": "of-1",
            "icp_id": "icp-1",
            "icp_versao": 1,
            "policy_id": "politica-1",
            "policy_versao": 1,
            "chave_da_entrada": _sha("entrada acionável"),
            "estado": "actionable",
            "criada_em": EM,
            "valida_ate": DEPOIS,
            "conteudo_sha256": _sha("qualificação acionável"),
        },
    ),
    (
        "ranking_policy",
        {
            **_PESOS,
            "fit": 40,
            "icp_opcional": 25,
            "forca_da_oportunidade": 20,
            "cobertura": 15,
            "criado_em": EM,
        },
    ),
    ("ranking_policy_ativacao", {**_PESOS, **_ATIVADA}),
    (
        "ranking_item",
        {
            **_RANKING,
            **_ACIONAVEL,
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "posicao": 1,
            "incompleto": 0,
            "pontos": "6450.0000",
            "nota": "64.50",
            "contribuicoes": json.dumps([{"referencias": [["claim", "claim-1"]]}]),
        },
    ),
    (
        "ranking_result",
        {
            **_RANKING,
            **_PESOS,
            "oferta_id": "of-1",
            "chave_da_coorte": _sha("coorte"),
            "icp_id": "icp-1",
            "icp_versao": 1,
            "icp_tem_opcional": 0,
            "qualificacao_policy_id": "politica-1",
            "qualificacao_policy_versao": 1,
            "criado_em": EM,
            "conteudo_sha256": _sha("ranking"),
        },
    ),
    ("ranking_vigencia", {**_RANKING, "sequencia": 1, "em": EM}),
]

_EXPORTACOES: list[Linha] = [
    (
        "export_run",
        {
            "export_id": "exp-1",
            "finalidade": "prospeccao_comercial",
            "direitos": "contato_institucional",
            "versao_das_colunas": 1,
            "incluidos": 1,
            "excluidos": 0,
            "campos_omitidos": 0,
            "criado_em": EM,
            "criado_por": "operador sintético açaí 🙂",
        },
    ),
    (
        "export_member",
        {
            "export_id": "exp-1",
            "ordem": 1,
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "oferta_id": "of-1",
        },
    ),
    (
        "export_member_campo",
        {"export_id": "exp-1", "ordem": 1, "sequencia": 1, "campo": "telefone"},
    ),
]

# Entra junto da 0001 só quando o banco de snapshots já guarda comprovante: sem ele, a referência sem
# conteúdo é um banco quebrado, e o backup a recusa.
_REFERENCIA_DESCARTADA: Linha = (
    "snapshot",
    {
        "snapshot_id": "snap-descartado",
        "occurrence_id": "oco-1",
        "sha256": SHA_DESCARTADA,
        "tamanho": 1,
        "capturado_em": COLETA_ANTIGA,
        "criado_em": EM,
    },
)

_CHAVES_DE_MARCA: list[Linha] = [
    (
        "chave_de_marca",
        {"alvo_tipo": "company", "alvo_id": "co-1", "chave": b"k" * 32},
    )
]

_CONFIRMACOES: list[Linha] = [
    (
        "confirmacao_de_site",
        {
            "workspace_id": WS,
            "establishment_id": "est-1",
            "dominio": "exemplo.example",
            "ordem": 1,
            "confirmacao_id": "conf-1",
            "evidence_id": "cev-1",
            "confirmado_por": "Pessoa Sintética",
            "motivo": "Motivo sintético",
            "criado_em": EM,
            "leitura": "inv-1",
        },
    ),
    (
        "confirmacao_de_site_desfeita",
        {
            "workspace_id": WS,
            "confirmacao_id": "conf-1",
            "desfeito_por": "Pessoa Sintética",
            "motivo": "Motivo sintético",
            "criado_em": EM,
        },
    ),
]

# Concluída: uma exclusão em andamento abriria a passagem dos gatilhos para o banco inteiro.
_EXCLUSOES: list[Linha] = [
    (
        "exclusao_de_contato",
        {
            "exclusao_id": "excl-1",
            "alvo_tipo": "company",
            "alvo_id": "emp-2",
            "autor": "pessoa-revisora",
            "criada_em": EM,
            "concluida_em": DEPOIS,
        },
    ),
    (
        "exclusao_de_contato_pagina",
        {"exclusao_id": "excl-1", "sha256": SHA_DESCARTADA},
    ),
]

_HISTORICO = {"historico_id": "hist-1"}
_HISTORICO_DO_ICP: list[Linha] = [
    ("icp_historico", {**_HISTORICO, "criado_em": EM}),
    (
        "icp_historico_linha",
        {
            **_HISTORICO,
            "linha": 2,
            "referencia_tipo": "cnpj",
            "referencia": CNPJ_MATRIZ,
            "resultado": "ganho",
            "oferta": "Oferta sintética: açaí 🙂",
            "data": "2026-11-01",
        },
    ),
    ("icp_historico_linha", {**_HISTORICO, "linha": 3, "codigo": "sem_identidade"}),
    (
        "icp_historico_proposta",
        {
            **_HISTORICO,
            "numero": 1,
            "oferta": None,
            "criado_em": EM,
            "modelo": "modelo-simulado",
            "parametros_versao": "h1",
            "criterios": json.dumps([{"criterio": "uf", "papel": "obrigatorio"}]),
        },
    ),
]

_CRITERIOS = {"oportunidade_id": "opo-2"}
# Uma análise com o resultado por critério (#584): atende, não atende e sem informação dão nota 3.
_ESCALA_E_CRITERIOS: list[Linha] = [
    (
        "oportunidade",
        {
            **_CRITERIOS,
            "alvo_tipo": "company",
            "alvo_id": "emp-1",
            "oferta_id": "of-1",
            "oferta_sha256": _sha("oferta"),
            "chave_de_entrada": _sha("entrada com critérios"),
            "chave_da_ia": "sem_ia",
            "versao_regras": "1",
            "estado": "fundamentada",
            "motivos": '["completa"]',
            "criada_em": EM,
            "conteudo_sha256": _sha("análise com critérios"),
        },
    ),
    (
        "oportunidade_fit",
        {
            **_CRITERIOS,
            "estado": "pontuado",
            "nota": 3,
            "chave_do_fit": _sha("fit com critérios"),
            "codigo": "fit_sintetico",
        },
    ),
    ("oportunidade_fit_evidencia", {**_CRITERIOS, "evidence_id": "cev-1"}),
    *(
        (
            "oportunidade_fit_criterio",
            {
                **_CRITERIOS,
                "posicao": posicao,
                "criterio": f"Critério sintético {posicao}. {TEXTO}",
                "situacao": situacao,
                "evidence_id": evidencia,
            },
        )
        for posicao, situacao, evidencia in (
            (1, "atende", "cev-1"),
            (2, "nao_atende", "cev-1"),
            (3, "sem_informacao", None),
        )
    ),
    (
        "oportunidade_proposicao",
        {
            **_CRITERIOS,
            "codigo": "sem_ia",
            "hipotese": TEXTO,
            "pergunta": TEXTO,
            "condicoes": "[]",
        },
    ),
    ("oportunidade_vigencia", {**_CRITERIOS, "sequencia": 2, "em": DEPOIS}),
]

LINHAS: dict[str, list[Linha]] = {
    "0001_fundacao": _FUNDACAO,
    "0002_migracao_beta": _MIGRACAO_BETA,
    "0003_execucao_duravel": _EXECUCAO,
    "0004_prospecting_run": _PROSPECCAO,
    "0005_grafo_de_pistas": _GRAFO,
    "0006_lotes": _LOTES,
    "0007_evidencias": _EVIDENCIAS,
    "0008_orcamento_compartilhado": _ORCAMENTO,
    "0009_disjuntor_por_fonte": [
        (
            "disjuntor_fonte",
            {
                "fonte": "brasilapi",
                "falhas": 3,
                "geracao": 1,
                "aberto_ate_us": 1_797_000_000_000_000,
            },
        )
    ],
    "0010_posse_do_orquestrador": [
        (
            "posse_orquestrador",
            {
                "investigation_run_id": "exec-avulsa",
                "geracao": 1,
                "expira_us": 1_797_000_000_000_000,
            },
        )
    ],
    "0012_oportunidades": _OPORTUNIDADES,
    "0013_qualificacao": _QUALIFICACOES,
    "0014_listas": _LISTAS,
    "0015_ranking": _RANKINGS,
    "0016_exportacoes": _EXPORTACOES,
    "0017_chave_de_marca": _CHAVES_DE_MARCA,
    "0018_confirmacao_de_site": _CONFIRMACOES,
    "0020_exclusao_de_contato": _EXCLUSOES,
    "0021_icp_historico": _HISTORICO_DO_ICP,
    "0022_escala_e_criterios_do_fit": _ESCALA_E_CRITERIOS,
}
LINHAS_DE_SNAPSHOTS: dict[str, list[Linha]] = {
    "0001_conteudo": [
        (
            "conteudo",
            {
                "sha256": SHA_PAGINA,
                "tamanho": len(PAGINA),
                "dados": zlib.compress(PAGINA),
                "criado_em": EM,
            },
        )
    ],
    "0003_descarte_pagina": [
        (
            "descarte_pagina",
            {
                "sha256": SHA_DESCARTADA,
                "tamanho": 1,
                "ultima_coleta": COLETA_ANTIGA,
                "descartado_em": DESCARTADA_EM,
                "comprovante": COMPROVANTE,
            },
        )
    ],
}


def versoes(pasta: str) -> list[str]:
    """As migrações da `main` de agora para um dos dois bancos, em ordem."""
    return sorted(p.stem for p in (PASTA_REAL / pasta).glob("*.sql"))


def migracoes_ate(destino: Path, **ate: str) -> Path:
    """Copia as migrações até a versão pedida (`transacional=`, `snapshots=`); sem pedido, todas."""
    for pasta in PASTAS:
        (destino / pasta).mkdir(parents=True, exist_ok=True)
        for versao in versoes(pasta):
            if versao <= ate.get(pasta, versao):
                shutil.copy(PASTA_REAL / pasta / f"{versao}.sql", destino / pasta)
    return destino


def gravar(conexao: sqlite3.Connection, linhas: list[Linha]) -> None:
    for tabela, valores in linhas:
        colunas = {"workspace_id": WS, **valores}
        nomes = ", ".join(colunas)
        marcas = ", ".join("?" * len(colunas))
        conexao.execute(
            f"INSERT INTO {tabela} ({nomes}) VALUES ({marcas})",  # noqa: S608 — nomes deste arquivo.
            tuple(colunas.values()),
        )


def crescer(monkeypatch, pasta: Path, onde: Path, **ate: str) -> None:
    """Cria o banco em `pasta` como quem usou cada versão: migra uma, grava as linhas dela, segue."""
    snapshots = [
        v
        for v in versoes("snapshots")
        if v <= ate.get("snapshots", versoes("snapshots")[-1])
    ]
    fim = ate.get("transacional", versoes("transacional")[-1])
    passos = [("snapshots", v) for v in snapshots]
    passos += [("transacional", v) for v in versoes("transacional") if v <= fim]
    atual = {"transacional": versoes("transacional")[0], "snapshots": snapshots[0]}
    for arquivo, versao in passos:
        atual[arquivo] = versao
        with monkeypatch.context() as codigo:
            codigo.setattr(
                banco,
                "PASTA_MIGRACOES",
                migracoes_ate(onde / "-".join(atual.values()), **atual),
            )
            with ArmazenamentoSqlite.abrir(pasta) as arm:
                if arquivo == "snapshots":
                    gravar(arm.snap, LINHAS_DE_SNAPSHOTS.get(versao, []))
                else:
                    # Uma transação só: os gates entram antes da qualificação (0013).
                    with arm.transacao_unica():
                        gravar(arm.tx, LINHAS.get(versao, []))
                    if (
                        versao == "0001_fundacao"
                        and "0003_descarte_pagina" in snapshots
                    ):
                        gravar(arm.tx, [_REFERENCIA_DESCARTADA])


def tabelas(conexao: sqlite3.Connection) -> list[str]:
    return [
        nome
        for (nome,) in conexao.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name"
        )
    ]


def fotografia(arquivo: Path) -> dict[str, list[str]]:
    """Todas as linhas de todas as tabelas e todos os objetos do esquema, lidos sem o código do Sift.

    `repr` separa `1` de `'1'` e texto de bytes: uma cópia que troca o tipo de um valor aparece.
    """
    conexao = sqlite3.connect(arquivo)
    try:
        foto = {
            tabela: sorted(
                repr(linha)
                for linha in conexao.execute(f'SELECT * FROM "{tabela}"')  # noqa: S608
            )
            for tabela in tabelas(conexao)
        }
        foto["(esquema)"] = sorted(
            repr(linha)
            for linha in conexao.execute("SELECT type, name, sql FROM sqlite_master")
        )
        return foto
    finally:
        conexao.close()


def conferir_integridade(arquivo: Path) -> None:
    conexao = sqlite3.connect(arquivo)
    try:
        assert conexao.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conexao.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conexao.close()
