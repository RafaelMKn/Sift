# Tipagem Python gradual (EF.05)

Na raiz do worktree, com o extra `dev` instalado de `uv.lock`, rode:

```bash
bash verificar.d/py-mypy.sh
.venv/bin/pytest -q tests/engenharia/test_ef_05_mypy.py
```

O plugin roda no `./verificar.sh py` e, por esse comando, no CI. Primeiro confere a lista estrita; depois roda mypy em todo `src/raio_x` com o plugin `pydantic.mypy`. O CI não precisa instalar o extra `crawl` para fazer esse check.

## Adicionar ou promover módulos

1. Anote o módulo e registre seu nome Python completo em [`qualidade/mypy-estritos.txt`](../../qualidade/mypy-estritos.txt). Para `__init__.py`, use o nome do pacote, sem `.__init__`. Módulo novo não entra no inventário legado.
2. Garanta que [`mypy.ini`](../../mypy.ini) aplique a ele as flags da seção estrita existente. `raio_x.web.*` já cobre o pacote web e seus submódulos. Para os demais, acrescente o nome à seção estrita. Mypy 2.4 só oferece o atalho `strict` globalmente; a seção explicita as flags equivalentes, com `warn_redundant_casts` global.
3. O [verificador](../../scripts/checar-mypy-estritos.py) compara com `git show origin/main:qualidade/mypy-estritos.txt`. Sem a ref ou a lista na base, anuncia bootstrap e ainda valida a lista e a configuração atuais. O verificador não faz `fetch`; a fixture é exclusiva dos canários.

O verificador usa as opções efetivas do próprio mypy: uma seção mais específica não pode enfraquecer um módulo listado. Ao atualizar a versão do mypy, revise as flags de `--strict` e rode os canários. Nas rotas FastAPI legadas, não deixe a nova anotação de retorno inferir um modelo de resposta que altere a serialização ou o OpenAPI.

A linha de base gradual não desliga os diagnósticos do pacote. A única exceção é `raio_x.coleta`, registrada por módulo e com motivo em `mypy.ini`: Crawl4AI é opcional, não tem tipagem distribuída e a inicialização legada tem diagnóstico próprio. Não use `ignore_errors` em módulos estritos.

Os testes chamam os comandos por subprocesso: o mypy aceita a fixture válida e rejeita retorno incompatível e função sem anotação em um módulo web; o verificador aceita a lista preservada e rejeita tanto a remoção quanto uma configuração que silencie os erros de um módulo estrito.
