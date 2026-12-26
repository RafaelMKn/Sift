# Runbook: staging local num servidor da equipe

Escopo: o ambiente de staging do Sift que roda num servidor da equipe, para testar o app de verdade antes e depois dos merges. É o [staging local do EF.17](release.md#staging-local) (mesmo `scripts/implantar.sh`) com um serviço de fôlego curto por cima. Não é produção e nunca vira produção.

## Regras fixas

- **Escuta só em `127.0.0.1`.** Não existe opção de host. Nada de porta pública, proxy reverso, túnel aberto, domínio, firewall ou DNS. O acesso é pelo navegador do próprio servidor (`http://127.0.0.1:18761`) ou por túnel SSH aberto pelo mantenedor, na máquina dele: `ssh -L 18761:127.0.0.1:18761 <usuário>@<servidor>`.
- **IA só simulada.** O serviço troca as etapas de verificação e análise por respostas fixas, sem chamada externa. O ambiente do serviço é mínimo (`env -i`): a única variável de IA é `OPENAI_API_KEY=ficticia-staging`. Uma chave que não comece com `ficticia`, ou `SIFT_ALLOW_LOCAL_CLI=1`, aborta a subida.
- **Dados só sintéticos.** A coleta lê as páginas de `tests/e2e/sites/` e recusa qualquer outra URL; conexões de saída para fora de loopback e resolução de nomes externos levantam erro dentro do processo. Os leads de exemplo vêm de `scripts/staging-lote-exemplo.csv`.
- **Sem agendador.** Atualizar é um comando manual. Se um dia precisar agendar, defina com o mantenedor um agendador próprio do projeto; nunca cron do sistema.

## Parâmetros

| Item | Valor |
| --- | --- |
| Porta | `18761` (`PORTA`; só dígitos, sempre lidos em decimal: `08080` é a porta `8080`) |
| Raiz | `~/.local/share/sift-staging` (`SIFT_LOCAL_ROOT`) |
| Dados | `<raiz>/saida` (`SAIDA`), sintéticos |
| PID | `<raiz>/run/staging.pid` |
| Log do serviço | `<raiz>/logs/staging.log` |
| Backups | `<raiz>/backups/antes-<tag>-<UTC>.tar.gz`, um por atualização |
| Versões | `<raiz>/<tag>/`; `<raiz>/atual` aponta para a ativa |
| Espelho de código | `<raiz>/fonte.git` (repositório bare local; recebe só o que você busca) |

Cada versão ocupa cerca de 1,6 GiB (`.venv`, `node_modules` e `web/dist`). Apague à mão as versões antigas que não vai reverter.

## Subir, parar e conferir

Os scripts do staging são chamados com `bash` e não dependem do bit de execução.

```bash
export SIFT_LOCAL_ROOT=~/.local/share/sift-staging PORTA=18761   # os padrões; só para ficar explícito
bash scripts/staging.sh subir        # sobe `atual` em 127.0.0.1:18761 e espera responder
bash scripts/staging.sh status       # PID, prioridade, RSS, CPU, versão no ar (sai com 3 se parado)
bash scripts/staging.sh logs 100     # últimas linhas do log do serviço
bash scripts/staging.sh lote 1       # envia o CSV sintético pela API e espera concluir
bash scripts/staging.sh parar        # pede o encerramento e força depois de 20 s
```

O lote enviado é gravado no banco de `<raiz>/saida/banco/`, como no `sift web`, e por isso aparece também quando os mesmos dados são abertos pela aplicação. Numa versão antiga, sem execução durável, ele fica só nos arquivos JSON de `saida/lotes/`. Se o banco for recusado (ilegível ou de versão mais nova), o servidor não sobe e a mensagem começa com `Servidor recusado:`.

`subir` recusa se a porta já estiver em uso. Com a CPU do servidor cheia, a primeira resposta pode levar minutos porque o processo roda na prioridade mais baixa (ver [limites](#limites-de-recurso)); `STAGING_ESPERA_S` (padrão 300) é o tempo de espera.

Versão no ar: o endereço `http://127.0.0.1:18761/staging/versao` (navegador ou qualquer cliente HTTP) devolve `tag`, `commit`, `arvore` (hash do conteúdo do commit, quando implantada por `staging-atualizar.sh`), `ia` (`simulada`) e `escuta`. Para provar que o código servido é o de um commit do GitHub, compare `arvore` com a árvore desse commit (`git rev-parse <commit>^{tree}`; no GitHub, o campo `commit.tree.sha` do commit): o nome da tag sozinho não prova nada.

O servidor (`scripts/staging-servidor.py`) é o do diretório de scripts de quem opera, não o da versão implantada. Por isso o staging sobe qualquer versão do Sift, inclusive uma `main` que ainda não traz os scripts do staging; ele usa o `.venv`, o `src/`, o `web/dist` e as páginas sintéticas da versão em `atual`.

## Atualizar (manual)

```bash
bash scripts/staging-atualizar.sh main            # ou uma tag SemVer (vX.Y.Z[-pre]) ou um commit
```

O comando: busca o ref em `SIFT_STAGING_FONTE` (padrão: o repositório do script); para o serviço (o backup de `saida/` pede o app fechado); roda `scripts/implantar.sh` (extrai a versão, `uv sync --frozen`, `npm ci`, build, backup, smoke E2E de URL avulsa e CSV, troca atômica de `atual`); sobe a versão nova e roda um lote sintético ponta a ponta.

**Regra de falha: o serviço que estava no ar continua respondendo.**

| Onde falha | O que acontece |
| --- | --- |
| ref, origem ou variável recusados, ou busca do ref | nada é tocado; o serviço nem chega a parar |
| implantação (preparo, backup, smoke) | `atual` não muda e a versão antiga volta a subir |
| Ctrl-C ou encerramento do script **antes** da troca de `atual` (inclusive depois de o registro da candidata ser gravado e antes de a troca de `atual`) | a versão antiga volta a subir; o registro de implantação volta ao que era, então `staging.sh reverter` continua disponível |
| Ctrl-C ou encerramento do script **depois** da troca de `atual` e antes do fim do lote | volta para a anterior (`staging.sh reverter`), como na linha abaixo |
| versão nova implantada, mas não sobe ou reprova no lote | volta sozinho para a anterior (`staging.sh reverter`) |
| a reversão automática é recusada ou falha | o serviço não fica parado: sobe a versão que `atual` apontar, e a mensagem diz que ela **não foi validada**; confira `status` e `/staging/versao` |

O `implantar.sh` guarda uma cópia do registro (`<raiz>/estado`) antes de gravar o da candidata e a restaura se a troca de `atual` não acontecer; se `atual` já aponta para a candidata, a promoção vale e nada é desfeito. O script de atualização guarda a versão ativa antes de começar e compara com `atual` na saída: é assim que sabe se a troca já aconteceu, em qualquer ponto da interrupção. As pastas das versões nunca são apagadas pela atualização. O encerramento (`kill` sem `-9`) chega ao script depois que o comando em andamento termina (a subida, por exemplo); um `kill -9` não deixa o script agir (nem o `implantar.sh` restaurar o registro), e nesse caso use `bash scripts/staging.sh status` e, se a versão no ar for a nova sem lote validado, `bash scripts/staging.sh reverter`.

**Ambiente da implantação.** `implantar.sh` roda com `env -i` e só recebe `PATH`, `HOME`, `LC_ALL`, caches, proxies e certificados, além das variáveis do próprio staging (`SIFT_LOCAL_ROOT`, `SAIDA`, `PORTA`, `SIFT_PY`, `PREPARAR_CMD`, `SMOKE_CMD`, `WEB_DIST_TAR`, `SIFT_SMOKE_ESPERA_S`). Depois disso vêm os valores fixos `LANG=C.UTF-8`, `PYTHON_DOTENV_DISABLED=1`, `SIFT_ALLOW_LOCAL_CLI=0`, a chave de IA fictícia e `SIFT_REPO` (o espelho). Como vêm por último, eles sempre vencem. Variável de IA, token ou segredo do operador que não esteja nessas listas não chega ao preparo.

**Valores repassados são validados antes de qualquer efeito** (a recusa sai com exit 1, nomeia a variável, **não mostra o valor** e termina com "O serviço não foi tocado."):

| Variável | Valor aceito |
|---|---|
| Proxy (`http_proxy`, `https_proxy`, `HTTP_PROXY`, `HTTPS_PROXY`, e qualquer nome com `proxy` repassado por `STAGING_DEPLOY_ENV`, como `PIP_PROXY`) | `[esquema://]host[:porta]`, com barra final opcional. Recusa usuário e senha (`usuario:senha@`), caminho, parâmetros de consulta e fragmento |
| `no_proxy`, `NO_PROXY` | lista de hosts, domínios e blocos separados por vírgula; sem `@` |
| Qualquer outra variável cujo valor seja uma URL (`UV_INDEX_URL`, `PIP_INDEX_URL`, `npm_config_registry`...) | `esquema://host[:porta][/caminho]` sem usuário, senha, consulta nem fragmento |
| `PREPARAR_CMD`, `SMOKE_CMD` | não são conferidos: são comandos do operador, não endereços. O script não os imprime nem registra, mas não ponha credencial dentro deles |

**Política para proxy autenticado:** o script **não** repassa proxy com usuário e senha. Aponte `http_proxy`/`https_proxy` para um proxy sem credencial (por exemplo, um encaminhador local que faça a autenticação) ou deixe as variáveis de proxy fora do ambiente. Isso vale também para índice de pacotes e registro com credencial na URL. O que o script **não** garante: segredo escondido no caminho de uma URL (`https://host/<segredo>/...`) não é detectável, e o que `uv`, `npm` ou o comando do preparo imprimem em seu próprio terminal não é filtrado por este script.

Para repassar mais uma variável, liste o nome em `STAGING_DEPLOY_ENV`, separado por vírgula ou espaço. A leitura é em **tokens literais**: nada é expandido (um `*` não vira nomes de arquivos do diretório atual, `$(...)` e crase não executam) e quebra de linha ou tab ficam dentro do item. A validação tem duas etapas:

1. **Forma, para todos os itens, antes de qualquer regra.** Cada item precisa casar `^[A-Za-z_][A-Za-z0-9_]*$` (só o nome de uma variável, sem `=valor`). Item que não casa é recusado com uma mensagem genérica, **sem repetir o conteúdo**: `STAGING_DEPLOY_ENV: item inválido na posição N; use só nomes de variáveis. O serviço não foi tocado.` (`N` conta de 1).
2. **Regras, só para nomes já validados** (por isso essas mensagens podem citar o nome). A regra é de bloqueio por padrão:

| Nome em `STAGING_DEPLOY_ENV` | Resultado |
|---|---|
| IA ou provedor (`OPENAI_*`, `ANTHROPIC_*`, `OPENROUTER_*`, `CLAUDE_*`, `AZURE_*`, `GEMINI_*` etc.), nome com `KEY`, `TOKEN`, `SECRET`, `PASSW`, `CREDENTIAL` ou `AUTH`, `*_BASE_URL`, `*_API_BASE`, `*_API_URL`, `*_ENDPOINT`, `*_MODEL`, `*_PROVIDER` | Recusado: "é reservada" |
| Configuração do Sift e do processo (`SIFT_*`, `RAIO_X_*`, `CRAWL4AI_*`, `PYTHON*`, `LD_*`, `GIT_*`, `BASH_*`, `NODE_*`, `LANG`, `LC_*`, `DATABASE_URL`, `ENV`, `IFS`) | Recusado: "é reservada" |
| Nome que já faz parte da lista padrão | Recusado: "já é repassada" |
| `UV_*`, `npm_config_*`, `NPM_CONFIG_*`, `PIP_*`, `TZ`, `CI`, `NO_COLOR`, `FORCE_COLOR`, `PLAYWRIGHT_BROWSERS_PATH`, desde que fora das linhas acima | Repassado |
| Qualquer outro nome | Recusado: "fora da lista permitida" |

A recusa, em qualquer das duas etapas, acontece antes de buscar o ref, de criar a raiz e de parar o serviço, com exit 1 e a mensagem "O serviço não foi tocado.". Nunca se imprime o conteúdo de um item malformado, então um `NOME=valor` digitado por engano não vaza o valor. O valor de uma variável nunca é impresso. A IA do staging continua só simulada.

**Origem sem segredo.** O valor de `SIFT_STAGING_FONTE` **nunca** é impresso nem gravado como foi digitado. O terminal e o registro `<raiz>/logs/atualizacoes.log` recebem só um identificador público: `esquema://host[:porta]` para uma URL (`https://host`; `ssh://host` para `ssh://` e para a forma `usuario@host:caminho`), `repositório local` para um caminho ou `file://`, e `origem remota` se o host não puder ser identificado. Usuário, senha, caminho, parâmetros de consulta e fragmento não aparecem. A saída do `git fetch` também não é mostrada (ela repete a URL): se a busca falhar, a mensagem diz só `não consegui buscar '<ref>' em <identificador>`, e para ver o detalhe rode o `git fetch` à mão com a origem. A busca usa `git fetch --no-write-fetch-head`: o Git não grava a origem em `FETCH_HEAD`, e o commit chega numa ref local temporária (`refs/staging-busca/atual`, só com o SHA), apagada ao fim e em qualquer saída do script. Nenhum arquivo do espelho (`FETCH_HEAD`, configuração, `packed-refs`, `logs`) recebe a origem, nem se o script for interrompido. Uma origem que começa com `-`, tem espaço (em URL) ou caractere de controle, ou usa `transporte::` (`ext::`...) é recusada com "origem recusada", sem mostrar o valor, antes de tocar no serviço. O ref inválido também não é repetido na mensagem.

- Ref que não é tag SemVer (por exemplo `main`) vira uma **tag só local** `v0.0.0-stg.<commit>` no espelho `<raiz>/fonte.git`. Nada é enviado ao GitHub e nenhum release é criado; criar tag oficial segue o [runbook de release](release.md) e depende do mantenedor.
- Se o servidor não tem credencial para clonar o repositório, `SIFT_STAGING_FONTE` deve apontar para um checkout local já atualizado da `main`. Com acesso ao GitHub, pode ser a URL do repositório (caminho não exercitado nos testes).
- **Sem checkout atualizado, monte um espelho da `main` pelo conteúdo** (sem credencial no servidor): leia o commit e a lista de arquivos alterados pelo GitHub, baixe os blobs, grave-os sobre o último snapshot conhecido e confira que `git write-tree` devolve a **mesma árvore** do commit (`commit.tree.sha`). Só então faça um commit local com essa árvore, crie a tag local `v0.0.0-main.<commit12>` e atualize com `SIFT_STAGING_FONTE=<espelho> bash scripts/staging-atualizar.sh v0.0.0-main.<commit12>`. O `commit` servido é o do espelho local; o que prova a versão é a `arvore`.
- O mesmo ref duas vezes responde “Nada a fazer”. Para **reimplantar** depois de reverter, mova a pasta antes: `mv <raiz>/<tag> <raiz>/<tag>.revertida-<UTC>` e rode a atualização de novo.
- `PREPARAR_CMD`, `SMOKE_CMD`, `WEB_DIST_TAR` e `SIFT_SMOKE_ESPERA_S` do `implantar.sh` valem aqui. A atualização roda com `nice`/`ionice`; leva cerca de 1,5 minuto com a CPU livre, mais com o servidor carregado.

## Reverter

```bash
bash scripts/staging.sh reverter
```

Primeiro confere os pré-requisitos com o serviço **ainda no ar** (`scripts/reverter.sh --verificar`: registro da última implantação, versão anterior, backup e interpretador). **Reversão recusada não toca em nada**: o serviço continua na versão atual, com o mesmo PID, e o comando sai com erro. Só então para o serviço, roda o [`scripts/reverter.sh`](rollback.md) do EF.17 (restaura o backup de `saida/` e aponta `atual` para a versão anterior) e sobe a versão anterior. Se a restauração falhar mesmo assim (backup corrompido, por exemplo), o `staging.sh` religa a versão atual e sai com erro. Reverte um nível. Os dados de antes da reversão ficam em `<raiz>/saida.anterior-<UTC>-<id>`. Confira em `http://127.0.0.1:18761/staging/versao`: a `tag` volta a ser a anterior.

Se a atualização reprovar na subida ou no lote, ela já volta sozinha para a versão anterior; o comando acima é o caminho manual.

## Provar que só escuta em localhost

```bash
bash scripts/staging.sh escuta
```

Lê os sockets em LISTEN do PID pelo procfs (equivalente ao `ss -ltnp`, que pode não estar instalado) e **falha** se algum endereço não for `127.0.0.1`/`::1`. Depois tenta conectar na mesma porta pelo IP não-loopback do servidor e exige que a conexão seja recusada. Saída esperada:

```
LISTEN do PID <pid>: 127.0.0.1:18761
OK: conexão a <IP do servidor>:18761 recusada (ConnectionRefusedError: [Errno 111] Connection refused).
```

Com `ss` instalado, `ss -ltnp` deve mostrar a porta 18761 em `127.0.0.1:18761`, nunca em `0.0.0.0` nem em `*`. Faça esta prova depois de qualquer mudança de script ou de versão.

## Limites de recurso

Os padrões abaixo supõem um servidor pequeno (2 vCPU e cerca de 4 GiB livres) compartilhado com outras tarefas.

| Controle | Valor | Observação |
| --- | --- | --- |
| CPU | `nice -n 19` (`STAGING_NICE`) | o staging só usa CPU que sobra |
| Disco | `ionice -c2 -n7` | prioridade de E/S mais baixa da classe normal |
| Memória | `prlimit --as=1536 MiB` (`STAGING_MEM_MB`) | limite de memória **virtual** (`RLIMIT_AS`); ao estourar, o processo falha a alocação e o `status` mostra parado |

Sem systemd (`systemd-run --user` não existe) e com o cgroup somente leitura, não há `MemoryMax`. `RLIMIT_AS` é o controle disponível sem root. Se a máquina de destino tiver systemd, prefira `systemd-run --user --scope -p MemoryMax=512M -p CPUWeight=10 bash scripts/staging.sh subir`. Se o servidor ficar lento, pare o staging (`scripts/staging.sh parar`) e avise o mantenedor.

### Consumo medido

Medido sobre o código deste PR em Linux x86_64 com 2 CPUs e Python 3.12.3, com `STAGING_NICE=0` e a versão mínima que os testes montam (sem build do web). Comando:

```bash
bash scripts/staging.sh medir --parado 60 --repetir 20
```

| Situação | RSS | CPU (de 1 vCPU) | Observação |
| --- | --- | --- | --- |
| Parado, 60 s | 115,3 MiB | 0,2 % | serviço no ar, sem requisições |
| Sob lote, 20 lotes seguidos (10,4 s) | 116,1 MiB médio, 116,2 MiB pico | 4,9 % | cada lote: 2 leads sintéticos, cerca de 0,5 s |

O pico total do processo (`VmHWM`) foi 116,2 MiB. Em outra execução do mesmo comando o pico foi 126,9 MiB: trate o resultado como ordem de grandeza (115 a 127 MiB). O lote sintético é pequeno de propósito (duas páginas locais e IA simulada): o número vale para o staging, não para a carga real de produção. A subida leva alguns segundos com a CPU livre (6 s medidos aqui) e é a parte que demora com o servidor cheio.

## O que NÃO fazer

- **Não expor.** Nada de mudar o endereço de escuta, redirecionar a porta, proxy reverso, túnel, domínio, regra de firewall ou DNS. O staging não tem login nem proteção contra a internet.
- **Não usar chave real.** Nem `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` reais, nem `SIFT_ALLOW_LOCAL_CLI=1`. Não copie `.env` real para a raiz do staging. Teste com IA real é prova manual do mantenedor, fora daqui.
- **Não usar dados reais.** `SAIDA` não pode apontar para produção nem para cópia de dados de clientes; só os sintéticos do `scripts/staging-lote-exemplo.csv` e de `tests/e2e/sites/`.
- **Não agendar com cron/systemd timer.** Atualização é manual.
- **Não rodar vários serviços ou lotes pesados em paralelo** enquanto o servidor estiver carregado.
- **Não criar tag oficial nem release** por aqui: ver [release](release.md).

## Desligar de vez

```bash
bash scripts/staging.sh parar
```

Depois apague à mão a pasta `~/.local/share/sift-staging` (versões, dados sintéticos, backups e logs do staging).

Nada fora da raiz foi alterado (não há unidade systemd, cron, regra de rede ou arquivo de sistema).

## Verificação

```bash
.venv/bin/pytest -q tests/engenharia/test_staging_local.py
```

O teste usa raiz e porta temporárias. Cobre: subir (com uma versão que não traz o servidor, como a `main`), escutar só em loopback (inclusive o caso que deve falhar), lote ponta a ponta com IA simulada, recusa de porta em uso e de chave real ou CLI local (com `web/dist` válido e a mensagem exata), bloqueio de saída externa, atualizar (com a `arvore` servida igual à do commit), recusa de ref inválido, atualização que falha sem tirar a versão do ar, versão nova que não sobe e volta sozinha, implantação sem o ambiente do operador, `STAGING_DEPLOY_ENV` que recusa nomes de IA, provedor e configuração (com marcador sintético, sem tirar a versão do ar) e só repassa nomes permitidos, `STAGING_DEPLOY_ENV` com forma inválida (`NOME=valor`, `*` com arquivos no diretório, `$(...)`, crase, item vazio, quebra de linha) recusado sem eco e sem expansão ou execução, origem com senha, consulta, caminho ou fragmento que nunca aparece no terminal, no log nem em arquivo da raiz (busca que funciona e busca que falha), origem de forma perigosa recusada, proxy ou URL de índice com credencial recusados sem eco (com o serviço no ar) e proxy sem credencial repassado, **interrupção (`TERM` e `INT`) depois da troca de `atual` que confere a versão efetivamente servida (a anterior), inclusive com a reversão recusada (o serviço não fica parado)**, reverter até a versão anterior, **reversão recusada que não derruba o serviço** e reversão que falha na restauração e religa a versão atual.
