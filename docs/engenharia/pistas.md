# Pistas: grafo, manifesto de adaptador e roteador (#150)

Parte 1 da [#37](https://github.com/RafaelMKn/Sift/issues/37). O pacote `raio_x.pistas` define os tipos do grafo de pistas, o manifesto de adaptador e o roteador determinístico, tudo em memória. Este documento é o contrato que o Policy Gate (#151) e os adaptadores (#152) usam. Ele descreve o que o código faz hoje; o que fica para as outras partes está em "Fora desta parte".

Camada: Domínio, ao lado de `observacoes` e acima de `empresas` ([arquitetura de camadas](arquitetura-camadas.md)). O pacote importa só `raio_x.erros` e `raio_x.empresas` (`normalizar_recurso`, `TIPOS_DE_RECURSO`). Não importa rede, banco, `coleta`, `pipeline`, `tarefas` nem `guardrails_*`; um teste confere os imports.

## Tipos (`raio_x.pistas.tipos`)

Todos são `dataclass(frozen=True)`, validados na criação. Valor inválido levanta `PistaInvalida` (um `ErroSift` e `ValueError`), com mensagem que não repete o valor recebido.

| Tipo | Campos | Regra |
| --- | --- | --- |
| `Node` | `tipo`, `valor` | `tipo` é `dominio`, `url_canonica`, `perfil_plataforma` ou `cnpj`. O valor dos três primeiros passa por `empresas.normalizar_recurso`; um valor que ela recusa levanta `IdentidadeInvalida`. O `cnpj` guarda os 14 dígitos, sem pontuação; a criação confere o formato (14 dígitos) e o roteador confere os dígitos verificadores (regra 1). |
| `Origem` | `adaptador`, `fonte`, `recurso` | Adaptador, nome da fonte na política e recurso de onde a aresta saiu. |
| `EvidenciaRef` | `evidence_id` | Referência opaca à Evidência. A entidade vem na parte 3. |
| `Edge` | `relacao`, `de`, `para`, `origem`, `evidencia`, `identidades`, `escopo` | `origem` e `evidencia` são obrigatórias; aresta de um nó para ele mesmo é recusada. `identidades` são os alvos que o nó `para` resolve (vazio: não afirma nenhum). `escopo` é o recorte pedido sobre `para` (padrão `completo`). |
| `Clue` | `recurso`, `escopo`, `aresta` | Pista: um recurso a investigar. `aresta` é `None` quando a pista é uma semente. |
| `Action` | `acao`, `recurso`, `escopo`, `adaptador` | Ação aprovada. `Action.chave` é a tríade de deduplicação `(acao, recurso, escopo)`, a mesma da idempotência do WorkItem na [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md). |
| `Result` | `acao`, `arestas` | O que um adaptador devolve por uma Action: arestas. |

Relações (`Relacao`): `declara`, `links_to`, `corroborates` e `conflicts`. Só `declara` e `links_to` ampliam a investigação (geram pistas). `corroborates` e `conflicts` entram no grafo e não geram Action.

`acao`, `escopo` e o nome do adaptador seguem `[a-z][a-z0-9_]{0,63}`.

## Manifesto (`raio_x.pistas.manifesto`)

| Campo | Significado |
| --- | --- |
| `nome` | Nome do adaptador (único no roteador). |
| `accepts` | Tipos de nó que ele recebe como entrada. |
| `emits` | Tipos de nó que ele pode pôr no `para` de uma aresta. |
| `capabilities` | Ações que ele executa; cada uma vira o campo `acao` de uma Action. |
| `custo` | Inteiro maior ou igual a 0, somado em `Roteamento.custo_total` a cada Action emitida. |
| `limite` | Inteiro maior ou igual a 1: máximo de Actions por investigação para esse adaptador. |
| `politica` | Nome da fonte em [`docs/coleta/politicas-fontes.md`](../coleta/politicas-fontes.md), igual ao título da seção. A lista está em `FONTES_DE_POLITICA`; um teste compara a lista com o documento. |

`Manifesto.carregar(dados)` aceita um dicionário (por exemplo, lido de JSON). Campo ausente, campo desconhecido, lista vazia ou repetida, tipo de nó desconhecido, número fora da faixa e fonte fora da lista levantam `ManifestoInvalido`, com o nome do campo na mensagem. Exemplo (sintético):

```json
{
  "nome": "leitor_site",
  "accepts": ["dominio"],
  "emits": ["cnpj", "perfil_plataforma"],
  "capabilities": ["ler_site"],
  "custo": 2,
  "limite": 10,
  "politica": "Sites das empresas (HTTPX + lxml, Extruct)"
}
```

O manifesto declara o nome da fonte; ele não diz se a ação é permitida. Isso é decisão do avaliador de política.

## Roteador (`raio_x.pistas.roteador`)

```python
roteador = Roteador(
    alvo="alvo_exemplo",          # id opaco do alvo da investigação
    adaptadores=[...],            # objetos com `manifesto` e `executar(acao) -> Result`
    avaliador=avaliador,          # AvaliadorPolitica
    limite_de_acoes=50,           # máximo de Actions emitidas; sem valor padrão
)
roteamento = roteador.executar([Node("dominio", "example.com")])
```

`executar` roda a fila até acabar. Quem precisa de outro laço (fila persistida, retomada) usa os passos: `iniciar(sementes)` e `receber(result)` devolvem as novas Actions aprovadas, e `instantaneo()` devolve o retrato (`Roteamento`: `acoes`, `resultados`, `nos`, `arestas`, `descartes`, `custo_total`, `completo`).

### Regras

1. **Vínculo com o alvo.** As sementes são os nós já ligados ao alvo. Uma aresta entra no grafo quando o `para` dela, se for `cnpj`, tem os dígitos verificadores corretos, o `de` dela já está no grafo e as `identidades` dela não contradizem o alvo. Fora disso, é descartada:
   - `para` do tipo `cnpj` com 14 dígitos cujos verificadores não conferem: `cnpj_invalido`. A conferência reaproveita `empresas.normalizar_cnpj`, sem outro validador;
   - mais de uma identidade: `identidade_ambigua`;
   - uma identidade diferente do alvo, ou `de` fora do grafo: `sem_vinculo_com_alvo`.
   Aresta descartada não entra no grafo e não gera Action.
   Uma semente `cnpj` com dígitos verificadores errados é entrada do chamador: `iniciar` levanta `PistaInvalida` antes de registrar qualquer nó.
2. **Pista e ação.** Cada aresta aceita com `declara` ou `links_to` gera uma pista sobre o `para`. A pista vira uma Action por capacidade que algum adaptador aceita para aquele tipo de nó. Se mais de um adaptador tem a mesma capacidade, vale o de menor `custo` e, no empate, o de menor `nome`. Sem adaptador para o tipo: `sem_adaptador`.
3. **Deduplicação.** Uma Action com a mesma tríade `(acao, recurso, escopo)` de uma já avaliada é descartada como `duplicada`. A aresta que levou a ela continua no grafo; é assim que `site → agregador → site` termina. Outro escopo sobre o mesmo recurso é outra Action.
4. **Limites.** `limite_de_acoes` (global) e `Manifesto.limite` (por adaptador) cortam as Actions seguintes com `limite_de_passos` e `limite_do_adaptador`; `Roteamento.completo` passa a ser `False`.
5. **Política.** O roteador chama `avaliador.avaliar(acao, manifesto)` e só emite a Action cuja `Decisao.aprovada` é `True`. Uma negada vira `politica_negada`, com o motivo do avaliador em `detalhe`, e as outras pistas seguem. A negada não é reavaliada: a tríade já conta como vista. Um avaliador que não devolve `Decisao` faz o roteador levantar `PistaInvalida` antes de emitir a Action.
6. **Adaptadores não chamam adaptadores.** O adaptador recebe só a Action e devolve um `Result` com arestas. Quem escolhe a próxima Action é o roteador. Um `Result` de uma Action que o roteador não emitiu, ou que já foi respondida, levanta `ResultadoInvalido`.
7. **Contrato do Result.** Toda aresta precisa ter `origem` igual a `(adaptador da Action, politica do manifesto, recurso da Action)` e `para.tipo` dentro de `emits`; senão, `ResultadoInvalido`. Nesse caso nada do `Result` é absorvido e a Action continua pendente.

### Determinismo

Mesma entrada, mesma saída e mesma ordem. As sementes e as arestas de cada `Result` são ordenadas antes do uso (ordem natural dos tipos), então a ordem em que o adaptador devolve as arestas não muda o resultado. Dentro de uma pista, as Actions saem em ordem alfabética da capacidade. As Actions seguem a ordem de emissão; `nos` e `arestas` saem ordenados. O roteador não usa relógio, sorteio nem rede.

### Motivos de descarte

| `Motivo` | Quando |
| --- | --- |
| `sem_vinculo_com_alvo` | A aresta resolve outro alvo, ou o `de` dela não está no grafo. |
| `identidade_ambigua` | A aresta resolve mais de um alvo. |
| `cnpj_invalido` | O `para` da aresta é um `cnpj` cujos dígitos verificadores não conferem. |
| `duplicada` | A tríade da Action já foi avaliada. |
| `sem_adaptador` | Nenhum adaptador aceita o tipo do nó. |
| `politica_negada` | O avaliador negou a Action. |
| `limite_do_adaptador` | O adaptador atingiu o `limite` do manifesto. |
| `limite_de_passos` | A investigação atingiu `limite_de_acoes`. |

## Para o Policy Gate (#151)

Implemente o `AvaliadorPolitica` (`avaliar(acao, manifesto) -> Decisao`). O avaliador recebe a Action candidata e o manifesto do adaptador escolhido, inclusive `politica`, `custo` e `limite`. Os testes desta parte usam um avaliador sintético; nenhuma regra de política real está no pacote.

## Para os adaptadores (#152)

Implemente `manifesto` (um `Manifesto`) e `executar(acao) -> Result`. Devolva só arestas, com `Origem` e `EvidenciaRef` preenchidas. Os adaptadores desta parte são falsos e ficam em `tests/pistas/`.

## Fora desta parte

- **Persistência e WorkItem:** o roteador não grava nada; a ligação com a fila e o checkpoint é a parte 3.
- **Política real:** o Policy Gate é a #151. O roteador só exige uma `Decisao`.
- **Adaptadores reais, orçamento de custo e tentativa de um adaptador alternativo quando o escolhido é negado:** não existem aqui. `custo_total` só soma o custo declarado.

## Como verificar

```bash
uv run pytest tests/pistas
bash verificar.d/py-importlinter.sh
bash verificar.d/py-mypy.sh
```
