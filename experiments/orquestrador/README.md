# Medição do orquestrador (#51)

Roda o `ServicoInvestigacao` real sobre uma amostra sintética de quatro nichos, em um ou mais
processos, sem rede externa, sem IA e sem dado real. Os resultados estão no
[relatório](../../docs/coleta/medicao-orquestrador.md).

## Comandos

```bash
# matriz de 1, 2 e 4 processos, políticas e tetos
PYTHONPATH=src:experiments python -m orquestrador.medir --saida /tmp/m51

# quantas fases caem em `BancoOcupado`; rode uma vez por versão de `src`
PYTHONPATH=src:experiments python -m orquestrador.antes_depois --repeticoes 10
```

`--saida` precisa ser uma pasta nova ou vazia. A matriz escreve `resultado.json` e `tabelas.md`.

## O que o experimento troca, só dentro do processo de medição

Nada em `src/` muda. A lista completa está no topo de `bancada.py`. Os pontos que afetam a leitura:

- `example.com` e `example.org` contam como sufixo público, para cada candidato ter domínios
  reservados só dele;
- a política `completa` nunca dá a meta por atingida;
- **disputa perdida** é a `OrquestracaoInvalida` levantada ao assumir uma execução que outro
  processo já terminou ou pausou (#424). Qualquer outro erro reprova a passada;
- o canário do teste retira as duas camadas do teto, no banco descartável: a conferência no código
  e o gatilho `orcamento_reserva_cabe`. Com o gatilho no lugar, a reserva excedente continua
  recusada, e o processo falha.
