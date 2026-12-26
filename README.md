# Sift

Plataforma de inteligência comercial e qualificação de leads a partir de URLs. O Sift combina coleta controlada, guardrails, verificação de evidências literais e cálculo de aderência ao portfólio do workspace.

## Preparar o ambiente

Este é o mesmo fluxo para pessoas e agentes. Use Bash (no Windows, Git Bash), `uv`, Python 3.12 e Node.js com npm. A `.nvmrc` fixa a versão de referência em **26.8.2**, a mesma validada no projeto; `web/package.json` aceita a série 26.x para permitir atualizações dentro desse major.

Na raiz do repositório, após instalar o `uv`:

```bash
nvm install && nvm use      # lê .nvmrc; se já usa outro gerenciador, selecione 26.8.2 nele
uv sync --frozen --python 3.12 --extra web --extra db --extra dev
(cd web && npm ci --engine-strict --no-audit --no-fund)
./verificar.sh tudo
```

O `uv` instala as dependências travadas em `uv.lock` na `.venv` do checkout; não é preciso ativá-la. `npm ci` usa o lockfile do front e `--engine-strict` rejeita uma versão do Node fora da faixa declarada.

## Executar localmente

A coleta lê os sites por HTTP, sem navegador: o conector de site (`raio_x.site.conector`) respeita o `robots.txt` e marca a página que depende de JavaScript como `renderizacao_necessaria`, sem renderizá-la. Sem um provedor de IA disponível, a aplicação web ainda coleta e mantém a verificação pendente, com o motivo explícito. Não há aprovação por padrão.

No Linux/macOS ou em um terminal Bash:

```bash
./subir.sh                  # instala dependências, compila o front e inicia a API
./subir.sh --dev            # API e Vite com recarga automática
./subir.sh --rapido         # reutiliza instalação e build existentes
PORTA=8080 SAIDA=saida ./subir.sh
```

No Windows, use PowerShell:

```powershell
.\subir.ps1
.\subir.ps1 -Dev
.\subir.ps1 -Rapido
```

A aplicação completa abre em `http://127.0.0.1:8000`; em desenvolvimento, o front usa `http://localhost:5173`. A documentação da API está em `/api/docs`. Por padrão, os scripts sincronizam `.venv` com os extras `web`, `db` e `dev` e, se necessário, copiam `.env.example` para `.env`. O bootstrap antigo via `pip` continua como fallback quando `uv` não está instalado; ele não usa o lockfile Python.

## Configurar o provedor de IA

Defina no ambiente ou em `.env` a chave do provedor escolhido: `ANTHROPIC_API_KEY` para `anthropic` (padrão), `OPENAI_API_KEY` para `openai` ou `OPENROUTER_API_KEY` para `openrouter`. Não envie credenciais pela API nem as versione.

`GET /api/config/ia` mostra a disponibilidade de cada provedor sem expor credenciais. `PUT /api/config/ia` seleciona o provedor e seus modelos de verificação e análise. Por exemplo, depois de definir `OPENAI_API_KEY`:

```bash
curl -X PUT http://127.0.0.1:8000/api/config/ia \
  -H 'Content-Type: application/json' \
  -d '{"provedor_ativo":"openai","modelo_verificacao":"gpt-4.1-mini","modelo_analise":"gpt-4.1-mini"}'
```

A seleção fica em `<saida>/workspace/config_ia.json`, sem segredos, e é compartilhada com os comandos `sift verificar`, `sift analisar` e `sift rodar` para a mesma saída. `GET /api/status` informa a disponibilidade do provedor ativo no objeto `ia`.

`claude_cli` é opcional e exclusivo para uso pessoal local na própria máquina: requer `SIFT_ALLOW_LOCAL_CLI=1`, o binário oficial `claude` autenticado no `PATH` e, no modo web, bind em loopback (`127.0.0.1`, `localhost` ou `::1`). Nunca habilite esse modo em servidor compartilhado ou SaaS. O Sift não recebe nem armazena tokens OAuth. Veja o [ADR 0004](docs/adr/0004-provedor-ia-hibrido-e-compliance-claude.md).

## Linha de comando

O pacote instalado se chama `sift`. Os comandos **`sift` e `raio-x` são equivalentes**, e o módulo Python continua sendo `raio_x`, inclusive para `python -m raio_x` e imports existentes.

Para usar a coleta pela CLI sem passar pelo script de inicialização, basta sincronizar o ambiente; a coleta não instala navegador:

```bash
uv sync --frozen --python 3.12 --extra web --extra db --extra dev
```

