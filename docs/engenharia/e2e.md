# Jornadas E2E do Sift

## Como rodar

Na raiz do worktree, com o Node indicado em `.nvmrc` e o `uv` do projeto:

```sh
uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra e2e
npm --prefix web ci --no-audit --no-fund
.venv/bin/python -m playwright install --only-shell chromium
./verificar.sh e2e
```

No Ubuntu do CI, o Playwright também instala as bibliotecas do sistema com `--with-deps`. O Playwright Python vem no lock pelo extra `e2e`; não é necessário adicionar um pacote npm ou manter outro lock. A instalação inicial de dependências e do Chromium pode precisar de rede; a compilação e as jornadas não precisam.

`./verificar.sh e2e` recompila `web/dist` e roda apenas a marca `e2e`. O grupo fica fora de `./verificar.sh tudo` e da seleção padrão do pytest. O workflow `E2E` roda em push para `main`, diariamente às 06:23 UTC e em PRs que alterem `web/**`, `src/raio_x/web/**` ou o próprio harness e suas dependências diretas.

## Cobertura e isolamento

- **URL avulsa:** envia pela fila, aguarda a consulta concluída, abre o Raio-X e confere o trecho exibido na evidência.
- **CSV:** envia um arquivo pela interface, espera o lote ficar concluído e ativo, baixa o CSV pelo link da fila e confere os dados do lead exportado.
- **Portfólio:** cadastra, recarrega para confirmar a leitura, edita e arquiva uma oferta. O arquivamento é a exclusão lógica do produto; com o filtro, a oferta continua acessível após recarregar.
- **Base de empresas:** abre a lista pelo menu, filtra, abre uma empresa e volta com os mesmos filtros; confere a máscara do CPF e as seções sem análise. Outra jornada faz o caminho pelo teclado em 375 px e confere que nada passa da largura da janela.
- **Jornada completa (#56):** em 1280 e 375 px, do objetivo ao CSV baixado: prévia e seleção de três empresas, confirmação do limite, investigação, dossiê com os oito gates, lista, bloqueio de um contato e exportação. A lista e o arquivo têm a contagem exata, sem a empresa reprovada nem o contato bloqueado. Um dos sites é hostil: nada dele executa nem gera pedido, e as listas de pedidos ao servidor de sites, de nomes no DNS e do navegador são as esperadas. Uma variante sem chave de IA mostra no dossiê o que falta e não gera arquivo.

O FastAPI real serve `web/dist` com Uvicorn em uma porta efêmera em `127.0.0.1`, com armazenamento temporário por jornada. Um `http.server`, também em loopback e porta efêmera, serve os catálogos sintéticos de `tests/e2e/sites/`. As URLs inseridas na interface passam pela validação real; depois, o buscador de teste mapeia essas URLs para os arquivos locais, sem resolver os domínios ou seguir redirecionamentos. `servidor_app.py` injeta as respostas de IA pela costura de execução do provedor, sem editar `src/`, sem credenciais reais e sem carregar `.env`. As jornadas não avaliam a qualidade da IA real nem a leitura real dos sites pelo conector HTTP.

A jornada completa usa outro modo do mesmo entrypoint (`--jornada`): sobe o app que `raio-x web` monta, sem dado pré-gravado, e simula só a rede até os sites, o DNS, a IA e o catálogo, com o mundo sintético de `tests/jornada_completa_suporte.py`. Nesse modo, a leitura dos sites passa pelo transporte real do produto até o servidor local. O processo do servidor anota e barra conexão, datagrama e consulta de nome fora do loopback e a criação de processo filho. O navegador ainda pede a folha de fontes externa do CSS, que o harness aborta.

O dossiê é onde o texto da página hostil aparece na tela, pelo nome que ela declara. A lista não mostra texto de página. Marcação no nome ou na resposta da IA é recusada antes de chegar à tela.

O pytest-socket permite apenas `--allow-hosts=127.0.0.1,localhost` (além dos sockets Unix já permitidos pela suíte). O Uvicorn roda em outro processo e aplica sua própria restrição de conexões. No Chromium, a interceptação do Playwright permite somente as origens locais do app e das fixtures; até a fonte externa do CSS é abortada. Service Workers e WebSockets são bloqueados. O navegador também usa um proxy local sem listener, com exceção só das duas portas do harness; os demais nomes não são resolvidos pelo navegador. Essas guardas não substituem um sandbox do sistema operacional.

## Evidência local

Em 09/12/2026, no Fedora 44, com Python 3.12.16, Node 26.8.2 e Playwright 1.65.3, as etapas locais do job levaram **32,06 s**: `uv sync` com ambiente pronto, `npm ci` com cache e `./verificar.sh e2e` (27 s, inclui build e três jornadas). O Chromium e as bibliotecas do sistema já estavam disponíveis; não estão incluídos download, preparação do runner nem checkout. A etapa E2E foi executada ainda dentro de um namespace Linux com apenas `lo`:

```sh
unshare --user --map-root-user --net bash -c 'ip link set lo up && ip -br address && ./verificar.sh e2e'
```

Para repetir o canário, retire **temporariamente** `/api/fila/exportar.csv` de `app.router.routes` logo após `criar_app(...)` no entrypoint de teste. Não altere a jornada nem faça commit da mutação. Com o front compilado, rode:

```sh
.venv/bin/pytest -q -m e2e --allow-hosts=127.0.0.1,localhost tests/e2e -k csv
```

Com a rota retirada, a resposta caiu no fallback da SPA (HTTP 200, `exportar.html`), e o teste falhou por não receber o arquivo CSV esperado. Restaure a rota e rode o mesmo teste: ele deve baixar e conferir o CSV. Em caso de falha de inicialização, o harness mostra o `uvicorn.log` do diretório temporário da jornada.
