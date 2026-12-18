# Lint e formatação (EF.04)

Na raiz do worktree, com as dependências travadas já instaladas, rode `./verificar.sh tudo`. O CI chama os mesmos plugins por grupo (`./verificar.sh py` e `./verificar.sh web`). Para rodar apenas os checks de lint:

```bash
bash verificar.d/py-ruff.sh
bash verificar.d/web-biome.sh
```

## Python: Ruff

`ruff.toml` seleciona `E`, `F`, `W`, `B`, `S`, `BLE`, `UP` e `SIM`, com alvo Python 3.12. `E501` é desabilitada: quebras de linha ficam a cargo do formatter, sem exigir que literais e comentários longos sejam partidos artificialmente. `S101` é liberada apenas em `tests/**`, onde `assert` é a interface do pytest. O plugin roda `ruff check` e `ruff format --check` na raiz. Para aplicar a formatação: `.venv/bin/ruff format`.

`C901` mede complexidade ciclomática com limite 10. `.venv/bin/ruff check --select C901` lista as funções acima do limite. As 10 ocorrências de partida estão em [`qualidade/c901-linha-de-base.txt`](../../qualidade/c901-linha-de-base.txt) no formato `arquivo:função:complexidade`, sem `noqa` no código. `py-ruff` não seleciona a família C90. O [plugin C901](../../verificar.d/py-c901.sh) roda a catraca por função separadamente, via `scripts/catraca-c901.py`.

Corrija o diagnóstico ou justifique a exceção no ponto em que ela ocorre. Não abra exceção para uma família inteira de regras. No caso `BLE001`, prefira capturar só as classes esperadas. Uma fronteira de falha fechada que precise capturar `Exception` deve usar `# noqa: BLE001 — <motivo>` e explicar por que a falha não pode virar aprovação ou por que o erro original deve ser preservado. Há 13 capturas com essa supressão; a captura que registra a falha e a relança não precisa dela.

O Ruff exclui `tests/engenharia/fixtures/` da descoberta de arquivos; o teste aponta explicitamente para os dois exemplos do EF.04. Rode `.venv/bin/pytest -q tests/engenharia/test_ef_04_lint.py`: a captura específica passa; a captura ampla sem justificativa falha com `BLE001`.

## Web: Biome

`biome.json` cobre `web/src`, `web/index.html`, `web/vite.config.ts` e `web/tsconfig.json`. Lockfiles, artefatos de build e fixtures fora desses caminhos não entram. `biome ci --error-on-warnings` verifica formatação, lint e organização de imports; avisos também reprovam. Para aplicar só a formatação: `web/node_modules/.bin/biome format --write` (na raiz). Revise as correções de lint separadamente. Supressões `biome-ignore` devem listar a regra e o motivo junto do trecho afetado.

O plugin web roda também `node --test tests/engenharia/test_ef_04_biome.mjs`, sem depender da venv. O teste copia a configuração e as fixtures para uma árvore temporária: o arquivo conforme passa; `debugger` e a formatação incorreta falham pelos diagnósticos esperados. A descoberta normal não analisa o canário fora do escopo web.
