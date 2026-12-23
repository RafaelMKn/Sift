# Tipagem Python gradual (EF.05)

Na raiz do worktree, com o extra `dev` instalado de `uv.lock`, rode:

```bash
bash verificar.d/py-mypy.sh
.venv/bin/pytest -q tests/engenharia/test_ef_05_mypy.py
```

O plugin roda no `./verificar.sh py` e, por esse comando, no CI. Primeiro confere a lista estrita; depois roda mypy em todo `src/raio_x` com o plugin `pydantic.mypy`. O CI não precisa instalar o extra `e2e` para fazer esse check.

## Adicionar ou promover módulos

1. Anote o módulo e registre seu nome Python completo em [`qualidade/mypy-estritos.txt`](../../qualidade/mypy-estritos.txt). Para `__init__.py`, use o nome do pacote, sem `.__init__`. Módulo novo não entra no inventário legado.
2. Módulo novo não precisa de entrada em [`mypy.ini`](../../mypy.ini): a seção `raio_x.*` já aplica as flags estritas a ele. O arquivo só muda se o módulo importar uma biblioteca sem tipos distribuídos, como `extruct` e `lxml`. Para promover um legado, registre-o na lista e retire o nome dele da seção dos legados; no caso de `raio_x.coleta`, remova a seção própria. Mypy 2.4 só oferece o atalho `strict` globalmente; a seção `raio_x.*` explicita as flags equivalentes, com `warn_redundant_casts` global. As seções dos legados herdam de `raio_x.*` e desligam essas flags uma a uma: flag nova na seção estrita também precisa ser desligada nelas.
3. O [verificador](../../scripts/checar-mypy-estritos.py) compara com `git show origin/main:qualidade/mypy-estritos.txt`. Sem a ref ou a lista na base, anuncia bootstrap e ainda valida a lista e a configuração atuais. O verificador não faz `fetch`; a fixture é exclusiva dos canários.

O verificador usa as opções efetivas do próprio mypy: uma seção mais específica não pode enfraquecer um módulo listado. Ao atualizar a versão do mypy, revise as flags de `--strict` e rode os canários. Nas rotas FastAPI legadas, não deixe a nova anotação de retorno inferir um modelo de resposta que altere a serialização ou o OpenAPI.

A linha de base gradual não desliga os diagnósticos do pacote. A única exceção é `raio_x.coleta`, registrada por módulo e com motivo em `mypy.ini`: o módulo veio do protótipo e ainda não tem tipagem estrita. Não use `ignore_errors` em módulos estritos.

Os testes chamam os comandos por subprocesso: o mypy aceita a fixture válida e rejeita retorno incompatível e função sem anotação em um módulo web e em módulos novos, que não constam do `mypy.ini`; cada legado continua no nível gradual. O verificador aceita a lista preservada e o módulo novo registrado nela. Rejeita a remoção, o módulo novo fora da lista, a exclusão de módulos e a configuração que afrouxe ou silencie um módulo estrito.
