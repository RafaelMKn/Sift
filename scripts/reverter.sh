#!/usr/bin/env bash
# Volta a versão local ao estado anterior à última implantação: restaura o backup de saida/
# feito por implantar.sh e só então aponta o symlink 'atual' para a versão anterior.
#   scripts/reverter.sh [--verificar]
# Com --verificar só confere os pré-requisitos (registro, versão anterior, backup, interpretador),
# sem restaurar nada e sem exigir a aplicação fechada: quem opera um serviço no ar usa isso antes
# de pará-lo (staging.sh reverter).
# Variáveis: SIFT_LOCAL_ROOT, SAIDA e SIFT_PY, como em implantar.sh (SAIDA assume a da implantação).
# Feche a aplicação antes. Nada é apagado: os dados atuais ficam em <saida>.anterior-<UTC>-<id>
# e a pasta da versão revertida continua em <raiz>/<tag>. Só reverte um nível (o último deploy).
set -euo pipefail

falhar() { printf 'ERRO: %s\n' "$1" >&2; exit 1; }
passo() { printf '==> %s\n' "$1"; }

verificar=0
if (( $# == 1 )) && [[ $1 == --verificar ]]; then
  verificar=1
elif (( $# != 0 )); then
  printf 'Uso: %s [--verificar]\n' "$0" >&2
  exit 2
fi

raiz=${SIFT_LOCAL_ROOT:-$HOME/.local/share/sift-local}
[[ -d $raiz ]] || falhar "raiz $raiz não existe; nada foi implantado."
raiz=$(cd -- "$raiz" && pwd)

exec 9>"$raiz/.trava"
flock -n 9 || falhar "outra implantação ou reversão está em andamento em $raiz."

estado=$raiz/estado
atual=$raiz/atual
lido() { [[ -f $estado/$1 ]] && cat -- "$estado/$1" || true; }

implantada=$(lido implantada)
anterior=$(lido anterior)
backup=$(lido backup)
saida=${SAIDA:-$(lido saida)}

[[ -n $implantada ]] || falhar "sem registro de implantação em $estado; nada para reverter."
[[ -n $anterior ]] || falhar "$implantada foi a primeira implantação: não há versão anterior para voltar."
[[ -L $atual && $(basename -- "$(readlink -- "$atual")") == "$implantada" ]] ||
  falhar "'atual' não aponta para $implantada (registro desatualizado); confira $raiz à mão."
[[ -d $raiz/$anterior ]] || falhar "pasta da versão anterior $raiz/$anterior não existe."
[[ -f $backup ]] || falhar "backup $backup não existe."
[[ -n $saida ]] || falhar "pasta de dados desconhecida; defina SAIDA."

py=${SIFT_PY:-$raiz/$anterior/.venv/bin/python}
[[ -x $py ]] || falhar "interpretador $py ausente."

if (( verificar )); then
  printf 'Reversão possível: %s -> %s (backup %s).\n' "$implantada" "$anterior" "$backup"
  exit 0
fi

passo "Restaurando $backup em $saida"
PYTHONPATH=$raiz/$anterior/src${PYTHONPATH:+:$PYTHONPATH} "$py" -m raio_x restaurar "$backup" "$saida" --substituir ||
  falhar "restauração recusada; 'atual' continua em $implantada e os dados não mudaram."

passo "Apontando 'atual' para $anterior"
ln -s -- "$anterior" "$raiz/.atual.novo"
mv -T -- "$raiz/.atual.novo" "$atual"
mv -- "$estado" "$raiz/estado.revertido-$(date -u +%Y%m%dT%H%M%SZ)"
printf 'Revertido: %s -> %s. Dados restaurados de %s.\n' "$implantada" "$anterior" "$backup"
