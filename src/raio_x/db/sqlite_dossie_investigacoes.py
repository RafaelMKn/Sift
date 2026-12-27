"""As investigações de uma empresa para o dossiê (#511). Só lê, numa consulta só.

A empresa se liga a uma investigação em três lugares: a preparação da análise, o Lead migrado e a
origem de uma Evidence. Da atualização a consulta chega à original e, da original, às atualizações.
`ana-` e `req-` não são investigações. Tudo é filtrado pelo Workspace recebido.
"""

import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from raio_x.db.sqlite_base import Conexoes, Linha, todos, traduzindo

__all__ = ["investigacoes_da_empresa"]

# Os `CROSS JOIN` fixam a ordem: parte da empresa, nunca das tabelas do Workspace inteiro. A
# preparação repete a expressão e o `WHERE` do índice `work_item_preparacao_empresa`.
_CONSULTA = """
WITH RECURSIVE
direta(run) AS (
    SELECT escopo FROM work_item
     WHERE workspace_id = :ws AND acao = 'preparar_analise' AND estado = 'concluido'
       AND json_extract(resultado_parcial, '$.conteudo.resolucao.company_id') = :empresa
    UNION
    SELECT r.investigation_run_id
      FROM migracao_lead l CROSS JOIN investigation_run r
        ON r.workspace_id = l.workspace_id AND r.origem = l.origem AND r.id_legado = l.id_legado
     WHERE l.workspace_id = :ws AND l.company_id = :empresa
    UNION
    SELECT COALESCE(w.escopo, o.execucao)
      FROM json_each(:snapshots) p
     CROSS JOIN snapshot s ON s.workspace_id = :ws AND s.snapshot_id = p.value
     CROSS JOIN source_occurrence o
        ON o.workspace_id = :ws AND o.occurrence_id = s.occurrence_id
      LEFT JOIN work_item w
        ON w.workspace_id = :ws AND w.investigation_run_id = o.execucao
       AND w.acao = 'preparar_analise'
),
execucao(run) AS (
    SELECT run FROM direta
    UNION
    SELECT c.investigation_run_id
      FROM direta d
     CROSS JOIN investigation_run i
        ON i.workspace_id = :ws AND i.investigation_run_id = d.run
     CROSS JOIN run_event e
        ON e.workspace_id = :ws AND e.tipo_execucao = 'investigation_run'
       AND e.execucao_id = d.run AND e.sequencia = 1
     CROSS JOIN prospecting_candidate c
        ON c.workspace_id = :ws AND c.prospecting_run_id = i.prospecting_run_id
       AND c.grupo = 'candidato' AND c.posicao = json_extract(e.carga, '$.atualizacao.posicao')
     WHERE d.run GLOB 'atu-*'
),
-- O id da atualização n sai da original e de n: segue enquanto a anterior existir.
atualizacao(run, original, n) AS (
    SELECT sift_id_da_atualizacao(:ws, run, 1), run, 1 FROM execucao WHERE run NOT GLOB 'atu-*'
    UNION ALL
    SELECT sift_id_da_atualizacao(:ws, a.original, a.n + 1), a.original, a.n + 1
      FROM atualizacao a
     WHERE EXISTS (
         SELECT 1 FROM investigation_run z
          WHERE z.workspace_id = :ws AND z.investigation_run_id = a.run
     )
),
ligadas(run, original) AS (
    SELECT run, max(original)
      FROM (
          SELECT run, CASE WHEN run GLOB 'atu-*' THEN NULL ELSE run END AS original
            FROM execucao
          UNION ALL
          SELECT run, original FROM atualizacao
      )
     GROUP BY run
),
inv AS (
    SELECT i.investigation_run_id, i.prospecting_run_id, i.estado,
           CASE WHEN i.tipo_origem = 'prospeccao' AND i.investigation_run_id GLOB 'atu-*'
                THEN 'atualizacao' ELSE i.tipo_origem END AS tipo,
           CASE WHEN i.tipo_origem = 'migrada' THEN i.iniciada_em ELSE i.criada_em END AS data,
           l.original,
           count(*) OVER () AS total
      FROM ligadas l CROSS JOIN investigation_run i
        ON i.workspace_id = :ws AND i.investigation_run_id = l.run
     WHERE i.investigation_run_id NOT GLOB 'ana-*' AND i.investigation_run_id NOT GLOB 'req-*'
     ORDER BY sift_instante(data) DESC NULLS LAST, i.investigation_run_id
     LIMIT :limite
)
SELECT inv.investigation_run_id, inv.prospecting_run_id, inv.estado, inv.tipo, inv.total,
       CASE WHEN sift_instante(inv.data) IS NOT NULL THEN inv.data END AS data,
       -- As condições de `_original` (execucao/investigacao.py), que o Atualizar aceita.
       (
           SELECT c.investigation_run_id
             FROM prospecting_candidate c CROSS JOIN investigation_run o
               ON o.workspace_id = c.workspace_id
              AND o.investigation_run_id = c.investigation_run_id
              AND o.prospecting_run_id = c.prospecting_run_id
              AND o.tipo_origem = 'prospeccao'
            WHERE c.workspace_id = :ws AND c.investigation_run_id = inv.original
              AND c.grupo = 'candidato' AND c.selecionado = 1
       ) AS original_id,
       (
           SELECT json_group_array(json_object(
                      'seq', e.sequencia, 'ts', e.ts, 'evento', e.evento, 'carga', json(e.carga)))
             FROM run_event e
            WHERE e.workspace_id = :ws AND e.tipo_execucao = 'investigation_run'
              AND e.execucao_id = inv.investigation_run_id
              AND (e.evento GLOB 'execucao_*' OR e.evento = 'orquestracao_parada')
       ) AS eventos,
       (
           SELECT json_group_array(json_array(d.decisao, d.codigo))
             FROM grafo_descarte d
            WHERE d.workspace_id = :ws AND d.investigation_run_id = inv.investigation_run_id
       ) AS descartes
  FROM inv
 ORDER BY sift_instante(inv.data) DESC NULLS LAST, inv.investigation_run_id
"""

