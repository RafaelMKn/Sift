# Menor privilégio na infraestrutura local e no CI (EF.09)

Cada regra abaixo tem um check que a aplica em `tests/engenharia/test_ef_09_menor_privilegio.py`. O teste roda o check contra o arquivo real do repositório e contra um canário em `tests/engenharia/fixtures/ef_09/` que precisa falhar. `./verificar.sh py` e o CI o executam junto com o resto do pytest.

## Postgres local (`db/docker-compose.yml`)

- **Só loopback.** Toda porta publicada usa `127.0.0.1:` (ou `::1`). `5432:5432`, `0.0.0.0:...` e porta só do contêiner falham, porque o compose publicaria o banco na rede local.
- **Sem segredo literal.** `POSTGRES_USER`, `POSTGRES_PASSWORD` e `POSTGRES_DB` vêm do `.env` com `${VAR:?mensagem}`: sem a variável, o compose se recusa a subir. `${VAR:-padrao}` também falha, porque devolve o padrão em silêncio. O healthcheck lê as variáveis do próprio contêiner (`$$POSTGRES_USER`).
- **Imagem por digest.** `postgres:16@sha256:<64 hex>`. O digest atual é o do índice multi-arquitetura de `postgres:16`, lido em 09/12/2026 com `skopeo inspect --raw docker://docker.io/library/postgres:16 | sha256sum` e conferido contra o cabeçalho `docker-content-digest` do registry. Para atualizar, repita a consulta e troque o valor; o digest fixa o conteúdo, então a atualização passa por revisão.

Subir o banco (o compose procura o `.env` na pasta do arquivo, `db/`; por isso o `--env-file`):

```
cp .env.example .env        # preencha POSTGRES_PASSWORD e monte DATABASE_URL
docker compose --env-file .env -f db/docker-compose.yml up -d
ss -ltn | grep 5432         # esperado: 127.0.0.1:5432, nunca 0.0.0.0 nem [::]
```

Na máquina onde a regra foi escrita não havia `docker compose` nem `podman-compose`, então o `ss -ltn` com o compose de pé ainda é verificação manual (comando acima). Como evidência parcial, um `podman run` com a mesma imagem por digest e a porta lida do compose mostrou `127.0.0.1:5432` no `ss -ltn`.

## Permissões dos workflows

Em `.github/workflows/*.yml`, o teste exige:

- `permissions` no topo de todo workflow, com `contents: read` como base (`permissions: {}` também vale).
- `write-all` e qualquer `write` no topo falham: conceda `write` só no job que precisa.
- Todo `<escopo>: write` tem um comentário `#` na mesma linha ou na linha imediatamente anterior, dizendo o que o job escreve e por quê. Comentário separado por outra linha não vale. A varredura reconhece também o mapa em uma linha (`permissions: { issues: write }`).

Hoje o único `write` é `issues: write` em `auditoria-main.yml`, justificado. A varredura cobre os workflows que existem no merge do PR; workflow novo passa pela mesma regra.

## Chromium do Crawl4AI (`src/raio_x/coleta.py`)

O Crawl4AI abre um Chromium que renderiza páginas de terceiros. A política:

| Regra | Como é aplicada |
| --- | --- |
| Sem `--no-sandbox` fora do CI | O Crawl4AI mantém `--no-sandbox` por padrão e só o remove com `CRAWL4AI_CHROMIUM_SANDBOX=true`. `navegador_isolado()` define a variável quando `CI` e `GITHUB_ACTIONS` não são `true`, mesmo que o ambiente a tenha desligado. No CI, runners efêmeros podem não ter user namespaces, então o padrão do Crawl4AI vale. Não há opção local para desligar o sandbox: se o Chromium não subir, corrija o host. |
| Perfil efêmero | `config_do_navegador()` não define `user_data_dir`, não usa contexto persistente, `storage_state` nem cookies. O Playwright cria um perfil temporário e o apaga ao fechar. |
| Sem credenciais no ambiente do navegador | O Chromium herda o ambiente do driver do Playwright. `navegador_isolado()` troca `get_driver_env` de `playwright._impl.transport` durante o `start()` e devolve o ambiente sem variáveis como `*_API_KEY`, `*_TOKEN`, `*_SECRET`, `*PASSWORD*`, `DATABASE_URL`, `SAFE_BROWSING_KEY`, `SSH_AUTH_SOCK` e `AWS_*`. |

O Crawl4AI não expõe `env` no `BrowserConfig`. A alternativa de limpar `os.environ` durante o `start()` foi descartada: o servidor web analisa leads em threads que leem `os.environ` e uma chave ausente nessa janela faria a análise falhar. O gancho do Playwright é API privada, então `navegador_isolado()` falha com `RuntimeError` se `get_driver_env` deixar de existir, em vez de abrir o navegador sem isolamento.

**Prova com navegador real** (Crawl4AI 0.9.6, Playwright 1.65.3, Linux, `/proc/<pid>`): fora do CI, o processo `node` e todos os processos `chrome` ficaram sem as variáveis sintéticas `ANTHROPIC_API_KEY`, `DATABASE_URL` e `POSTGRES_PASSWORD`, que estavam definidas no processo pai; os processos de renderização rodaram em user e pid namespaces próprios (sandbox ativo); o perfil `playwright_chromiumdev_profile-*` foi removido ao fechar. Com `CI=true` (controle), o `cmdline` passou a conter `--no-sandbox` e os namespaces do sandbox sumiram. O teste do repositório cobre a política com o Playwright substituído por um falso, sem abrir navegador.

O que a política não cobre: ela não impede a página de usar a rede do host (as URLs passam pelos guardrails G1–G6 antes da coleta) nem protege um host sem user namespaces.

## Regra para um Dockerfile futuro

Não existe Dockerfile no repositório e este marco não cria um. Quando existir:

- imagem base por digest, como no compose;
- usuário não root (`USER` numérico) e sistema de arquivos sem segredos copiados para a imagem (`.dockerignore` com `.env`);
- Trivy no CI sobre a imagem construída, falhando em vulnerabilidade `HIGH`/`CRITICAL` com correção disponível, com a ação fixada por SHA como as demais.

Quem criar o Dockerfile também cria o check no mesmo PR, como as regras acima.
