# Labels de triagem e governança

Os papéis de triagem usados pelas skills correspondem aos labels do [GitHub Issues do Sift](issue-tracker.md). Os nomes abaixo foram conferidos com `gh label list --repo RafaelMKn/Sift --limit 100` em 09/12/2026; `needs-decision`, criado depois, foi conferido na API de labels do GitHub em 11/12/2026.

| Papel da skill e label no GitHub | Quando usar |
| --- | --- |
| `needs-triage` | O mantenedor precisa avaliar a issue. |
| `needs-info` | A triagem aguarda informação de quem reportou. |
| `needs-decision` | Pergunta de produto aguardando decisão humana; o time segue com o trabalho independente. |
| `ready-for-agent` | A issue está totalmente especificada e pronta para um agente. |
| `ready-for-human` | A issue exige implementação humana. |
| `wontfix` | A issue não será implementada. |

Para usar `needs-decision`, comente na issue com a pergunta, as opções e a recomendação, e aplique o label. Não invente o comportamento que falta.

Os dois labels de governança do marco não são estados de triagem:

| Label no GitHub | Significado |
| --- | --- |
| `revisao-humana` | A PR toca um caminho sensível e já passou pela revisão prevista na [governança](../engenharia/governanca.md#revisão-de-caminhos-sensíveis): laudo do QA e parecer do revisor de IA, inclusive em regra de controle. |
| `merge-sem-gate` | Identifica a issue aberta pela auditoria quando há merge na `main` sem checks verdes. |

A existência desses labels não implica que os checks do marco já estejam ativos.
