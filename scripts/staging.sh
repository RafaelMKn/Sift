#!/usr/bin/env bash
# Opera o staging local do Sift: só em 127.0.0.1, IA simulada, dados sintéticos.
#   scripts/staging.sh subir|parar|reiniciar|status|logs|escuta|lote|medir|reverter
# Pressupõe uma versão implantada em <raiz>/atual (scripts/staging-atualizar.sh <ref>).
# O servidor (staging-servidor.py) é deste diretório de scripts, não da versão implantada: assim o
# staging sobe qualquer versão do Sift, inclusive uma main que ainda não traz os scripts do staging.
# Regra de falha: reverter e atualizar que forem recusados ou falharem deixam o serviço atual no ar.
# Variáveis:
#   SIFT_LOCAL_ROOT  raiz do staging (padrão ~/.local/share/sift-staging)
#   SAIDA            dados sintéticos (padrão <raiz>/saida)
#   PORTA            porta em 127.0.0.1 (padrão 18761)
#   STAGING_MEM_MB   limite de memória virtual do processo, em MiB (padrão 1536; RLIMIT_AS)
#   STAGING_NICE     prioridade de CPU (padrão 19: a mais baixa)
#   STAGING_ESPERA_S segundos até a subida responder (padrão 300; o import é lento com a CPU cheia)
#   STAGING_PY       interpretador (padrão <atual>/.venv/bin/python)
set -euo pipefail

falhar() { printf 'ERRO: %s\n' "$1" >&2; exit 1; }
passo() { printf '==> %s\n' "$1"; }

aqui=$(cd -- "$(dirname -- "$0")" && pwd)
raiz=${SIFT_LOCAL_ROOT:-$HOME/.local/share/sift-staging}
mkdir -p -- "$raiz"
raiz=$(cd -- "$raiz" && pwd)
saida=${SAIDA:-$raiz/saida}
porta=${PORTA:-18761}
mem_mb=${STAGING_MEM_MB:-1536}
prioridade=${STAGING_NICE:-19}
espera=${STAGING_ESPERA_S:-300}
pidfile=$raiz/run/staging.pid
log=$raiz/logs/staging.log

