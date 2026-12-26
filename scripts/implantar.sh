#!/usr/bin/env bash
# Implanta localmente uma tag SemVer do Sift, sem tocar na versão ativa até o smoke passar.
#   scripts/implantar.sh v1.2.3
# Passos: extrai a tag em <raiz>/<tag>, prepara dependências e web/dist, faz backup de saida/,
# roda o smoke E2E e só então troca o symlink <raiz>/atual. Falha em qualquer passo aborta.
# Variáveis:
#   SIFT_LOCAL_ROOT  raiz das versões (padrão ~/.local/share/sift-local)
#   SAIDA            dados da aplicação (padrão <raiz>/saida)
#   PORTA            porta da instância (padrão 8000); repassada ao smoke
#   SIFT_REPO        repositório com a tag (padrão: o deste script)
#   SIFT_PY          interpretador do backup (padrão <versão>/.venv/bin/python)
#   WEB_DIST_TAR     web-dist.tar.gz do release; sem ele, o front é compilado com npm
#   PREPARAR_CMD     substitui o preparo (uv sync, web/dist, Chromium); roda na pasta da versão
#   SIFT_SMOKE_ESPERA_S  segundos, de 1 a 3600, que o smoke espera o servidor responder (padrão 180)
#   SMOKE_CMD        substitui o smoke (padrão: jornadas E2E de URL e CSV); roda na pasta da versão
# Staging = mesmo script com outra SIFT_LOCAL_ROOT, SAIDA e PORTA: docs/engenharia/runbooks/release.md.
set -euo pipefail

falhar() { printf 'ERRO: %s\n' "$1" >&2; exit 1; }
passo() { printf '==> %s\n' "$1"; }

