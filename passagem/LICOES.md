# Lições: o que mais reprovou entregas no Sift

Resumo de 114 lições. Os códigos `L-NNN` são do registro da equipe anterior e aparecem nos corpos de PR; você não precisa citá-los. O número entre parênteses é quantas vezes a causa apareceu.

Entre 19 e 21/12, só 22 de 72 PRs passaram na primeira revisão. O motivo mais comum foi caso de borda que o autor não testou.

## Antes de pedir revisão

1. **Casos de borda por critério.** Inclua no corpo do PR a seção `Casos de borda:`, com uma linha por critério de aceite e o nome do teste para: entrada ausente, vazia, parcial ou inválida; item repetido ou compartilhado; falha no meio da operação; repetição ou duas chamadas seguidas; valor exatamente no limite. Se não se aplica, diga por quê.
2. **Rode de novo as reproduções dos laudos anteriores** do mesmo PR. Corrigir um lado e quebrar o outro foi o que levou o #226 a 12 rodadas.
3. **Na segunda reprovação pelo mesmo critério, pare.** Escreva a regra e dois exemplos quase iguais com resultados opostos antes de mexer no código.
4. **Atualize a evidência** com o SHA, os números e o CI da rodada atual (L-017).
5. **Não publique commit novo durante a revisão** (L-070).

## Efeitos colaterais e entrada

- **Valide antes de gravar, apagar ou abrir (L-011, 32 vezes).** Uma recusa não pode deixar arquivo, pasta, registro ou migração. Comando de leitura não migra nem cria nada. Teste comparando arquivos e esquema antes e depois.
- **Entrada ausente, parcial ou inválida falha com motivo (L-012, 23 vezes).** Sem valor padrão silencioso.
- **Teste a recusa pela CLI ou API real e confira o motivo**, não só o código de saída (L-006).
- **Não repita na mensagem de erro o valor recusado** (L-036).
- **Em falha, preserve o estado anterior.** Nunca apague o que o processo não criou.

## Documentação

- **O texto precisa bater com o código (L-013, 26 vezes).** Confira cada nome citado com `git grep` e teste cada "só", "nunca" e "sempre" contra todas as saídas.
- **ADR não afirma além do decidido ou medido (L-014, 10 vezes).** O resto fica como proposta.
- **Repositório público (L-002, L-003).** Nada de conversa interna, conta, cobrança, servidor ou link privado.

## Dados e testes

- **Só dado sintético e domínio reservado (L-001, 15 vezes).** Rode `pytest tests/engenharia/test_dominios_reservados.py` ao criar teste. Ele também acusa `modulo.funcao` em texto e docstring, quando parece domínio.
- **Nenhuma string com cara de credencial**, nem falsa (L-038).
- **Validador ou parser pede matriz de casos (L-005, 13 vezes):** os que passam, os que falham, Unicode, negação e variações.
- **Arquivo novo pode cair em teste que varre o repositório (L-106).** Rode os testes de `tests/engenharia/` ligados ao que você tocou.
- **Cobertura mínima de 80% das linhas alteradas.** Teste só por subprocesso não conta; chame a função no mesmo processo (L-032).
- **Complexidade até 10 por função em Python**, inclusive nos testes, e até 15 no web. Divida a função em vez de aumentar a linha de base (L-037, L-108).
- **O job `python` tem limite de tempo.** Cada `python -m raio_x` num teste custa uns 2 segundos (L-042).
- **Teste que mede tempo real leva `@pytest.mark.serie`** ou usa relógio falso (L-044).

## Arquitetura e banco

- **Módulo novo em `src/raio_x` entra em `qualidade/mypy-estritos.txt`** e fica coberto pelo `mypy.ini` (L-043, L-087).
- **Toda leitura e gravação filtra por `workspace_id`**, inclusive itens vindos da fila (L-068).
- **Migração:** use o próximo número livre na `main` na hora de publicar e atualize os testes que contam migrações.
- **Estado terminal só aparece depois do efeito que o cliente lê em seguida (L-088, 7 vezes).** Quem vê `concluida` já encontra o histórico gravado.
- **Releia o cancelamento e o lease dentro da transação**, não só no começo (L-092, L-109).
- **Fonte restrita não deixa conteúdo em nenhum lugar derivado:** vínculo, evento, log ou arquivo temporário (L-067, L-089, L-103).
- **Código HTTP novo entra no OpenAPI** com o formato real da resposta (L-095).

## Coleta

- **Valide o destino na conexão**, inclusive em redirecionamento e `robots.txt` (L-028).
- **Repita a autorização a cada tentativa**, não só na primeira (L-076).
- **Aplique os limites de tempo e tamanho antes de consumir o recurso**, contando o conteúdo já descompactado (L-075).
- **Permissão de uma fonte não passa para outra** pelo caminho das pistas (L-056, L-062).

## Evidências

- **Um vínculo a mais não é uma evidência a mais.** Conflito exige duas evidências distintas (L-104).
- **Observação divergente não confirma a afirmação** (L-107).
- **Cuidado com negação ao separar frases (L-114, 11 vezes).** Ponto em número ou abreviação não encerra a frase. Na dúvida, o resultado é inconclusivo.

## Processo

- **Compare o diff com os caminhos sensíveis antes de entregar (L-007, 9 vezes)**, contando arquivos removidos e renomeados.
- **Parta da `main` atual (L-008, 19 vezes).** Não empilhe um PR sobre outro ainda aberto.
- **Sem subtítulo entre `## Evidência` e `Comando:`** (L-024).
- **Escopo do título sem acento:** `feat(evidencias): ...` (L-022).
- **Um responsável por PR.** Dois agentes na mesma branch já causaram retrabalho (L-035).
- **Comece o dia pelos laudos.** Leia o último laudo de cada PR aberto e compare o SHA com o atual; já houve laudo aprovado esquecido (L-079).
