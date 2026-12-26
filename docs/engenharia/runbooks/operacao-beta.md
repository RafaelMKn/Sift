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
