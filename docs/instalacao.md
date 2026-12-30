# Instalar o Sift do zero

Para quem vai instalar o Beta numa máquina local. Depois de instalado, use o [runbook de operação](engenharia/runbooks/operacao-beta.md) para subir, parar, atualizar, fazer backup e resolver erros.

**Não abra o Sift à rede no Beta.** Ele é para uso na própria máquina, no endereço padrão `127.0.0.1`, e não tem login (fica para a Fase 2, conforme o [registro de decisões](decisoes.md)). Quem alcançar a porta usa a aplicação e vê os dados.

## Escolher o modo

| Modo | Para quê | Onde ficam os dados | Atualizar e voltar de versão |
| --- | --- | --- | --- |
| **A. Clone** | conhecer o Sift e desenvolver | `saida/`, dentro do clone | à mão, com `git` e com o seu backup |
| **B. Implantação por tag** | operar o Beta | `~/.local/share/sift-local/saida`, fora das versões | por script, com backup automático e reversão |

O modo B precisa de uma tag de release. Em 23/12/2026 o repositório ainda não tem nenhuma; até a primeira, use o modo A. A passagem de um para o outro está em [Levar os dados do clone](#levar-os-dados-do-clone).

## Requisitos

- Git, Bash e `curl`.
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/) e Python 3.12.
- Node.js na versão da [`.nvmrc`](../.nvmrc), com npm. Os exemplos usam o [nvm](https://github.com/nvm-sh/nvm#installing-and-updating); outro gerenciador serve, desde que `node --version` mostre a mesma versão.
- Rede para baixar o código e as dependências.
- Só no modo B: Linux com GNU coreutils e util-linux, porque `scripts/implantar.sh` e `scripts/reverter.sh` usam `mv -T` e `flock`. O modo B também baixa o Chromium do Playwright para o teste de fumaça da implantação. A coleta não usa navegador.

No Windows, o modo A usa `.\subir.ps1` no lugar de `./subir.sh` ([README](../README.md#executar-localmente)). Este guia foi ensaiado em Linux; no Mac (chip Apple) e no Windows Server, o ensaio cobriu só o modo A, em máquinas de teste.

## Baixar o código

Vale para os dois modos:

```bash
git clone https://github.com/RafaelMKn/Sift.git
cd Sift
nvm install && nvm use
```

## Modo A: subir pelo clone

A pasta do clone vai guardar a chave de IA e os dados. Feche-a para os outros usuários da máquina e suba:

```bash
chmod 700 .
./subir.sh
```

Na primeira vez o script instala as dependências pelos lockfiles, cria o `.env` a partir do [`.env.example`](../.env.example), compila o front e sobe a aplicação. Ela fica no terminal até `Ctrl+C`. Sem chave de IA, aparece o aviso `provedor de IA ativo não confirmado`: é esperado, a coleta funciona e a verificação fica pendente.

Siga para [Conferir a instalação](#conferir-a-instalação).

## Modo B: implantar uma tag

Rode na pasta do clone. Antes da primeira implantação, crie a raiz e a pasta de dados fechadas para os outros usuários da máquina, porque dados e log podem ficar legíveis para eles, e o arquivo de configuração, que todas as versões leem:

```bash
install -d -m 700 ~/.local/share/sift-local ~/.local/share/sift-local/saida &&
  { [ -e ~/.local/share/sift-local/.env ] || install -m 600 .env.example ~/.local/share/sift-local/.env; }
```

Se o preparo falhar, pare e corrija o erro antes de continuar. Implante, trocando `v1.2.3` pela tag do [release](https://github.com/RafaelMKn/Sift/releases) escolhido:

```bash
git fetch --tags origin
scripts/implantar.sh v1.2.3
```

O script instala a versão em `~/.local/share/sift-local/v1.2.3`, faz backup dos dados, roda o teste de fumaça e só então aponta `atual` para ela. A última linha começa com `Implantada v1.2.3 (anterior: nenhuma)`. O passo a passo e as variáveis estão no [runbook de release](engenharia/runbooks/release.md#implantar-numa-máquina-local). Se o teste de fumaça falhar por biblioteca de sistema ausente no Chromium, veja [como rodar o E2E](engenharia/e2e.md#como-rodar).

Suba:

```bash
SAIDA=~/.local/share/sift-local/saida PORTA=8000 ~/.local/share/sift-local/atual/subir.sh --rapido
```

No modo B, use sempre `--rapido` e sempre `SAIDA`:

- sem `--rapido`, o `subir.sh` instala as dependências e compila o front de novo dentro da pasta da versão. Ele não cria `.env` ali: vale o da raiz;
- sem `SAIDA`, os dados iriam para dentro da pasta da versão, fora do backup automático.

## Configurar a IA

Preencha no `.env` a chave de um provedor (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY` ou `OPENROUTER_API_KEY`) e reinicie a aplicação. No modo A, o arquivo é `Sift/.env`; no modo B, `~/.local/share/sift-local/.env`. No modo A, rode `chmod 600 .env` antes de pôr a chave; no modo B, o arquivo já nasce com essa permissão. A escolha do provedor e do modelo está no [README](../README.md#configurar-o-provedor-de-ia). Não ponha chave em linha de comando, issue ou chat.

**Hipótese de oportunidade: só com a Anthropic.** Ela exige limite de tokens de saída, e só a chamada à Anthropic, que é o provedor padrão, leva esse limite. Pela [decisão da #314](https://github.com/RafaelMKn/Sift/issues/314#issuecomment-7995872032), o Beta não chama outro provedor para isso: com OpenAI, OpenRouter ou o `claude` CLI, a oportunidade fica `pendente`. OpenAI e OpenRouter ficam para depois do Beta ([#349](https://github.com/RafaelMKn/Sift/issues/349)). A verificação e a análise não têm essa restrição.

A hipótese é escrita pela [análise](engenharia/analise.md) que roda depois de uma investigação. A investigação só anda com a [leitura de sites](#ligar-a-leitura-de-sites) ligada: sem ela, as investigações ficam na fila, a análise não começa e nenhuma hipótese é gerada. Quando a análise roda, um provedor sem limite de tokens de saída não é consultado.

**Proposta de cliente ideal pelo histórico: também só com a Anthropic.** Na tela **Estratégia**, o Sift conta os padrões do seu histórico de vendas sem IA. A proposta por IA só é pedida depois da sua confirmação na tela, com até 75.000 tokens por pedido, somadas as tentativas (o valor é uma [hipótese sem medição](engenharia/icp-historico.md#parâmetros)). Com outro provedor ou sem chave, o app não pede a proposta; as contagens continuam ([detalhes](engenharia/icp-historico.md#proposta-pela-web-544)).

## Ligar a leitura de sites

A leitura dos sites na investigação vem **desligada**. Sem ela, a aplicação deixa confirmar o limite e os sites, mas não abre conexão com nenhum deles. Isso vale só para a investigação: a **Consulta** e o envio na **Fila** leem o site na hora, com a leitura ligada ou não.

**Para ligar**, escolha um dos dois e reinicie a aplicação:

- ponha `SIFT_LER_SITES=1` no `.env` (o mesmo arquivo da chave de IA) ou no ambiente. É o caminho para quem sobe pelo `subir.sh`;
- ou rode `raio-x web --ler-sites`.

A variável aceita só o valor `1`. Qualquer outro, inclusive vazio, faz o servidor recusar a subida com uma mensagem. **Para desligar**, espere terminar a investigação que está lendo (se ela foi interrompida, suba com a leitura ligada e deixe terminar); depois apague a variável, não use a opção e reinicie.

Ao subir com a leitura ligada, o servidor diz quantas investigações já confirmadas estão na fila, e elas começam a ser lidas. A análise de cada uma roda em seguida e pode gastar tokens de IA, dentro do limite confirmado.

A leitura usa o transporte protegido do [conector de site](engenharia/site.md): política de fontes, recusa de endereços internos, robots.txt, ritmo por domínio e limites por site. O conteúdo das páginas é guardado por 90 dias; se essa limpeza falhar, o servidor não sobe.

**A responsabilidade de respeitar os termos de cada site é de quem opera a instalação** ([#189](https://github.com/RafaelMKn/Sift/issues/189)). Informe só sites que você pode ler.

## Conferir a instalação

Com a aplicação no ar, em outro terminal:

```bash
curl -fsS http://127.0.0.1:8000/api/status; echo
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/
```

| Sinal | O que significa |
| --- | --- |
| O primeiro comando devolve um JSON com `saida` | A API está no ar. Confira se `saida` é a pasta que você quer usar. |
| O segundo devolve `200` | O front foi compilado e está sendo servido. |
| `ia.configurado` é `true` | Há chave para o provedor ativo. Isso não prova que a chave é válida. |
| `ia.configurado` é `false` | Falta a chave; `motivo_indisponivel` diz qual. |

Abra `http://127.0.0.1:8000` no navegador. A página pede a fonte Outfit ao Google Fonts; sem rede, usa a fonte do sistema.

## Catálogo de empresas

A busca de empresas lê um **catálogo publicado**: uma pasta com os dados abertos já preparados pelo [importador](engenharia/catalogo.md#cli-do-catálogo-parte-4). Ele não vem com o Sift: é publicado numa máquina e copiado para a de uso. Sem ele a aplicação sobe, mas a busca responde 503.

Os comandos abaixo são para Linux, nos modos A e B. Publicar, reverter ou podar uma versão do catálogo exige Linux ou macOS; no Windows só a leitura funciona ([limites conhecidos](engenharia/catalogo.md#limites-conhecidos)). O modo B só roda em Linux.

**O catálogo traz nome de pessoa física** (empresário individual, como o MEI). Guarde-o numa pasta fechada para os outros usuários da máquina, fora do clone e de `saida/`. Este guia usa `~/.local/share/sift-local/catalogo`.

### Levar o catálogo

Na máquina que publicou, empacote a pasta do catálogo, que é a que tem o arquivo `ATUAL`, e grave o SHA-256 ao lado:

```bash
(umask 077 && tar -C /caminho/do/catalogo --exclude=./staging --exclude=./uso -czf catalogo-rj-1.tar.gz . &&
  sha256sum catalogo-rj-1.tar.gz > catalogo-rj-1.tar.gz.sha256)
```

Na máquina de uso, crie a pasta `~/backups-sift` com `install -d -m 700 ~/backups-sift` e leve os dois arquivos para ela. Depois confira o pacote e extraia numa pasta **nova**:

```bash
(cd ~/backups-sift && sha256sum -c catalogo-rj-1.tar.gz.sha256) &&
  install -d -m 700 ~/.local/share/sift-local ~/.local/share/sift-local/catalogo &&
  mkdir -m 700 ~/.local/share/sift-local/catalogo/rj-1 &&
  tar -xzf ~/backups-sift/catalogo-rj-1.tar.gz --no-overwrite-dir -C ~/.local/share/sift-local/catalogo/rj-1
```

Se o SHA-256 não bater ou a pasta já existir, o comando para ali. A opção `--no-overwrite-dir` mantém a pasta fechada: sem ela, o `tar` copia as permissões da pasta de origem. Guarde o pacote e o `.sha256`, com uma cópia em outro disco: o backup do Sift não cobre o catálogo.

### Conferir a cópia

Use o `sift` do seu modo. Ele confere cada arquivo da versão vigente contra o manifesto e mostra a versão e a fonte de cada tabela:

```bash
# modo A, na pasta do clone
.venv/bin/sift catalogo situacao --raiz ~/.local/share/sift-local/catalogo/rj-1
# modo B
~/.local/share/sift-local/atual/.venv/bin/sift catalogo situacao --raiz ~/.local/share/sift-local/catalogo/rj-1
```

Se aparecer `Execução recusada:`, não use a cópia: extraia o pacote em outra pasta nova. Se repetir, gere o pacote de novo na origem.

### Ligar ao app

Grave o caminho no `.env` do seu modo e reinicie a aplicação:

```bash
# modo A, na pasta do clone
echo "SIFT_CATALOGO_RAIZ=$HOME/.local/share/sift-local/catalogo/rj-1" >> .env
# modo B
echo "SIFT_CATALOGO_RAIZ=$HOME/.local/share/sift-local/catalogo/rj-1" >> ~/.local/share/sift-local/.env
```

Depois, abra o `.env` e confira que há uma só linha `SIFT_CATALOGO_RAIZ=`, sozinha: o `>>` acrescenta ao fim do arquivo, então repetir o comando repete a linha, e um arquivo sem quebra de linha no fim a cola na anterior.

O caminho tem de ser absoluto, sem `~`: o Sift não o expande. No comando acima, o terminal já grava o caminho completo no lugar de `$HOME`. O `subir.sh` não tem opção para o catálogo. Quem sobe direto pelo comando pode usar `raio-x web --catalogo RAIZ`, que vence a variável.

### Confirmar que a busca responde

Com a aplicação no ar:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/prospeccoes -H 'Content-Type: application/json' \
  -d '{"plano":{"ufs":["RJ"],"meta":5,"orcamento":50},"confirmacao_orcamento":{"meta":5,"orcamento":50}}'; echo
```

O pedido cria uma prospecção de teste, que fica gravada. Nenhum site é lido.

| Resposta | O que significa | O que fazer |
| --- | --- | --- |
| Um JSON com `total` maior que zero | A busca está lendo o catálogo | Nada |
| 503 `prospeccao_indisponivel` | A aplicação não recebeu o caminho do catálogo | Confira a linha no `.env` do seu modo e reinicie |
| 503 `fonte_indisponivel` | O caminho não tem uma versão publicada que passe na conferência | Confira o caminho, que tem de ser absoluto, e rode `catalogo situacao` nele |

Na tela de prospecção, o primeiro erro aparece como "A prospecção não está ligada nesta instância do app" e o segundo como "A fonte de candidatos não abriu".

### Atualizar o catálogo e voltar

Leve a versão nova pelos mesmos passos, com outro número (`catalogo-rj-2.tar.gz`, pasta `rj-2`), troque o caminho **na linha que já existe** no `.env` e reinicie. Para voltar, aponte de novo para a pasta anterior. Apague a pasta antiga só quando não precisar mais dela.

## Levar os dados do clone

Para passar do modo A para o B sem perder dados, feche a aplicação e rode, na pasta do clone, **antes** da primeira implantação. As duas primeiras linhas fecham a raiz e a pasta de dados para os outros usuários da máquina; a restauração repete no destino a permissão que a pasta tinha no backup:

```bash
install -d -m 700 ~/.local/share/sift-local &&
chmod 700 saida &&
.venv/bin/sift backup saida/ ~/backups-sift/do-clone.tar.gz &&
.venv/bin/sift restaurar ~/backups-sift/do-clone.tar.gz ~/.local/share/sift-local/saida
```

A `saida/` do clone continua onde estava. Se o destino já tiver dados, a restauração recusa e preserva os arquivos de destino.

## Desinstalar

Pare a aplicação e faça um [backup](engenharia/runbooks/operacao-beta.md#fazer-backup) se quiser guardar os dados. Depois apague à mão a pasta do clone e `~/.local/share/sift-local`, que tem o catálogo e, no modo B, também os dados, o `.env` e os backups automáticos. Os backups que você fez à mão e o pacote do catálogo ficam em `~/backups-sift`; apague-os também, se não for guardá-los.
