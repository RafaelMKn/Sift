# Contratos de API e schemas (EF.13)

## Snapshot OpenAPI

O [snapshot versionado](../api/openapi.json) é gerado por `criar_app().openapi()` com diretórios temporários, sem iniciar o servidor, usar dados do workspace nem depender do build do front. Atualize-o no mesmo commit que altera o contrato; não edite o JSON à mão.

Na raiz do worktree:

```bash
uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra crawl
.venv/bin/python scripts/gerar-openapi.py         # atualiza docs/api/openapi.json
.venv/bin/python scripts/gerar-openapi.py --check # detecta snapshot faltante ou desatualizado
bash verificar.d/py-contratos.sh                  # verifica o snapshot e os JSON Schemas
```

## Compatibilidade com a main

O [workflow Contrato de API](../../.github/workflows/contrato-api.yml) usa `git show origin/main:docs/api/openapi.json` como base, inclusive em PR empilhado. `oasdiff breaking --fail-on WARN` bloqueia quebras e avisos de incompatibilidade. O workflow lê a label `breaking-aprovado` do PR e reexecuta quando ela é adicionada ou removida. Com a label, o diff continua no log, mas suas quebras não bloqueiam; erros de execução, snapshot desatualizado e fixtures inválidas ainda falham. O uso da label exige registrar no PR o impacto para clientes e como migrá-los.

Para reproduzir localmente com a referência `origin/main` já atualizada:

```bash
bash verificar.d/py-contratos.sh comparar-main
```

Se a referência não existir, o check falha. Se a referência existir mas ainda não contiver o snapshot, o check registra o bootstrap e não compara. A proteção contra mudanças na API publicada só começa quando o primeiro snapshot chega à `main`.

Instale [oasdiff 1.41.0](https://github.com/oasdiff/oasdiff/releases/tag/v1.41.0) em `~/.local/bin`, no `PATH`. Para o arquivo `oasdiff_1.41.0_linux_amd64.tar.gz`, confira o SHA256 `96365453163118e6503eb71742643d9ee67f91aedbaadd1a1ce9c6213e3b71c7` antes de extrair. No GitHub Actions, o workflow `contrato-api.yml` roda `uv sync --frozen --python 3.12 --extra web --extra db --extra dev` antes de executar `verificar.d/py-contratos.sh` (o `jsonschema` vem do extra `dev`); no provisionamento, o plugin só baixa o oasdiff, confere o checksum e coloca o binário na `.venv/` se ele ainda não estiver lá.

**Pendências remotas:** criar a label `breaking-aprovado`, registrar `Compatibilidade OpenAPI` como check obrigatório conforme a governança do repositório e, após o bootstrap na `main`, comprovar em PR canário a rejeição sem label e a aprovação com label. Os canários locais não alteram a `main` nem o GitHub.

## JSON Schemas

O validador usa os [schemas do pacote](../../src/raio_x/schemas/) e descobre recursivamente arquivos `.json` em `tests/fixtures/` e nos [exemplos](../../tests/engenharia/fixtures/ef_13/exemplos/). O primeiro subdiretório deve ter o nome do schema sem `.json`, por exemplo `tests/fixtures/schema_lead/casos/caso.json`. Um JSON sem schema correspondente é erro; Markdown de coleta e esboços de prompt com placeholders não são instâncias dos schemas.

```bash
.venv/bin/python scripts/gerar-openapi.py --validar-fixtures
.venv/bin/pytest -q tests/engenharia/test_ef_13_contratos.py
```

## Regra para rotas legadas

Mudanças de armazenamento, entidades ou execução não devem alterar o contrato que o cliente atual recebe. Preserve métodos e caminhos, parâmetros e defaults, códigos e tipos de mídia, campos de resposta e seus significados. Em particular, ao migrar tarefas e lotes, mantenha `/api/tarefas` e suas subrotas, `/api/lotes` e a ativação/consulta de lotes. Adapte IDs e estados internos na borda HTTP para preservar IDs, estados e comportamento observáveis; não obrigue o cliente atual a conhecer as novas entidades. Prefira campos opcionais e rotas novas; se um contrato incompatível for necessário, disponibilize uma rota versionada ou um adaptador durante a migração, em vez de substituir a rota legada silenciosamente.

Várias respostas HTTP do app são dicionários sem modelo explícito: o snapshot não captura todos os campos, erros ou regras de comportamento. Nesses casos, preserve a cobertura HTTP existente e cubra com testes de cliente as mudanças que o OpenAPI não consegue descrever. O oasdiff não substitui esses testes.
