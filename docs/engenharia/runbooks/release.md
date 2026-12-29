# Runbook: release e implantação local

Escopo: gerar um release a partir de uma tag SemVer e instalá-lo na máquina local (ou num staging local). Deploy em servidor não está aqui: fica para a Fase 2. Para desfazer uma implantação, veja [rollback](rollback.md).

## Gerar o release

Antes, preencha o [checklist de release do Beta](checklist-release-beta.md). Enviar a tag já publica o release, e isso depende da aprovação do mantenedor.

1. Tenha o commit na `main` (merge por PR, conforme a [governança](../governanca.md)).
2. Crie e envie a tag. Só `vX.Y.Z` e `vX.Y.Z-pre` (SemVer) passam; `-pre` publica como pré-release:

```bash
git fetch origin main && git switch --detach origin/main
git tag v1.2.3
git push origin v1.2.3
```

O workflow `Release` ([release.yml](../../../.github/workflows/release.yml)) roda no push da tag: confere o formato e que o commit está na `main`, compila `web/` e cria o release com notas automáticas (`--generate-notes`) e o artefato `web-dist.tar.gz` (conteúdo de `web/dist`). O pacote traz `dist/LICENCAS-DE-TERCEIROS.md`, com os avisos de licença dos pacotes do npm que entram na interface e da Public Suffix List, que entra como texto; quem o gera é o build do Vite (`build.license` e um plugin em `web/vite.config.ts`). `contents: write` fica só no job `release`, porque criar release exige escrita; o restante do workflow é somente leitura. As actions seguem fixadas por SHA.

Nenhuma tag foi criada pelo marco P0 (pendência remota): a primeira execução real do workflow acontece com a primeira tag.

## Implantar numa máquina local

```bash
scripts/implantar.sh v1.2.3
```

Por padrão tudo vive em `~/.local/share/sift-local` (mude com `SIFT_LOCAL_ROOT`):

```
sift-local/
  v1.2.3/          código da tag (git archive), .venv e web/dist próprios
  atual -> v1.2.3  symlink trocado só depois do smoke
  saida/           dados (SAIDA; fica fora das versões)
  backups/         antes-<tag>-<UTC>.tar.gz, um por implantação
  estado/          registro da última implantação (usado pelo reverter.sh)
```

Feche a aplicação antes: o backup não é uma fotografia atômica de `saida/` ([restore](restore.md)). Ordem do script, que aborta no primeiro erro:

1. valida a tag (SemVer, existente no repositório) e pega uma trava em `<raiz>/.trava` (duas execuções simultâneas se recusam);
2. extrai a tag em `<raiz>/<tag>`; recusa se a pasta já existe;
3. prepara a versão: `uv sync --frozen`, `web/dist` e o Chromium do Playwright. Com `WEB_DIST_TAR=web-dist.tar.gz` (baixado do release) o front não é recompilado; sem ele, usa `npm ci` e `npm run build`;
4. faz o backup de `saida/` com `sift backup`;
5. roda o smoke: as jornadas E2E de URL avulsa e CSV do [harness](../e2e.md), com armazenamento temporário (não mexem em `saida/`). O smoke espera o servidor de teste responder por até `SIFT_SMOKE_ESPERA_S` segundos e segue assim que ele responde;
6. só com o smoke verde troca `atual` por `rename` atômico.

Smoke ou preparo com falha: `atual` e `saida/` ficam como estavam, e a pasta da tentativa vira `<tag>.falhou-<UTC>` para diagnóstico (apague à mão). Depois de implantar, suba a versão ativa (sem `SAIDA`, o `subir.sh` usaria `saida/` dentro da pasta da versão):

```bash
SAIDA=~/.local/share/sift-local/saida PORTA=8000 ~/.local/share/sift-local/atual/subir.sh --rapido
```

Para reimplantar a mesma tag, mova a pasta `<raiz>/<tag>` antes.

## Staging local

Staging é o mesmo script com raiz, dados e porta próprios, sobre uma **cópia** dos dados. Nunca aponte `SAIDA` para a produção:

```bash
export SIFT_LOCAL_ROOT=~/.local/share/sift-staging SAIDA=~/.local/share/sift-staging/saida PORTA=8001
mkdir -p "$SIFT_LOCAL_ROOT" && cp -a ~/.local/share/sift-local/saida "$SAIDA"   # app de produção fechado
scripts/implantar.sh v1.3.0-rc.1
"$SIFT_LOCAL_ROOT/atual/subir.sh" --rapido
```

O staging de um servidor da equipe (serviço em `127.0.0.1`, IA simulada, dados sintéticos, atualização e reversão por script) tem runbook próprio: [staging local](staging.md).

Se o staging ficar bom, rode `scripts/implantar.sh v1.3.0` sem essas variáveis. Os dados de clientes copiados para o staging valem as mesmas regras de sigilo da produção; apague a cópia depois.

## Variáveis

| Variável | Padrão | Uso |
| --- | --- | --- |
| `SIFT_LOCAL_ROOT` | `~/.local/share/sift-local` | raiz das versões |
| `SAIDA` | `<raiz>/saida` | dados; também repassada ao smoke |
| `PORTA` | `8000` | repassada ao smoke e ao `subir.sh` |
| `SIFT_REPO` | repositório do script | de onde a tag é extraída |
| `SIFT_PY` | `<versão>/.venv/bin/python` | interpretador do backup e do restore |
| `SIFT_SMOKE_ESPERA_S` | `180` | segundos, de 1 a 3600, que o smoke espera o servidor; valor vazio ou fora da faixa é recusado antes de qualquer mudança. Só vale em versão que já traz esta opção; as anteriores esperam 30 s |
| `WEB_DIST_TAR` | vazio | usa o artefato do release em vez de compilar |
| `PREPARAR_CMD`, `SMOKE_CMD` | passos acima | substituem preparo e smoke (testes e diagnóstico); rodam na pasta da versão |

## Verificação

```bash
.venv/bin/pytest -q tests/engenharia/test_ef_17_release_rollback.py
```

O teste usa raiz temporária e um clone com tags criadas por ele; cobre implantar N e N+1, reverter, smoke que falha, tag inválida e staging isolado.
