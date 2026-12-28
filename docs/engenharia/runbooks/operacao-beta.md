# Runbook: operação do Beta

Para quem opera o Sift instalado por tag numa máquina local ([modo B da instalação](../../instalacao.md#modo-b-implantar-uma-tag)). Cobre subir, parar, atualizar, voltar de versão, backup, restauração e erros comuns. No modo A (clone), valem os mesmos comandos do `sift`, com `.venv/bin/sift` e `saida/` do clone; não há reversão automática.

O que ainda depende de medição ou da jornada final está em [Pendências do Beta](#pendências-do-beta).

## Antes de começar

Os blocos deste runbook usam estas variáveis. Defina-as no terminal, uma vez por sessão:

```bash
export SIFT_LOCAL_ROOT=~/.local/share/sift-local
export SAIDA="$SIFT_LOCAL_ROOT/saida" PORTA=8000
SIFT="$SIFT_LOCAL_ROOT/atual/.venv/bin/sift"
```

Os comandos `scripts/...` rodam na pasta do clone.

**Não rode testes, `./verificar.sh` nem `scripts/staging.sh` neste terminal.** Eles podem usar as mesmas variáveis e agir nos seus dados. Abra outro terminal, sem elas.

**Não abra o Sift à rede no Beta.** Ele é para uso nesta máquina, no endereço padrão `127.0.0.1`, e não tem login. O `subir.sh` escuta nesse endereço e não tem opção para mudar isso. O comando `sift web --host` aceita outro endereço: não o use assim, nem com proxy reverso, túnel aberto ou redirecionamento de porta.

## Subir

```bash
"$SIFT_LOCAL_ROOT/atual/subir.sh" --rapido
```

A aplicação ocupa o terminal e escreve nele os avisos e uma linha JSON por evento. Para guardar o log em arquivo:

```bash
mkdir -p "$SIFT_LOCAL_ROOT/logs"
"$SIFT_LOCAL_ROOT/atual/subir.sh" --rapido 2>> "$SIFT_LOCAL_ROOT/logs/sift.log"
```

Confira em outro terminal:

```bash
curl -fsS "http://127.0.0.1:$PORTA/api/status"; echo
readlink "$SIFT_LOCAL_ROOT/atual"
```

O JSON traz `saida`, a pasta de dados em uso, e `ia.configurado`. O `readlink` mostra a versão ativa.

## Parar

Use `Ctrl+C` no terminal da aplicação. Se o terminal foi fechado e ela continuou no ar, encerre pelo processo, com as [variáveis](#antes-de-começar) definidas. Use a porta numérica exata. O comando recusa valores vazios ou com caracteres não numéricos.

```bash
[[ ${PORTA:?} =~ ^[0-9]+$ ]] && pkill -TERM -f "raio_x web .*--porta ${PORTA}( |\$)"
```

Uma tarefa que estava rodando volta à fila na próxima subida, e os itens já concluídos não são refeitos ([executor e subida](../execucao-tarefas.md#executor-e-subida)). Tarefa pausada continua pausada.

## Atualizar

1. [Pare](#parar) a aplicação. O backup da implantação não é uma fotografia da pasta em uso.
2. Leia as notas da versão no [release](https://github.com/RafaelMKn/Sift/releases).
3. Implante a tag nova, na pasta do clone:

   ```bash
   git fetch --tags origin
   scripts/implantar.sh v1.2.4
   ```

4. [Suba](#subir) e confira a versão, a fila e o histórico de lotes.

Se a implantação falhar, a versão ativa e os dados ficam como estavam: suba de novo a versão atual e veja o motivo na saída do script. A pasta `<tag>.falhou-<UTC>`, se aparecer, serve só para diagnóstico; apague-a depois. As versões antigas continuam no disco; apague à mão as que não vai reverter. Detalhes no [runbook de release](release.md#implantar-numa-máquina-local).

A versão nova pode mudar o formato dos dados ao subir, e a anterior não abre um banco mais novo. Por isso, nunca volte só o código: use a reversão abaixo, que devolve os dois juntos.

## Voltar de versão

Com a aplicação ainda no ar, veja se a reversão é possível. Este comando não muda nada:

```bash
scripts/reverter.sh --verificar
```

Se responder `Reversão possível`, [pare](#parar) a aplicação e reverta:

```bash
scripts/reverter.sh
```

O script restaura o backup feito na última implantação e volta `atual` para a versão anterior. **O que foi gravado depois da atualização sai de `saida/`** e fica guardado em `saida.anterior-<UTC>-<id>`, ao lado dela. Suba e confira.

A reversão volta uma versão só e vale uma vez por implantação. Na primeira implantação não há versão anterior: o caminho de volta é [restaurar um backup](#restaurar) ou voltar ao clone. Mais casos no [runbook de rollback](rollback.md).

## Apagar um contato

Para atender a um pedido de exclusão de telefone ou e-mail. O comando age por alvo (empresa ou unidade) e apaga todos os telefones e e-mails dele, inclusive os de canal de atendimento. Você não digita o contato, e ele não aparece na saída. O mesmo contato sai dos outros alvos do Workspace que o têm, e cada um deles fica excluído também. **O que é apagado não volta.**

Enquanto a exclusão vale, o alvo não é acionável, não entra em exportação e não aceita leitura nova nem contato do cadastro.

Uma leitura que chega a ele (o site dele, um redirecionamento para esse site ou o CNPJ dele numa página) também é recusada, e as páginas que aquela investigação guardou são descartadas, salvo as que já serviam a outro alvo sem exclusão. A leitura de outra empresa segue quando ela tem um CNPJ diferente do CNPJ do alvo ou foi liberada com `desfazer-exclusao`. Uma leitura que o Sift não liga ao alvo é, para ele, outra empresa: a proteção aí é o bloqueio.

### Achar o alvo

O comando pede o tipo (`company` ou `establishment`) e o ID, que saem nas colunas `alvo_tipo` e `alvo_id` do CSV exportado. O ID de uma empresa também é o fim do endereço da página dela (`/empresas/<ID>`). Unidade (estabelecimento) é um alvo à parte: com a aplicação no ar, os IDs das unidades saem no campo `unidades` de `curl -fsS "http://127.0.0.1:$PORTA/api/empresas/<ID>"`, com o ID da empresa.

### Simular e apagar

Uma empresa lida depois da exclusão pode trazer o mesmo telefone ou e-mail. Para ele não aparecer, bloqueie-o **antes de parar a aplicação**, em Listas, "Bloquear um contato": depois de apagado, o valor não está mais no Sift para copiar.

[Pare](#parar) a aplicação e simule. `AUTOR` é o seu nome: fica no registro e não pode ter telefone nem e-mail, nem em `desfazer-exclusao`.

```bash
ALVO_TIPO=company ALVO_ID=troque-pelo-id AUTOR="Seu Nome"
"$SIFT" apagar-contato --saida "$SAIDA" --alvo-tipo "$ALVO_TIPO" --alvo-id "$ALVO_ID" --autor "$AUTOR"
```

Sem `--confirmar`, nada muda. Confira a resposta:

| Na resposta | O que é |
| --- | --- |
| `registros=N` | Linhas do banco que vão mudar |
| `sem_alvo=N` | Observações sem alvo da página do próprio lead (carga do Beta antigo). Saem junto, mesmo que o contato da página seja de um terceiro |
| `paginas=N` | Páginas guardadas com o contato, que serão apagadas, mesmo as que nada mais usa |
| `outros_alvos=N` e `outro alvo com o mesmo contato: …` | Outros alvos que vão perder o contato e ficar excluídos |
| `bloqueios=N` | Bloqueios desse contato. Continuam valendo e guardam o valor |
| `arquivo com o contato, não apagado: …` | Arquivo de `saida/` que o comando não apaga |
| `não lido, confira à mão: …` | Arquivo ou pasta de `saida/` que não abriu, por estar estragado, com senha ou sem permissão. A exclusão segue |
| `O contato do alvo está no histórico de vendas guardado. …` | Ver [Contato no histórico de vendas](#contato-no-histórico-de-vendas) |
| `O contato do alvo está escrito num critério do cliente ideal (versão N), …` | Ver [Contato num critério do cliente ideal](#contato-num-critério-do-cliente-ideal) |
| `Há contato do alvo sem bloqueio ativo: …` | Bloqueie antes de confirmar, como acima |

**Confira os outros alvos antes de confirmar.** Um telefone repetido em várias empresas, como o de um escritório de contabilidade, sai de todas. Com `registros=0` (alvo sem contato gravado), confirmar mesmo assim impede leitura nova do alvo.

**Guarde a saída.** Depois de apagar, o comando não lista de novo os outros alvos nem os arquivos. Então confirme:

```bash
"$SIFT" apagar-contato --saida "$SAIDA" --alvo-tipo "$ALVO_TIPO" --alvo-id "$ALVO_ID" --autor "$AUTOR" --confirmar
```

O fim esperado é `Exclusão concluída.`, ou `O alvo já está excluído: nada mudou.` se não havia o que fazer. Repetir num alvo já excluído também apaga o que ainda estiver guardado de páginas lidas para ele. Ao confirmar, o comando também apaga o conteúdo de página sem referência do Workspace. Depois, apague à mão os arquivos listados, confira os não lidos e cuide dos [backups antigos](#backups-antigos). O caminho listado é relativo a `$SAIDA`; a parte do nome que tem o contato aparece como `[contato apagado]`.

### Contato no histórico de vendas

O histórico de ganhos e perdidos não aceita troca de valor, e o comando não o remove sozinho. Com o contato do alvo num texto dele (a oferta de uma linha ou o texto de uma proposta), a simulação avisa e o `--confirmar` é recusado antes de qualquer troca.

1. Guarde a planilha que você enviou: o Sift não a devolve, e a remoção apaga todas as linhas e propostas do histórico.
2. [Suba](#subir) a aplicação. Em outro terminal, veja o ID em `historico.id` e remova o histórico:

   ```bash
   curl -fsS "http://127.0.0.1:$PORTA/api/icp/historico"; echo
   HISTORICO_ID=troque-pelo-id
   curl -fsS -X DELETE "http://127.0.0.1:$PORTA/api/icp/historico/$HISTORICO_ID"
   ```

3. [Pare](#parar) a aplicação, simule de novo e confirme.

A planilha pode ser enviada de novo, sem o contato. Depois de apagado, o Sift não o reconhece mais para avisar.

### Contato num critério do cliente ideal

Uma versão salva do cliente ideal não muda. Com o contato do alvo num critério dela, a simulação avisa, diz em qual versão, e o `--confirmar` é recusado sem trocar nada: mantenha o contato bloqueado e avise quem cuida do Sift. A tela Estratégia não salva nem ativa critério com um contato inteiro; o aviso vale para versões gravadas antes disso ou por fora da tela.

### Se o comando parar no meio

Se o `--confirmar` for interrompido ou responder com falha, a exclusão pode ter ficado pela metade, com o alvo já fora dos acionáveis. Até ela terminar, o banco aceita, naquele Workspace, trocar valores antigos pelo marcador, o que normalmente ele recusa: termine antes de subir a aplicação. Rode o comando **sem** `--confirmar`, com qualquer alvo do Workspace: ele lista cada `exclusão incompleta: <tipo> <id>`. Repita com `--confirmar` **num dos alvos listados**, o que termina todas as incompletas. Não confirme num alvo que não está na lista só para terminar outro: isso o exclui.

Se nenhuma aparecer, simule o alvo do pedido. Sem a frase `O alvo já está excluído: nada mudou.`, confirme de novo.

### Desfazer

```bash
"$SIFT" desfazer-exclusao --saida "$SAIDA" --alvo-tipo "$ALVO_TIPO" --alvo-id "$ALVO_ID" --autor "$AUTOR"
```

Libera o alvo para leitura nova e não recupera o que foi apagado. Vale para um alvo por vez: os outros que dividiam o contato continuam excluídos. Uma exclusão incompleta precisa terminar antes.

### Backups antigos

Os backups e as cópias antigas ainda têm o contato. Depois de apagar:

1. Faça um [backup novo](#fazer-backup).
2. **Antes do próximo passo, saiba o que perde:** ele apaga o backup da última implantação, do qual a [volta de versão](#voltar-de-versão) depende. Até a próxima implantação, `scripts/reverter.sh` recusa. Num pedido de exclusão, esse backup sai mesmo assim, ao contrário da regra de [Descartar cópias antigas](#descartar-cópias-antigas).
3. Apague todas as cópias anteriores ao backup novo: os arquivos antigos de `~/backups-sift`, tudo em `$SIFT_LOCAL_ROOT/backups`, as pastas `saida.anterior-*` ao lado de `saida/`, as pastas de ensaio `~/ensaio-restauracao.*` e as cópias guardadas fora da máquina.
4. CSV já baixado ou enviado não muda: apague e avise quem recebeu.

Anote fora do Sift a data, o tipo e o ID do alvo do pedido e dos outros listados, nunca o contato. Se um dia restaurar um backup anterior ao pedido, **repita a exclusão antes de subir a aplicação**.

### O que o comando não alcança

- Um contato que o Sift não reconhece no alvo, por exemplo um número que só aparece dentro de uma página guardada, escrito sem DDD num texto ou disfarçado.
- Arquivo solto dentro de `saida/banco/`, atalho (link) e arquivo compactado dentro de outro compactado.
- Arquivos em formato que ele não lê, como PDF. Os `.zip` e `.gz` de `saida/` são lidos.
- O que sai como `não lido`: abra e confira à mão. Se tiver o contato, ou se não der para abrir, apague o arquivo.
- O que está fora de `saida/`: log, CSV baixado, backup e outras cópias.
- Os bloqueios de contato, que guardam o valor de propósito.

## Fazer backup

A implantação faz um backup sozinha; a aplicação em uso não faz. Pare a aplicação e rode:

```bash
"$SIFT" backup "$SAIDA" ~/backups-sift/
```

O comando cria a pasta, se faltar, e imprime o caminho do arquivo `sift-backup-<UTC>.tar.gz`. O arquivo tem dados de empresas e **não é criptografado**: guarde uma cópia fora da máquina, em lugar protegido.

O backup cobre `saida/`, com os dois bancos SQLite. Ficam de fora:

- o `.env`, com as chaves: guarde-as num cofre de senhas;
- o [catálogo regional](../catalogo.md), se a raiz dele estiver fora de `saida/`: o caminho de volta é reimportar ou `sift catalogo reverter`;
- o código, que volta pela tag.

## Restaurar

Primeiro ensaie numa pasta vazia, sem tocar nos dados atuais. Ela é criada fechada para os outros usuários da máquina, e os dados vão para dentro dela. Troque o nome do arquivo pelo seu:

```bash
BACKUP=~/backups-sift/sift-backup-20261231T120000Z.tar.gz
TESTE_RESTORE="$(mktemp -d "$HOME/ensaio-restauracao.XXXXXXXX")" &&
  "$SIFT" restaurar "$BACKUP" "$TESTE_RESTORE/saida"
```

Apague a pasta criada para o ensaio com `rm -r -- "${TESTE_RESTORE:?}"`. Só prossiga se o ensaio terminou com `Restaurado em:`. Pare a aplicação e restaure os dados em uso.

```bash
"$SIFT" restaurar "$BACKUP" "$SAIDA" --substituir
```

A pasta que estava em uso não é apagada: vira `saida.anterior-<UTC>-<id>`. Antes de subir, confira os arquivos com o bloco de conferência do [runbook de restore](restore.md#restaurar-saida), com `BACKUP` e `SAIDA` exportadas (`export BACKUP SAIDA`). O resultado esperado é `igual`.

Use a mesma versão do Sift que fez o backup, ou uma mais nova.

## Descartar cópias antigas

Cada `saida.anterior-<UTC>-<id>`, cada arquivo de `$SIFT_LOCAL_ROOT/backups` e cada arquivo de `~/backups-sift` é uma cópia dos dados, sem criptografia, e nenhuma é apagada sozinha. Depois de conferir a versão e os dados, apague à mão as que não vai usar. Mantenha o backup da última implantação: a [reversão](#voltar-de-versão) depende dele.

## Erros comuns

| Mensagem ou sintoma | Causa | O que fazer |
| --- | --- | --- |
| `.venv não existe. Rode sem --rapido na primeira vez.` | O ambiente da pasta não foi instalado | No clone, rode `./subir.sh`. No modo B, implante a tag de novo |
| `Node.js 26.x (npm) não encontrado.` | npm fora do `PATH` | Instale o Node da `.nvmrc` ou rode `nvm use` |
| `address already in use` | A porta está ocupada, talvez por outra janela do Sift | [Pare](#parar) a outra ou suba com outra `PORTA` |
| `provedor de IA ativo não confirmado` | Falta a chave do provedor ativo | Preencha o `.env` certo ([configurar a IA](../../instalacao.md#configurar-a-ia)) e reinicie. Sem chave, a verificação fica pendente |
| A chave está no `.env` da raiz e o aviso continua | Há outro `.env` dentro da pasta da versão (versões anteriores o criavam ao subir sem `--rapido`) | Apague `"$SIFT_LOCAL_ROOT/atual/.env"` e reinicie com `--rapido` |
| A fila aparece vazia depois de subir | `SAIDA` não foi definida ou aponta para outra pasta | Compare `saida` em `/api/status` com a pasta esperada |
| `/` responde `{"detail":"Not Found"}` e `/api/status` funciona | Falta `web/dist` | No clone, rode `./subir.sh` sem `--rapido`. No modo B, implante a tag de novo |
| `Servidor recusado: Migração aplicada … ou o banco é de uma versão mais nova do Sift.` | O código é mais antigo que os dados | Suba a versão mais nova ou [volte de versão](#voltar-de-versão) pelo script |
| `usa a versão de esquema …, mais nova que a suportada` | O mesmo, num arquivo JSON | O mesmo |
| `… já existe. Para voltar a ela use reverter.sh; para reinstalar, mova a pasta.` | A tag já foi implantada | Mova a pasta da versão e implante de novo |
| `tag … não existe em …` | O clone não tem a tag | `git fetch --tags origin` |
| `smoke falhou em …; o symlink 'atual' não foi trocado.` | O teste de fumaça da versão nova reprovou. Se a saída tem `FastAPI de teste não ficou pronto`, o servidor de teste demorou demais para subir, o que acontece com a máquina ocupada | A versão ativa segue valendo. No caso da máquina ocupada, feche o que estiver pesando e implante de novo; se a máquina for lenta, aumente a espera com `SIFT_SMOKE_ESPERA_S` ([variáveis](release.md#variáveis)). Com outra mensagem, ou se repetir com a máquina livre, guarde a saída e abra uma issue |
| `… foi a primeira implantação: não há versão anterior para voltar.` | Não há para onde reverter | [Restaure um backup](#restaurar) |
| `sem registro de implantação em …; nada para reverter.` | A última implantação já foi revertida | Para outra versão, implante a tag dela |
| `Backup recusado: Banco incompleto: falta …` | Um dos dois bancos sumiu de `saida/banco/` | Não apague o outro. Restaure o último backup íntegro |
| `Restauração recusada: …` | Arquivo corrompido, incompleto ou destino com dados | Nada mudou. Use outro backup ou, se o destino tem dados, `--substituir` |

Se nada disso resolver, abra uma [issue de bug](https://github.com/RafaelMKn/Sift/issues/new?template=bug.yml) com a versão, o comando e a mensagem. Não cole chave, dado de cliente nem página coletada. Falha de segurança segue a [política de segurança](../../../SECURITY.md), sem issue pública.

## Política de fontes, em resumo

A regra completa é o [manifesto de fontes](../../coleta/politicas-fontes.md). Para operar, guarde isto:

- **O Beta não lê os termos de uso dos sites. Respeitá-los é responsabilidade do operador** ([#189](https://github.com/RafaelMKn/Sift/issues/189)).
- **A coleta do Beta é só HTTP, sem navegador** ([#172](https://github.com/RafaelMKn/Sift/issues/172)). A página que depende de JavaScript fica marcada com `renderizacao_necessaria` e não é renderizada.
- A coleta de sites respeita o `robots.txt` e o limite de ritmo por domínio e não contorna bloqueio, captcha ou login ([decisão 1](../../coleta/politicas-fontes.md#decisões-registradas)).
- Uma fonte de prioridade P1 indisponível não impede o release se os gates estiverem satisfeitos ([#57](https://github.com/RafaelMKn/Sift/issues/57)).

As atribuições exigidas pelas fontes estão no [checklist de release](checklist-release-beta.md#marca-licença-e-atribuições).

## Arquivos antigos com razão social e CPF

Quem usou o comando da zona de abertura com `--cnpj` antes da [#271](https://github.com/RafaelMKn/Sift/issues/271) pode ter no disco um `zona_abertura_resultado.json` com a razão social, que em MEI pode trazer o nome e o CPF do titular. O Sift não apaga esses arquivos. Siga [Apague os resultados antigos](../site.md#consulta-avulsa-de-cnpj-brasilapi) para achar e apagar, inclusive as cópias em backups.

## Pendências do Beta

Não há número aqui porque ainda não há medição. Não use estimativa no lugar.

| O que falta | Onde sai |
| --- | --- |
| Memória, CPU e disco recomendados para a máquina | [#51](https://github.com/RafaelMKn/Sift/issues/51) |
| Quantas empresas e quantas execuções simultâneas a operação aguenta | [#51](https://github.com/RafaelMKn/Sift/issues/51) |
| Tempo e custo de IA por Lead | [#51](https://github.com/RafaelMKn/Sift/issues/51) |
| Limites definitivos de saltos, páginas e ações por investigação | [#51](https://github.com/RafaelMKn/Sift/issues/51) |
| Hipótese de oportunidade por IA, só com a Anthropic ([aviso](../../instalacao.md#configurar-a-ia)) | [#326](https://github.com/RafaelMKn/Sift/issues/326) |
| Passo a passo da jornada completa, do objetivo ao CSV | [#56](https://github.com/RafaelMKn/Sift/issues/56) |
| Carga real do catálogo do RJ | [#116](https://github.com/RafaelMKn/Sift/issues/116), com decisão do Rafael |
