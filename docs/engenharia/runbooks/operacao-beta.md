# Runbook: operação do Beta

Para quem opera o Sift instalado por tag numa máquina local ([modo B da instalação](../../instalacao.md#modo-b-implantar-uma-tag)). Cobre subir, parar, atualizar, voltar de versão, leitura de sites, apagar um contato, backup, restauração e erros comuns. No modo A (clone), valem os mesmos comandos do `sift`, com `.venv/bin/sift` e `saida/` do clone; não há reversão automática.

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

O script restaura o backup feito na última implantação e volta `atual` para a versão anterior. **O que foi gravado depois da atualização sai de `saida/`** e fica guardado em `saida.anterior-<UTC>-<id>`, ao lado dela. Antes de subir, repita as exclusões de contato pedidas depois da atualização ([Apagar um contato](#apagar-um-contato)). Suba e confira. Refaça também os bloqueios de contato criados ou desfeitos depois da atualização: essas mudanças não estão no backup.

A reversão volta uma versão só e vale uma vez por implantação. Na primeira implantação não há versão anterior: o caminho de volta é [restaurar um backup](#restaurar) ou voltar ao clone. Mais casos no [runbook de rollback](rollback.md).

Este caminho foi ensaiado em 29/12/2026 num `HOME` temporário, com dados sintéticos: de `ebcbdb0` (banco na migração 0014) para o código da `main` em `f290112` (0021) e de volta. A reversão restaurou o backup, e a versão antiga voltou a abrir os dados; sobre o banco já migrado, ela recusa subir. O ensaio completo, com as duas implantações, levou 137 s, e o `reverter.sh` levou 3 s. Com o mesmo código e um catálogo sintético, os passos do [catálogo de empresas](../../instalacao.md#catálogo-de-empresas) foram provados em Linux, nos modos A e B, em 180 s ([PR #515](https://github.com/RafaelMKn/Sift/pull/515)).

## Ligar e desligar a leitura de sites

A leitura vem **desligada**: a investigação confirma o limite e fica na fila, sem abrir conexão com o site. Isso vale só para a investigação: a **Consulta** e o envio na **Fila** leem o site na hora, com a leitura ligada ou não. Antes da primeira leitura de um site real, cumpra o [checklist](checklist-release-beta.md#primeira-leitura-real-de-um-site). O que a leitura faz está na [instalação](../../instalacao.md#ligar-a-leitura-de-sites).

**Ligar:** [pare](#parar), ponha a linha `SIFT_LER_SITES=1` no `.env` da raiz (`$SIFT_LOCAL_ROOT/.env`; no modo A, o `.env` do clone) e [suba](#subir). As investigações já confirmadas que estavam na fila começam a ser lidas, e a análise delas pode gastar tokens de IA.

**Desligar:** espere terminar a investigação que está lendo; se ela foi interrompida, suba com a leitura ligada e deixe terminar. Depois [pare](#parar), apague a linha do `.env`, rode `unset SIFT_LER_SITES` no terminal em que vai subir e [suba](#subir) sem `--ler-sites`. Só o valor `1` é aceito: `0` ou vazio fazem o servidor recusar a subida.

## O que sai sozinho e o que fica

**Sai sozinho:** o conteúdo das páginas de site, 90 dias depois da última coleta que o usou ([#353](https://github.com/RafaelMKn/Sift/issues/353)). É um prazo interno, sem medição. O servidor faz a limpeza ao subir e uma vez por dia, no Workspace `beta`. O trecho citado, a URL e a data continuam. Com a leitura de sites desligada, a investigação parada espera na fila, e as páginas que ela já guardou seguem esse mesmo prazo. Para conferir ou rodar à mão, ou para outro Workspace:

```bash
"$SIFT" retencao-paginas --saida "$SAIDA" --workspace beta --simular
"$SIFT" retencao-paginas --saida "$SAIDA" --workspace beta
```

Com `--simular`, o comando só conta. A limpeza não alcança a pasta `md/` do lote e da consulta avulsa nem as [cópias antigas](#descartar-cópias-antigas). Detalhes em [descarte de páginas de site](../persistencia-sqlite.md#descarte-de-páginas-de-site).

**Fica até o operador apagar:** os demais dados da empresa e os contatos. Para eles não há prazo automático. Para um pedido de exclusão de telefone ou e-mail, siga [Apagar um contato](#apagar-um-contato).

**Histórico de vendas:** o que o Sift guarda dele e as propostas da IA ficam até alguém trocar ou remover o histórico na tela **Estratégia**. Nada disso sai em exportação, e tudo continua nos backups feitos antes. As versões salvas do cliente ideal continuam ([o que fica guardado](../icp-historico.md#o-que-fica-guardado)).

## Apagar um contato

Para atender a um pedido de exclusão de telefone ou e-mail. O comando age por alvo (empresa ou unidade) e apaga todos os telefones e e-mails dele, inclusive os de canal de atendimento. Você não digita o contato, e ele não aparece na saída. O mesmo contato sai dos outros alvos do Workspace que o têm, e cada um deles fica excluído também. **O que é apagado não volta.**

Enquanto a exclusão vale, o alvo não é acionável, não entra em exportação e não aceita leitura nova nem contato do cadastro.

O Sift liga uma leitura a ele pelo cadastro do candidato (CNPJ, identidade e site) e pelo que a leitura encontra: o site dele, um redirecionamento para esse site ou o CNPJ dele numa página. A leitura ligada a ele também é recusada, e as páginas que aquela investigação guardou são descartadas, salvo as que já serviam a outro alvo sem exclusão. Se o descarte for interrompido por queda ou falha, o Sift o retoma na volta seguinte da fila ou ao subir. Com a leitura de sites desligada, uma queda logo no começo do descarte pode deixar a página guardada até a leitura ser ligada de novo. A leitura de outra empresa segue quando ela tem um CNPJ diferente do CNPJ do alvo ou foi liberada com `desfazer-exclusao`. Uma leitura que o Sift não liga ao alvo é, para ele, outra empresa: a proteção aí é o bloqueio.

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

**Não confunda com o descarte de uma leitura recusada**, que não pede o comando. Se ele ficar pela metade, o Sift o retoma sozinho quando a investigação volta ou, com a leitura de sites desligada, uma vez a cada subida do servidor, sem ler site.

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

Deu certo quando o comando mostra `Restaurado em:`. Isso basta: o Sift só mostra essa linha depois de conferir cada arquivo com a lista guardada no backup. Se ela não aparecer, não restaure os dados em uso.

Apague a pasta criada para o ensaio com `rm -r -- "${TESTE_RESTORE:?}"`. Depois pare a aplicação e restaure os dados em uso. O resultado esperado é o mesmo: `Restaurado em:`.

```bash
"$SIFT" restaurar "$BACKUP" "$SAIDA" --substituir
```

A pasta que estava em uso não é apagada: vira `saida.anterior-<UTC>-<id>`.

**Conferência opcional, só no Linux.** Ela vale para cópia sem página de site lida há mais de 90 dias. Antes de subir, rode `export BACKUP SAIDA` e o bloco de conferência do [runbook de restore](restore.md#restaurar-saida). Ele mostra `igual`.

Se a cópia tinha página vencida, o bloco acusa diferença: o Sift descartou essa página. Nesse caso, confira com o comando abaixo. Ele deve mostrar `elegiveis=0 removidos=0`.

```bash
"$SIFT" retencao-paginas --saida "$SAIDA" --workspace beta --simular
```

Use a mesma versão do Sift que fez o backup, ou uma mais nova. Antes de subir, repita as exclusões de contato pedidas depois do backup ([Apagar um contato](#apagar-um-contato)). Depois de subir, refaça os bloqueios de contato criados ou desfeitos depois do backup.

## Descartar cópias antigas

Cada `saida.anterior-<UTC>-<id>`, cada arquivo de `$SIFT_LOCAL_ROOT/backups` e cada arquivo de `~/backups-sift` é uma cópia dos dados, sem criptografia, e nenhuma é apagada sozinha. Depois de conferir a versão e os dados, apague à mão as que não vai usar. A [reversão](#voltar-de-versão) depende do backup da última implantação: sem ele, o script recusa.

Cópia com páginas lidas de sites tem prazo: descarte em até sete dias (168 horas) da criação, inclusive o backup da implantação. Antes disso, gere e valide uma cópia mais nova, como manda [Cópias com páginas de site](restore.md#cópias-com-páginas-de-site).

## Erros comuns

| Mensagem ou sintoma | Causa | O que fazer |
| --- | --- | --- |
| `.venv não existe. Rode sem --rapido na primeira vez.` | O ambiente da pasta não foi instalado | No clone, rode `./subir.sh`. No modo B, implante a tag de novo |
| `Node.js 26.x (npm) não encontrado.` | npm fora do `PATH` | Instale o Node da `.nvmrc` ou rode `nvm use` |
| `address already in use` | A porta está ocupada, talvez por outra janela do Sift | [Pare](#parar) a outra ou suba com outra `PORTA` |
| O log do servidor traz `descarte_por_exclusao_pendente` | O descarte de páginas de uma leitura recusada falhou; a linha diz o tipo do erro em `tipo_erro` | Ele não segura a fila e é tentado de novo na volta seguinte (com a leitura de sites desligada, na próxima subida). Se a linha continuar saindo, abra uma issue com ela |
| A investigação confirmada continua na fila | A leitura de sites está desligada | É o esperado; para ligar, veja [a leitura de sites](#ligar-e-desligar-a-leitura-de-sites) |
| `SIFT_LER_SITES aceita só o valor 1.` | A variável tem outro valor, inclusive vazio | Para ligar, use `1`; para desligar, veja [a leitura de sites](#ligar-e-desligar-a-leitura-de-sites) |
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
| Tempo da prévia da estratégia e da exportação na máquina de uso | Medidos [antes do piloto](checklist-release-beta.md#antes-do-piloto) |
| Carga real do catálogo do RJ | [#116](https://github.com/RafaelMKn/Sift/issues/116), com decisão do mantenedor |
