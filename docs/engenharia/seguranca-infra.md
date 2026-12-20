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

## Navegador da coleta (retirado)

A coleta não abre navegador: o conector de site (`raio_x.site.conector`) lê as páginas por HTTP e não renderiza JavaScript. O Crawl4AI e o Chromium dele saíram do código e das dependências na parte 5 da #38, junto com a política de isolamento que existia em `coleta.py` (`navegador_isolado()`, `config_do_navegador()` e `ambiente_sem_credenciais()`) e com os testes dela.

Histórico da política retirada, para quem encontrar a menção em ADR ou roadmap: o Chromium rodava com sandbox fora do CI (`CRAWL4AI_CHROMIUM_SANDBOX=true`), perfil efêmero e sem as credenciais do Sift no ambiente do driver do Playwright. A prova com navegador real foi feita com o Crawl4AI 0.9.6 e o Playwright 1.65.3.

Quem voltar a renderizar páginas (decisão da [#172](https://github.com/RafaelMKn/Sift/issues/172)) precisa reabrir esta política: sandbox do navegador, perfil efêmero e ambiente sem credenciais. O Chromium que ainda existe no repositório é o do E2E ([`e2e.md`](e2e.md)), que só abre páginas locais e sintéticas e não faz parte do produto.

## Regra para um Dockerfile futuro

Não existe Dockerfile no repositório e este marco não cria um. Quando existir:

- imagem base por digest, como no compose;
- usuário não root (`USER` numérico) e sistema de arquivos sem segredos copiados para a imagem (`.dockerignore` com `.env`);
- Trivy no CI sobre a imagem construída, falhando em vulnerabilidade `HIGH`/`CRITICAL` com correção disponível, com a ação fixada por SHA como as demais.

Quem criar o Dockerfile também cria o check no mesmo PR, como as regras acima.
