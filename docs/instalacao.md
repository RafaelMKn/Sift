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

No Windows, o modo A usa `.\subir.ps1` no lugar de `./subir.sh` ([README](../README.md#executar-localmente)). Este guia foi ensaiado só em Linux.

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

## Ligar a leitura de sites

A leitura dos sites na investigação vem **desligada**. Sem ela, a aplicação deixa confirmar o limite e os sites, mas não abre conexão com nenhum deles.

**Para ligar**, escolha um dos dois e reinicie a aplicação:

- ponha `SIFT_LER_SITES=1` no `.env` (o mesmo arquivo da chave de IA) ou no ambiente. É o caminho para quem sobe pelo `subir.sh`;
- ou rode `raio-x web --ler-sites`.

A variável aceita só o valor `1`. Qualquer outro, inclusive vazio, faz o servidor recusar a subida com uma mensagem. **Para desligar**, apague a variável, não use a opção e reinicie.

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

Pare a aplicação e faça um [backup](engenharia/runbooks/operacao-beta.md#fazer-backup) se quiser guardar os dados. Depois apague à mão a pasta do clone e, no modo B, `~/.local/share/sift-local`, que contém também os dados, o `.env` e os backups automáticos. Os backups que você fez à mão ficam em `~/backups-sift`; apague-os também, se não for guardá-los.