if (( $# != 1 )); then
  printf 'Uso: %s vX.Y.Z\n' "$0" >&2
  exit 2
fi
tag=$1
if [[ ! $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]]; then
  falhar "tag '$tag' não é SemVer (vX.Y.Z ou vX.Y.Z-pre)."
fi

# Conferido antes de qualquer efeito. Ausente vale o padrão; vazio ou fora da faixa é recusado.
espera=${SIFT_SMOKE_ESPERA_S-180}
[[ $espera =~ ^[0-9]{1,4}$ ]] && (( 10#$espera >= 1 && 10#$espera <= 3600 )) ||
  falhar "SIFT_SMOKE_ESPERA_S inválida (use um número inteiro de segundos, de 1 a 3600)."
export SIFT_SMOKE_ESPERA_S=$((10#$espera))

repo=${SIFT_REPO:-$(cd -- "$(dirname -- "$0")/.." && pwd)}
commit=$(git -C "$repo" rev-parse -q --verify "refs/tags/$tag^{commit}") ||
  falhar "tag $tag não existe em $repo."

raiz=${SIFT_LOCAL_ROOT:-$HOME/.local/share/sift-local}
mkdir -p -- "$raiz"
raiz=$(cd -- "$raiz" && pwd)
saida=${SAIDA:-$raiz/saida}
mkdir -p -- "$saida"
saida=$(cd -- "$saida" && pwd)
export PORTA=${PORTA:-8000} SAIDA=$saida

exec 9>"$raiz/.trava"
flock -n 9 || falhar "outra implantação ou reversão está em andamento em $raiz."

destino=$raiz/$tag
[[ ! -e $destino ]] || falhar "$destino já existe. Para voltar a ela use reverter.sh; para reinstalar, mova a pasta."
atual=$raiz/atual
anterior=
if [[ -L $atual ]]; then
  anterior=$(basename -- "$(readlink -- "$atual")")
elif [[ -e $atual ]]; then
  falhar "$atual existe e não é um symlink."
fi

concluido=0
promovendo=0
# Desfaz a gravação do registro de implantação: volta ao conteúdo anterior de cada campo (ou apaga o campo
# que não existia). Só roda se a troca de 'atual' não aconteceu: registro e link nunca divergem.
restaurar_registro() {
  local campo
  for campo in "${campos[@]}"; do
    rm -f -- "$estado/.$campo.novo"
    if [[ -f $estado/.$campo.antes ]]; then
      mv -f -- "$estado/.$campo.antes" "$estado/$campo"
    else
      rm -f -- "$estado/$campo"
    fi
  done
}
encerrar() {
  # Interrompido depois do 'mv' de 'atual' e antes de 'concluido=1': a promoção já valeu, não se desfaz.
  if [[ -L $atual && $(readlink -- "$atual") == "$tag" ]]; then concluido=1; fi
  if (( promovendo )); then
    if (( concluido )); then rm -f -- "$estado"/.{anterior,backup,saida,implantada}.antes; else restaurar_registro; fi
    rm -f -- "$raiz/.atual.novo"
  fi
  if (( ! concluido )) && [[ -d $destino ]]; then
    local falho=$destino.falhou-$(date -u +%Y%m%dT%H%M%SZ)
    mv -- "$destino" "$falho"
    printf 'Implantação abortada; "atual" não mudou. Restos para diagnóstico: %s\n' "$falho" >&2
  fi
}
trap encerrar EXIT

passo "Extraindo $tag (${commit:0:12}) em $destino"
mkdir -- "$destino"
git -C "$repo" archive --format=tar "$tag" | tar -x -C "$destino"
printf 'tag=%s\ncommit=%s\n' "$tag" "$commit" >"$destino/.implantacao"

preparar_padrao='uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra e2e &&
if [ -n "${WEB_DIST_TAR:-}" ]; then tar -xzf "$WEB_DIST_TAR" -C web;
else npm --prefix web ci --no-audit --no-fund && npm --prefix web run build; fi &&
.venv/bin/python -m playwright install --only-shell chromium'
smoke_padrao='.venv/bin/python -m pytest -q -m e2e --allow-hosts=127.0.0.1,localhost tests/e2e/test_jornadas.py -k "url_avulsa or csv"'

passo "Preparando dependências e web/dist"
(cd -- "$destino" && bash -c "${PREPARAR_CMD:-$preparar_padrao}") || falhar "preparo da versão falhou."

py=${SIFT_PY:-$destino/.venv/bin/python}
[[ -x $py ]] || falhar "interpretador $py ausente; o preparo não criou o ambiente."

passo "Backup de $saida"
mkdir -p -- "$raiz/backups"
backup=$raiz/backups/antes-$tag-$(date -u +%Y%m%dT%H%M%SZ).tar.gz
PYTHONPATH=$destino/src${PYTHONPATH:+:$PYTHONPATH} "$py" -m raio_x backup "$saida" "$backup" ||
  falhar "backup de saida/ falhou."

passo "Smoke E2E em $tag"
if ! (cd -- "$destino" && bash -c "${SMOKE_CMD:-$smoke_padrao}"); then
  falhar "smoke falhou em $tag; o symlink 'atual' não foi trocado."
fi

passo "Trocando 'atual' para $tag"
estado=$raiz/estado
mkdir -p -- "$estado"
campos=(anterior backup saida implantada)
# Registro anterior guardado ANTES de qualquer escrita: se a promoção for interrompida (erro, Ctrl-C,
# kill) entre a gravação do registro e a troca de 'atual', 'encerrar' o restaura. Sem isso, a versão
# ativa continuaria a anterior com o registro da candidata, e 'reverter' recusaria ("registro desatualizado").
rm -f -- "$estado"/.{anterior,backup,saida,implantada}.antes
for campo in "${campos[@]}"; do
  if [[ -f $estado/$campo ]]; then cp -p -- "$estado/$campo" "$estado/.$campo.antes"; fi
done
promovendo=1
for campo in "${campos[@]}"; do
  case $campo in
    anterior) valor=$anterior ;;
    backup) valor=$backup ;;
    saida) valor=$saida ;;
    implantada) valor=$tag ;;
  esac
  printf '%s\n' "$valor" >"$estado/.$campo.novo"
  mv -- "$estado/.$campo.novo" "$estado/$campo"
done
ln -s -- "$tag" "$raiz/.atual.novo"
mv -T -- "$raiz/.atual.novo" "$atual"
concluido=1
rm -f -- "$estado"/.{anterior,backup,saida,implantada}.antes
printf 'Implantada %s (anterior: %s). Backup: %s\n' "$tag" "${anterior:-nenhuma}" "$backup"
