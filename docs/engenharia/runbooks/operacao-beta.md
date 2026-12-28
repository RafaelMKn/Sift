# Runbook: operação do Beta

Para quem opera o Sift instalado por tag numa máquina local ([modo B da instalação](../../instalacao.md#modo-b-implantar-uma-tag)). Cobre subir, parar, atualizar, voltar de versão, leitura de sites, backup, restauração e erros comuns. No modo A (clone), valem os mesmos comandos do `sift`, com `.venv/bin/sift` e `saida/` do clone; não há reversão automática.

O que ainda depende de medição, de decisão ou de outra issue está em [Pendências do Beta](#pendências-do-beta).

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

O script restaura o backup feito na última implantação e volta `atual` para a versão anterior. **O que foi gravado depois da atualização sai de `saida/`** e fica guardado em `saida.anterior-<UTC>-<id>`, ao lado dela. Suba e confira. Refaça também os bloqueios de contato criados ou desfeitos depois da atualização: essas mudanças não estão no backup.

A reversão volta uma versão só e vale uma vez por implantação. Na primeira implantação não há versão anterior: o caminho de volta é [restaurar um backup](#restaurar) ou voltar ao clone. Mais casos no [runbook de rollback](rollback.md).

Este caminho foi ensaiado em 28/12/2026 num `HOME` temporário, com dados sintéticos: de `ebcbdb0` (banco na migração 0014) para `6513a56` (0021) e de volta. A reversão restaurou o backup, e a versão antiga voltou a abrir os dados; sobre o banco já migrado, ela recusa subir. O ensaio completo, com as duas implantações, levou 159 s, e o `reverter.sh` levou 6 s ([PR #515](https://github.com/RafaelMKn/Sift/pull/515)).

## Ligar e desligar a leitura de sites

A leitura vem **desligada**: a investigação confirma o limite e fica na fila, sem abrir conexão com o site. Isso vale só para a investigação: a **Consulta** e o envio na **Fila** leem o site na hora, com a leitura ligada ou não. Antes da primeira leitura de um site real, cumpra o [checklist](checklist-release-beta.md#primeira-leitura-real-de-um-site). O que a leitura faz está na [instalação](../../instalacao.md#ligar-a-leitura-de-sites).

**Ligar:** [pare](#parar), ponha a linha `SIFT_LER_SITES=1` no `.env` da raiz (`$SIFT_LOCAL_ROOT/.env`; no modo A, o `.env` do clone) e [suba](#subir). As investigações já confirmadas que estavam na fila começam a ser lidas, e a análise delas pode gastar tokens de IA.

**Desligar:** [pare](#parar), apague a linha do `.env`, rode `unset SIFT_LER_SITES` no terminal em que vai subir e [suba](#subir) sem `--ler-sites`. Só o valor `1` é aceito: `0` ou vazio fazem o servidor recusar a subida.

## O que sai sozinho e o que fica

**Sai sozinho:** o conteúdo das páginas de site, 90 dias depois da última coleta que o usou ([#353](https://github.com/RafaelMKn/Sift/issues/353)). É um prazo interno, sem medição. O servidor faz a limpeza ao subir e uma vez por dia, no Workspace `beta`. O trecho citado, a URL e a data continuam. Para conferir ou rodar à mão, ou para outro Workspace:

```bash
"$SIFT" retencao-paginas --saida "$SAIDA" --workspace beta --simular
"$SIFT" retencao-paginas --saida "$SAIDA" --workspace beta
```

Com `--simular`, o comando só conta. A limpeza não alcança a pasta `md/` do lote e da consulta avulsa nem as [cópias antigas](#descartar-cópias-antigas). Detalhes em [descarte de páginas de site](../persistencia-sqlite.md#descarte-de-páginas-de-site).

**Fica até o operador apagar:** os demais dados da empresa e os contatos. Para eles não há prazo automático.

**Histórico de vendas:** o que o Sift guarda dele e as propostas da IA ficam até alguém trocar ou remover o histórico na tela **Estratégia**. Nada disso sai em exportação, e tudo continua nos backups feitos antes. As versões salvas do cliente ideal continuam ([o que fica guardado](../icp-historico.md#o-que-fica-guardado)).

## Apagar um contato

A `main` ainda não tem comando para apagar um contato nem a chave da marca ([#477](https://github.com/RafaelMKn/Sift/issues/477)). Até essa issue entrar, com o texto sobre os backups antigos, não use dado real.

## Durante o piloto

**Comece com até 100 empresas por prospecção.** Com cem, a tela espera cerca de 1 s para mostrar a prospecção; com mil, cerca de 10 s (de 10 a 13 s no relógio). É o tempo de ler o que já foi coletado, não o de coletar.

Medição da [#471](https://github.com/RafaelMKn/Sift/issues/471): dados sintéticos, máquina de 2 núcleos, todas as empresas acionáveis, tempo de processador, o menor de três leituras.

| Leitura | 100 empresas | 1000 empresas |
| --- | --- | --- |
| Meta da prospecção | 0,65 s | 10,26 s |
| Listagem, 50 por página (a da tela) | 0,72 s | 9,53 s |
| Listagem, 1000 por página | 0,77 s | 10,49 s |
| Dossiê de uma empresa | 0,07 s | 0,34 s |

A lista de acionáveis levou 0,98 s com 100 Leads e 3,91 s com 500, o máximo por pedido. A tabela completa está em [Tempo da leitura](../investigacao.md#tempo-da-leitura-471). O QA repetiu só o caso de cem, no [laudo do PR #501](https://github.com/RafaelMKn/Sift/pull/501#issuecomment-8130619071).

**Cada arquivo exportado leva até 500 Leads** ([#509](https://github.com/RafaelMKn/Sift/issues/509)). Uma lista maior é recusada, e a tela pede para dividir em listas menores ([exportação](../exportacao.md#entrega-de-uma-lista)).

**Limite conhecido:** oferta que muda e volta ao que era enquanto as empresas são reavaliadas pode deixá-las fora da lista de prontas (os Leads acionáveis). Para elas voltarem: mude a oferta de novo, espere a reavaliação terminar e volte ao texto original ([#545](https://github.com/RafaelMKn/Sift/issues/545)).

**Anote as falhas da proteção de contato:**

- texto que saiu oculto sem motivo;
- contato ou endereço que saiu e não deveria.

Em cada caso, registre a tela ou o arquivo em que apareceu. **Não copie o contato nem o endereço**, nem em captura de tela.

## Fazer backup

A implantação faz um backup sozinha; a aplicação em uso não faz. Pare a aplicação e rode:

```bash
"$SIFT" backup "$SAIDA" ~/backups-sift/
```

O comando cria a pasta, se faltar, e imprime o caminho do arquivo `sift-backup-<UTC>.tar.gz`. O arquivo tem dados de empresas e **não é criptografado**: guarde uma cópia fora da máquina, em lugar protegido.

O backup cobre `saida/`, com os dois bancos SQLite. Ficam de fora:

- o `.env`, com as chaves: guarde-as num cofre de senhas;
- o [catálogo regional](../catalogo.md), se a raiz dele estiver fora de `saida/`, como no [guia de instalação](../../instalacao.md#catálogo-de-empresas): guarde à parte o pacote e o SHA-256. Na máquina que publica, o caminho de volta é reimportar ou `sift catalogo reverter`;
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

Use a mesma versão do Sift que fez o backup, ou uma mais nova. Depois de subir, refaça os bloqueios de contato criados ou desfeitos depois do backup.

## Descartar cópias antigas

Cada `saida.anterior-<UTC>-<id>`, cada arquivo de `$SIFT_LOCAL_ROOT/backups` e cada arquivo de `~/backups-sift` é uma cópia dos dados, sem criptografia, e nenhuma é apagada sozinha. Depois de conferir a versão e os dados, apague à mão as que não vai usar. A [reversão](#voltar-de-versão) depende do backup da última implantação: sem ele, o script recusa.

Cópia com páginas lidas de sites tem prazo: descarte em até sete dias (168 horas) da criação, inclusive o backup da implantação. Antes disso, gere e valide uma cópia mais nova, como manda [Cópias com páginas de site](restore.md#cópias-com-páginas-de-site).

## Erros comuns

| Mensagem ou sintoma | Causa | O que fazer |
| --- | --- | --- |
| `.venv não existe. Rode sem --rapido na primeira vez.` | O ambiente da pasta não foi instalado | No clone, rode `./subir.sh`. No modo B, implante a tag de novo |
| `Node.js 26.x (npm) não encontrado.` | npm fora do `PATH` | Instale o Node da `.nvmrc` ou rode `nvm use` |
| `address already in use` | A porta está ocupada, talvez por outra janela do Sift | [Pare](#parar) a outra ou suba com outra `PORTA` |
| A investigação confirmada continua na fila | A leitura de sites está desligada | É o esperado; para ligar, veja [a leitura de sites](#ligar-e-desligar-a-leitura-de-sites) |
| `SIFT_LER_SITES aceita só o valor 1.` | A variável tem outro valor, inclusive vazio | Apague a variável para desligar, ou use `1` para ligar |
| `provedor de IA ativo não confirmado` | Falta a chave do provedor ativo | Preencha o `.env` certo ([configurar a IA](../../instalacao.md#configurar-a-ia)) e reinicie. Sem chave, a verificação fica pendente |
| A chave está no `.env` da raiz e o aviso continua | Há outro `.env` dentro da pasta da versão (versões anteriores o criavam ao subir sem `--rapido`) | Apague `"$SIFT_LOCAL_ROOT/atual/.env"` e reinicie com `--rapido` |
| A busca de empresas diz `A prospecção não está ligada nesta instância do app` (503 `prospeccao_indisponivel`) | A aplicação não recebeu o caminho do catálogo | [Ligue o catálogo](../../instalacao.md#ligar-ao-app) e reinicie |
| A busca de empresas diz `A fonte de candidatos não abriu` (503 `fonte_indisponivel`) | O caminho está errado (por exemplo, com `~`) ou a versão publicada não passa na conferência | [Confira a cópia](../../instalacao.md#conferir-a-cópia) com o mesmo caminho que está no `.env` |
| `Execução recusada: não há versão publicada neste catálogo.` | A pasta não é a do catálogo ou o pacote não foi extraído nela | Aponte para a pasta que tem o arquivo `ATUAL`, ou extraia o pacote numa pasta nova |
| `Execução recusada: a versão do catálogo não passou na conferência do manifesto.` | Um arquivo da versão faltou ou mudou | Não edite os arquivos: extraia o pacote em outra pasta nova |
| A fila aparece vazia depois de subir | `SAIDA` não foi definida ou aponta para outra pasta | Compare `saida` em `/api/status` com a pasta esperada |
| `/` responde `{"detail":"Not Found"}` e `/api/status` funciona | Falta `web/dist` | No clone, rode `./subir.sh` sem `--rapido`. No modo B, implante a tag de novo |
| `Servidor recusado: Migração aplicada … ou o banco é de uma versão mais nova do Sift.` | O código é mais antigo que os dados | Suba a versão mais nova ou [volte de versão](#voltar-de-versão) pelo script |
| `usa a versão de esquema …, mais nova que a suportada` | O mesmo, num arquivo JSON | O mesmo |
| `… já existe. Para voltar a ela use reverter.sh; para reinstalar, mova a pasta.` | A tag já foi implantada | Mova a pasta da versão e implante de novo |
| `tag … não existe em …` | O clone não tem a tag | `git fetch --tags origin` |
| `smoke falhou em …; o symlink 'atual' não foi trocado.` | O teste de fumaça da versão nova reprovou. Se a saída tem `FastAPI de teste não ficou pronto`, o servidor de teste demorou demais para subir, o que acontece com a máquina ocupada | A versão ativa segue valendo. No caso da máquina ocupada, feche o que estiver pesando e implante de novo; se a máquina for lenta, aumente a espera com `SIFT_SMOKE_ESPERA_S` ([variáveis](release.md#variáveis); versões sem essa opção esperam 30 s). Com outra mensagem, ou se repetir com a máquina livre, guarde a saída e abra uma issue |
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

A única recomendação em números é a de [quantas empresas por prospecção](#durante-o-piloto) no piloto. O que mais foi medido usa [amostra sintética](../../coleta/medicao-orquestrador.md) e não serve de previsão. Não use estimativa no lugar.

| O que falta | Onde sai |
| --- | --- |
| Memória, CPU e disco recomendados para a máquina | Calibração com empresas reais, depois do Beta ([#339](https://github.com/RafaelMKn/Sift/issues/339)); há só a [medição sintética](../../coleta/medicao-orquestrador.md) |
| Quantas empresas e quantas execuções simultâneas a operação aguenta | [#339](https://github.com/RafaelMKn/Sift/issues/339); há só a [medição sintética](../../coleta/medicao-orquestrador.md) |
| Quanto uma prospecção leva para coletar os sites | Sites e rede reais não foram medidos ([#339](https://github.com/RafaelMKn/Sift/issues/339)) |
| Tempo e custo de IA por Lead | Não medidos ([lacunas](../../coleta/medicao-orquestrador.md#lacunas)) |
| Limites definitivos de saltos, páginas e ações por investigação | Os [sugeridos](../investigacao.md#limites-sugeridos) são hipótese; calibração na [#339](https://github.com/RafaelMKn/Sift/issues/339) |
| Apagar um contato e tratar backups antigos | [#477](https://github.com/RafaelMKn/Sift/issues/477) |
| Tempo da prévia da estratégia e da exportação na máquina de uso | Medidos [antes do piloto](checklist-release-beta.md#antes-do-piloto) |
| Carga real do catálogo do RJ | [#116](https://github.com/RafaelMKn/Sift/issues/116), com decisão do Rafael |