_DATA_ISO = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


def _instante(texto: object) -> float | None:
    """O instante de uma data ISO 8601, sem fuso lida como UTC. Outro texto não é data."""
    if not isinstance(texto, str) or not _DATA_ISO.match(texto):
        return None
    try:
        quando = datetime.fromisoformat(texto)
    except ValueError:
        return None
    return (quando if quando.tzinfo else quando.replace(tzinfo=UTC)).timestamp()


def _investigacao(linha: Linha, numero: int) -> dict[str, Any]:
    descartes = Counter((d, c) for d, c in json.loads(linha["descartes"]))
    eventos = sorted(json.loads(linha["eventos"]), key=lambda e: e["seq"])
    return {
        "numero": numero,
        "investigation_run_id": linha["investigation_run_id"],
        "original_id": linha["original_id"],
        "prospecting_run_id": linha["prospecting_run_id"],
        "tipo": linha["tipo"],
        "estado": linha["estado"],
        "data": linha["data"],
        "descartes": [
            {"decisao": decisao, "codigo": codigo, "quantidade": quantidade}
            for (decisao, codigo), quantidade in sorted(descartes.items())
        ],
        "eventos": eventos,
    }


@traduzindo
def investigacoes_da_empresa(
    armazenamento: Conexoes,
    workspace_id: str,
    company_id: str,
    snapshot_ids: Sequence[str],
    *,
    id_da_atualizacao: Callable[[str, str, int], str],
    limite: int = 20,
) -> tuple[int, list[dict[str, Any]]]:
    """Quantas há e as `limite` mais novas, da mais nova à mais antiga.

    `numero` é a ordem na empresa (1 é a mais antiga). `eventos` traz os `execucao_*` e as paradas,
    na ordem gravada. `snapshot_ids` são as leituras que sustentam as afirmações da empresa.
    """
    conexao = armazenamento.tx
    # `db` não importa `execucao`: a regra do id da atualização vem de quem compõe.
    conexao.create_function(
        "sift_id_da_atualizacao", 3, id_da_atualizacao, deterministic=True
    )
    conexao.create_function("sift_instante", 1, _instante, deterministic=True)
    linhas = todos(
        conexao.execute(
            _CONSULTA,
            {
                "ws": workspace_id,
                "empresa": company_id,
                "snapshots": json.dumps(list(snapshot_ids)),
                "limite": limite,
            },
        )
    )
    total = linhas[0]["total"] if linhas else 0
    return total, [
        _investigacao(linha, total - posicao) for posicao, linha in enumerate(linhas)
    ]