# Só dígitos, lidos sempre em base 10: zero à esquerda ('08080') não vira octal nem faz o Bash repetir o
# valor num diagnóstico aritmético. No máximo 5 dígitos depois dos zeros: nada estoura a aritmética.
[[ $porta =~ ^0*([0-9]{1,5})$ ]] && porta=$((10#${BASH_REMATCH[1]})) && (( porta >= 1024 && porta <= 65535 )) ||
  falhar "PORTA inválida (use um número de 1024 a 65535); o valor não é repetido."
url=http://127.0.0.1:$porta

python_ferramentas() { printf '%s' "${STAGING_PY:-$(command -v python3)}"; }

pid_vivo() {
  [[ -f $pidfile ]] || return 1
  local pid
  pid=$(<"$pidfile")
  [[ $pid =~ ^[0-9]+$ && -r /proc/$pid/cmdline ]] || return 1
  tr '\0' ' ' <"/proc/$pid/cmdline" | grep -q 'staging-servidor.py' || return 1
  printf '%s' "$pid"
}

versao_no_ar() { curl -fsS -m 5 "$url/staging/versao" 2>/dev/null || true; }

subir() {
  local atual=$raiz/atual versao py pid
  [[ -L $atual ]] || falhar "nenhuma versão implantada em $raiz. Rode scripts/staging-atualizar.sh <ref>."
  versao=$(readlink -f -- "$atual")
  py=${STAGING_PY:-$versao/.venv/bin/python}
  [[ -x $py ]] || falhar "interpretador $py ausente."
  [[ -f $aqui/staging-servidor.py ]] || falhar "staging-servidor.py ausente em $aqui."
  if pid=$(pid_vivo); then printf 'Já no ar (PID %s) em %s\n' "$pid" "$url"; return 0; fi
  if (exec 3<>"/dev/tcp/127.0.0.1/$porta") 2>/dev/null; then falhar "a porta $porta já está em uso."; fi
  mkdir -p -- "$raiz/run" "$raiz/logs" "$saida"
  passo "Subindo ${versao##*/} em $url (nice $prioridade, ${mem_mb} MiB de memória virtual)"
  printf '[%s] subir versao=%s porta=%s\n' "$(date -u +%FT%TZ)" "${versao##*/}" "$porta" >>"$log"
  # Ambiente mínimo: nenhuma chave, .env ou proxy do usuário chega ao serviço.
  (
    cd -- "$versao"
    setsid nohup env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=C.UTF-8 PYTHON_DOTENV_DISABLED=1 \
      OPENAI_API_KEY=ficticia-staging SIFT_STAGING_VERSAO="$versao" \
      nice -n "$prioridade" ionice -c2 -n7 prlimit --as=$((mem_mb * 1048576)) \
      "$py" "$aqui/staging-servidor.py" --saida "$saida" --porta "$porta" >>"$log" 2>&1 </dev/null &
    echo $! >"$pidfile"
  )
  local i
  for ((i = 0; i < espera; i += 2)); do
    # Aliveness pelo PID gravado: logo após o fork o cmdline ainda não é o do servidor.
    kill -0 "$(<"$pidfile")" 2>/dev/null || { tail -n 20 "$log" >&2; falhar "o serviço terminou durante a subida; veja $log."; }
    [[ -n $(versao_no_ar) ]] && break
    sleep 2
  done
  [[ -n $(versao_no_ar) ]] || { parar; falhar "sem resposta em ${espera}s; serviço parado. Veja $log."; }
  printf 'No ar: PID %s, %s\n' "$(pid_vivo)" "$(versao_no_ar)"
}

parar() {
  local pid i
  if ! pid=$(pid_vivo); then printf 'Staging já parado.\n'; rm -f -- "$pidfile"; return 0; fi
  passo "Parando PID $pid"
  kill -TERM "$pid"
  for ((i = 0; i < 20; i++)); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  if kill -0 "$pid" 2>/dev/null; then kill -KILL "$pid"; fi
  rm -f -- "$pidfile"
  printf '[%s] parar pid=%s\n' "$(date -u +%FT%TZ)" "$pid" >>"$log"
  printf 'Parado.\n'
}

status() {
  local pid
  if pid=$(pid_vivo); then
    printf 'No ar: %s\n' "$url"
    ps -o pid,ni,rss,pcpu,etimes,cmd -p "$pid"
    printf 'versão: %s\n' "$(versao_no_ar)"
  else
    printf 'Parado (atual -> %s)\n' "$(readlink -- "$raiz/atual" 2>/dev/null || echo nenhuma)"
    return 3
  fi
}

com_pid() { local pid; pid=$(pid_vivo) || falhar "staging parado."; printf '%s' "$pid"; }

(( $# >= 1 )) || { sed -n '2,4p' "$0" >&2; exit 2; }
comando=$1
shift
case $comando in
  subir) subir ;;
  parar) parar ;;
  reiniciar) parar; subir ;;
  status) status ;;
  logs) tail -n "${1:-50}" "$log" ;;
  escuta) "$(python_ferramentas)" "$aqui/staging-verificar.py" escuta --pid "$(com_pid)" --porta "$porta" ;;
  lote) "$(python_ferramentas)" "$aqui/staging-verificar.py" lote --url "$url" --repetir "${1:-1}" ;;
  medir) "$(python_ferramentas)" "$aqui/staging-verificar.py" medir --pid "$(com_pid)" --url "$url" "$@" ;;
  reverter)
    # 1) Confere tudo com o serviço no ar: uma recusa não toca em nada (nem reinicia).
    SIFT_LOCAL_ROOT=$raiz SAIDA=$saida bash "$aqui/reverter.sh" --verificar || falhar "reversão recusada; o serviço atual continua no ar, sem alteração."
    estava=0
    if pid_vivo >/dev/null; then estava=1; fi
    # 2) A restauração dos dados exige o app fechado. Se ainda assim falhar, volta a subir a
    #    versão atual (o reverter.sh só troca 'atual' depois de restaurar com sucesso).
    parar
    if ! SIFT_LOCAL_ROOT=$raiz SAIDA=$saida bash "$aqui/reverter.sh"; then
      printf 'Reversão falhou; religando a versão atual.\n' >&2
      if (( estava )); then subir || printf 'ERRO: a versão atual não voltou a subir; veja %s.\n' "$log" >&2; fi
      exit 1
    fi
    subir
    ;;
  *) falhar "comando '$comando' desconhecido (subir|parar|reiniciar|status|logs|escuta|lote|medir|reverter)." ;;
esac