O extra `e2e` (Playwright, só para as jornadas de ponta a ponta) é opcional e está descrito em [`docs/engenharia/e2e.md`](docs/engenharia/e2e.md).

Com o ambiente ativo (`source .venv/bin/activate` em Bash no Linux/macOS), exemplos do fluxo atual:

```bash
sift --help
sift coletar data/urls_exemplo.csv saida/
sift verificar saida/       # verifica evidências e analisa as dimensões liberadas
sift analisar saida/        # repete só a análise sobre dados já verificados
sift rodar data/urls_exemplo.csv saida/  # coleta + verificação + análise
sift web --saida saida/ --porta 8000
raio-x web --saida saida/ --porta 8000           # alias compatível
python -m raio_x --help
```

`data/urls_exemplo.csv` é uma lista curta de páginas iniciais de sites públicos, sem dados de contato, usada como exemplo e nos testes; não é uma lista de leads aprovados. Consultas ao vivo dependem de rede e da disponibilidade dos sites.

O arquivo `data/portfolio_padrao.csv` serve de seed com quatro ofertas iniciais da FluxMind. O portfólio ativo fica em `<saida>/workspace/portfolio.json`, pode ser editado na aba Portfólio de “Fit com portfólio” (`/fit?visao=portfolio`) ou pela API `/api/portfolio` e é lido uma vez por execução de análise.

## Fluxo e limites atuais

1. Guardrails de entrada validam a URL e o domínio antes da coleta.
2. A coleta produz conteúdo e sinais; guardrails de conteúdo detectam erros, identidade inconsistente e instruções hostis.
3. A verificação decide se há evidências suficientes em cada dimensão: Comercial, CS, Suporte e Risco.
4. A análise calcula potencial comercial e fit por oferta, com evidências literais conferidas pela automação.
5. Falhas, conteúdo hostil e divergências seguem para revisão humana (HIL), sem liberação automática.

O contrato de saída classifica múltiplos nichos (`tipo_negocio`: `ecommerce`, `b2b_servicos`, `clinica`, `saas` ou `outro`) e entrega `segmento` e `porte` ancorados em evidência literal na página. O fluxo local usa arquivos de saída; a infraestrutura Postgres existente é opcional e não é pré-requisito para iniciar a interface.

## Verificar alterações

Depois do setup, use o comando único de verificação:

```bash
./verificar.sh py           # pytest com o Python da .venv local
./verificar.sh web          # build e testes do front
./verificar.sh tudo         # padrão sem argumentos: py, depois web
```

Cada passo mostra uma linha `OK` ou `FALHA` com a duração. Na primeira falha, o script exibe o diagnóstico do passo e termina com o código de saída original. Para acrescentar um check, adicione um script Bash em `verificar.d/<grupo>-<nome>.sh` (`py` ou `web`); cada grupo roda em ordem alfabética, a partir da raiz do repositório. Um grupo sem plugins falha. Testes do verificador podem apontar `VERIFICAR_D` para um diretório de fixtures.

Por padrão, os testes marcados `llm` não são executados. Testes de banco usam Postgres local via `pgserver`; testes HTTP da identidade usam mocks e não consultam serviços externos.

## Documentação

- [`docs/instalacao.md`](docs/instalacao.md): instalação do zero; a operação do Beta está nos [runbooks](docs/engenharia/runbooks/README.md).
- [`CONTEXT.md`](CONTEXT.md): glossário canônico do domínio.
- [`docs/decisoes.md`](docs/decisoes.md): decisões vigentes, escopo e vínculo com as issues.
- [`docs/adr/`](docs/adr/): decisões de arquitetura, incluindo portfólio configurável e persistência local no Beta.

## Como contribuir

Contribuições são bem-vindas, por **issue**: use os formulários de [bug](https://github.com/RafaelMKn/Sift/issues/new?template=bug.yml) ou de [proposta de funcionalidade](https://github.com/RafaelMKn/Sift/issues/new?template=feature.yml). O repositório só aceita pull requests de colaboradores; quem não é colaborador não abre fork nem PR. O [`CONTRIBUTING.md`](CONTRIBUTING.md) explica como abrir uma issue e, para colaboradores, o fluxo de branch, PR, os comandos de verificação (`./verificar.sh`), o título do PR, o `Closes #N` e o DCO (`Signed-off-by`). Todas as pessoas participantes seguem o [Código de Conduta](CODE_OF_CONDUCT.md). Para relatar uma vulnerabilidade, não abra issue: siga o [`SECURITY.md`](SECURITY.md).

## Licença

O Sift é software livre, distribuído sob a [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0). O texto integral está no arquivo [`LICENSE`](LICENSE).
