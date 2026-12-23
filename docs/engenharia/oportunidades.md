# Oportunidade e briefing (#292)

Parte 1 da #44. Domínio puro em [`raio_x.oportunidades`](../../src/raio_x/oportunidades/__init__.py): sem IA, banco, rede, relógio, rota ou tela. Datas e identificadores entram por parâmetro. Os termos estão no [glossário](../../CONTEXT.md). Não há função de envio de mensagem.

## Entrada

`EntradaDaAnalise` reúne um `workspace_id`, um alvo, uma `OfertaAnalisada`, o `FitDaOferta` e as `SituacaoDoClaim` do alvo ([evidências](evidencias.md)). Quem chama escolhe os Claims pertinentes à oferta. O Fit usa a escala e os estados de `raio_x.analise.Fit`:

| Estado do Fit | Nota |
| --- | --- |
| `pontuado` | 1, 3, 7 ou 10 |
| `proibido` | 0 |
| `revisao`, `sem_dados` | nula |

Registro de outro Workspace, alvo ou oferta recusa a entrada inteira. A recusa é `OportunidadeRecusada`, com um `CodigoDeRecusa` e uma mensagem fixa que não repete o valor recebido.

## Sinal e lacuna

Só o Claim de natureza `fato` e estado `observado` é sinal. Os demais estados e naturezas viram lacuna, com o motivo e sem o valor. Um Claim `observado` também vira lacuna quando outro Claim do mesmo campo está `conflitante`.

Lacuna não afirma ausência: um Claim `desconhecido` não vira fato nem "não tem". A ausência só é fato quando há um Claim observado cujo valor a afirma.

## Estado da oportunidade

`Proposicao` traz a hipótese, a pergunta, as condições e as contraindicações. Vazia, é o caso sem IA.

| Estado | Quando | Motivos |
| --- | --- | --- |
| `contraindicada` | contraindicação sustentada ou Fit `proibido`; vence as outras | `contraindicacao_sustentada`, `fit_proibido` |
| `pendente` | falta Fit, sinal, hipótese ou pergunta | `fit_nulo`, `sem_sinal`, `sem_hipotese`, `sem_pergunta` |
| `fundamentada` | o resto | `completa` |

`motivos` lista todos os que valem, na ordem da tabela. A contraindicação é sustentada quando ao menos um Claim citado por ela é sinal; esse Claim passa a contar contra a oferta, não a favor. Sem Claim que sustente, a proposta não entra na oportunidade, e os Claims citados aparecem nas lacunas. A descrição de uma contraindicação e as condições são texto da proposta, não fatos.

## Briefing

`montar_briefing` recebe uma oportunidade e exatamente as situações dos Claims que ela cita. Claim a mais, a menos ou alterado (campo, valor vigente, evidências, estado ou natureza) é recusado.

- **Fatos:** o texto é derivado do campo e do valor vigente do Claim; `contraindica` marca os que pesam contra a oferta.
- **Hipóteses:** saem com o prefixo `Hipótese:`.
- **Perguntas:** a pergunta de validação.

## Edição e histórico

`editar_briefing` acrescenta uma versão ao `HistoricoDoBriefing` com autor, motivo, data e o texto da pessoa. As versões anteriores, os fatos, as hipóteses, as perguntas e as citações não mudam. A data não pode ser anterior à da última versão.

## Reanálise sem coleta

`chave_de_entrada` é o SHA-256 da oferta, do Fit, dos Claims (valor original e vigente, natureza, estado e evidências) e de `VERSAO_REGRAS`. A ordem dos Claims e das evidências não conta. `oportunidade_vencida` compara a chave guardada com a da entrada atual. A `SituacaoDoClaim` não traz o número da revisão, então a versão do Claim entra pelo valor vigente. A proposição não entra na chave, porque é resultado da análise.

## Próximas partes da #44

- Hipótese e pergunta por IA simulada, com saída por schema, orçamento e falha fechada.
- Gravação com histórico.
- Ligação ao pipeline e reanálise quando o Portfólio muda.
