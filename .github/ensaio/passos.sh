#!/usr/bin/env bash
# Ensaio em Mac e Fedora: cada passo cola um bloco num terminal (tmux) que fica aberto entre os steps.
# Uso: passos.sh <passo>. Ambiente: SO (mac|fedora), E (esta pasta), ENSAIO_TMP, SHA (commit em
# teste) e ANTIGO (versão anterior, de onde sai o banco antigo).
set -uo pipefail

SO=${SO:?}
EU=$(id -un)
E=${E:?}
T=${ENSAIO_TMP:?}
SHA=${SHA:?}
ANTIGO=${ANTIGO:?}
B=$T/blocos
F=$T/fotos
H=$T/ferramentas
URL=http://127.0.0.1:8000
if [ "$SO" = mac ]; then
  CASA=$T/casa D=mac X=zsh ARQ_ENV=$T/casa/Sift/.env
  DADOS=$T/casa/Sift/saida APP=mac/p4-diario.zsh
else
  CASA=/home/ensaio D=linux X=sh ARQ_ENV=/home/ensaio/.local/share/sift-local/.env
  DADOS=/home/ensaio/.local/share/sift-local/saida APP=linux/p4-abrir.sh
fi
RAIZ=$CASA/.local/share/sift-local

tm() { tmux -S "$T/tmux.sock" "$@"; }
marcas() { wc -l <"$T/marcas/$1" | tr -d ' '; }
modo() { if [ "$SO" = mac ]; then stat -f '%Lp' "$1"; else stat -c '%a' "$1"; fi; }
como_usuario() { if [ "$SO" = mac ]; then HOME=$CASA "$@"; else runuser -u ensaio -- env HOME="$CASA" "$@"; fi; }
conferir() { # descrição comando...
  local d=$1
  shift
  if "$@"; then echo "OK: $d"; else echo "FALHOU: $d"; return 1; fi
}
tela() { tm capture-pane -p -J -S - -t "$1"; }
na_tela() { grep -Eq -- "$2" <<<"$(tela "$1")"; } # terminal, expressão

mostrar() { # imprime o que apareceu no terminal desde a última vez
  local ini n
  tela "$1" >"$T/$1.tela"
  n=$(awk 'NF{l=NR} END{print l+0}' "$T/$1.tela")
  ini=$(cat "$T/$1.lido")
  [ "$n" -gt "$ini" ] && sed -n "$((ini + 1)),${n}p" "$T/$1.tela"
  echo $((n > 0 ? n - 1 : 0)) >"$T/$1.lido"
}

esperar_marca() { # terminal, quantas marcas havia, segundos
  local fim=$((SECONDS + $3))
  while [ "$(marcas "$1")" -le "$2" ]; do
    [ $SECONDS -ge $fim ] && return 1
    sleep 1
  done
}

esperar_tela() { # terminal, expressão, segundos
  local fim=$((SECONDS + $3))
  until na_tela "$1" "$2"; do
    [ $SECONDS -ge $fim ] && return 1
    sleep 1
  done
}

abrir() { # abre um terminal novo, como quem abre uma janela
  local s=$1 cmd
  if ! tm has-session -t =guarda 2>/dev/null; then
    tmux -f /dev/null -S "$T/tmux.sock" new-session -d -s guarda 'sleep 100000'
    tm set-option -g history-limit 200000
  fi
  tm kill-session -t "=$s" 2>/dev/null
  : >"$T/marcas/$s"
  chmod 666 "$T/marcas/$s"
  echo 0 >"$T/$s.lido"
  if [ "$SO" = mac ]; then
    cmd="env -i HOME='$CASA' USER='$EU' LOGNAME='$EU' SHELL=/bin/zsh TERM=screen-256color LANG=pt_BR.UTF-8 TMPDIR='${TMPDIR:-/tmp}' PATH=/usr/bin:/bin:/usr/sbin:/sbin /bin/zsh -il"
  else
    cmd="runuser -l ensaio"
  fi
  tm new-session -d -s "$s" -x 200 -y 50 -c "$CASA" "$cmd" # janela nova começa na pasta da pessoa
  sleep 4
  na_tela "$s" 'zsh-newuser-install' && tm send-keys -t "$s" q && sleep 2
  if [ "$SO" = mac ]; then
    tm send-keys -t "$s" -l "_marca() { print -r -- \$? >> $T/marcas/$s; }; precmd_functions+=(_marca)"
  else
    tm send-keys -t "$s" -l "PROMPT_COMMAND='echo \$? >> $T/marcas/$s'"
  fi
  tm send-keys -t "$s" Enter
  if ! esperar_marca "$s" 0 60; then
    mostrar "$s"
    echo "o terminal $s não respondeu"
    return 1
  fi
  echo "== terminal novo: $s"
  mostrar "$s" >/dev/null
}

colar() { # terminal, arquivo do bloco: cola de uma vez (colagem entre colchetes) e aperta Enter
  printf '%s' "$(cat "$2")" | tm load-buffer -b bloco -
  tm paste-buffer -p -d -b bloco -t "$1"
  sleep 1
  tm send-keys -t "$1" Enter
}

anunciar() {
  echo "----- bloco $1"
  cat "$B/$1"
  echo "----- tela"
}

digitar() {
  tm send-keys -t "$1" -l "$2"
  tm send-keys -t "$1" Enter
}

perguntar() { # comando de conferência do ensaio, no mesmo terminal
  local antes
  antes=$(marcas "$1")
  digitar "$1" "$2"
  esperar_marca "$1" "$antes" 60
  sleep 1
  mostrar "$1"
}

rodar() { # terminal, bloco, segundos: cola e espera o terminal voltar; devolve o estado do último comando
  local antes
  antes=$(marcas "$1")
  anunciar "$2"
  colar "$1" "$B/$2"
  if ! esperar_marca "$1" "$antes" "$3"; then
    mostrar "$1"
    echo "TEMPO ESGOTADO ($3 s)"
    return 1
  fi
  sleep 1
  mostrar "$1"
  local st
  st=$(tail -n1 "$T/marcas/$1")
  echo "estado do último comando: $st"
  return "$st"
}

servir() { # terminal, bloco, segundos: cola um bloco que sobe o app e espera o /api/status
  local antes fim js
  if pgrep -f 'raio_x web' >/dev/null; then
    pkill -f 'raio_x web'
    echo "(app antigo encerrado pelo ensaio)"
    sleep 2
  fi
  antes=$(marcas "$1")
  fim=$((SECONDS + $3))
  anunciar "$2"
  colar "$1" "$B/$2"
  while ! curl -fsS --max-time 3 "$URL/api/status" >"$T/status.json" 2>/dev/null; do
    if [ "$(marcas "$1")" -gt "$antes" ] || [ $SECONDS -ge $fim ]; then
      mostrar "$1"
      echo "o app não respondeu"
      return 1
    fi
    sleep 2
  done
  sleep 3
  mostrar "$1"
  echo "/api/status: $(cat "$T/status.json")"
  curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$URL/" >"$T/pagina"
  echo "página inicial: HTTP $(cat "$T/pagina")"
  js=$(curl -s --max-time 10 "$URL/" | grep -Eo 'src="/[^"]+\.js"' | head -n1 | cut -d'"' -f2)
  echo 000 >"$T/script"
  [ -z "$js" ] || curl -s -o "$T/tela.js" -w '%{http_code}' --max-time 30 "$URL$js" >"$T/script"
  echo "script principal da tela: ${js:-não achado} HTTP $(cat "$T/script")"
}

build_ok() { # terminal, quantos builds da tela ele já deve mostrar
  conferir "npm run build terminou ($2 neste terminal)" test "$(tela "$1" | grep -c 'built in ')" -ge "$2" &&
    conferir "nenhum erro de TypeScript ou do Vite na tela" test "$(tela "$1" | grep -cE 'error TS[0-9]+|error during build|Build failed')" = 0
}

parar() { # Ctrl+C no terminal
  local antes i
  antes=$(marcas "$1")
  tm send-keys -t "$1" C-c
  if ! esperar_marca "$1" "$antes" 40; then
    mostrar "$1"
    echo "FALHOU: Ctrl+C não devolveu o terminal"
    return 1
  fi
  mostrar "$1"
  for i in $(seq 30); do
    if ! curl -fsS --max-time 2 "$URL/api/status" >/dev/null 2>&1; then
      echo "OK: Ctrl+C parou o app"
      return 0
    fi
    sleep 1
  done
  echo "FALHOU: o app continua no ar depois do Ctrl+C"
  return 1
}

subir_e_parar() { # terminal, bloco, segundos, trecho esperado no /api/status
  local r=0
  servir "$1" "$2" "$3" || return 1
  conferir "/api/status traz $4" grep -q -- "$4" "$T/status.json" || r=1
  conferir "a tela do app abre (HTTP 200)" test "$(cat "$T/pagina")" = 200 || r=1
  conferir "o script principal da tela abre (HTTP 200)" test "$(cat "$T/script")" = 200 || r=1
  parar "$1" || r=1
  return $r
}

ligar() { # sobe o app com o comando de todo dia, num terminal só para isso
  tm has-session -t =app 2>/dev/null || abrir app || return 1
  servir app "$APP" 300
}
desligar() { parar app; }

navegar() { PLAYWRIGHT_BROWSERS_PATH=$T/navegadores "$T/navegador/bin/python" "$H/tela.py" "$@"; }
retrato() { python3 "$H/analises.py" "$@"; }
banco() { como_usuario python3 "$H/conferir_banco.py" "$@"; }
duracao() { echo "$1: $2 s" | tee -a "$T/duracoes.txt"; }

clone_em() { conferir "git rev-parse HEAD = $1" test "$(como_usuario git -C "$CASA/Sift" rev-parse HEAD)" = "$1"; }
implantado_em() { conferir "versão em 'atual' = $1" grep -qx "commit=$1" "$RAIZ/atual/.implantacao"; }
atual_e() { conferir "'atual' aponta para $1" test "$(basename "$(readlink "$RAIZ/atual")")" = "$1"; }

tag_no_clone() { # etiqueta, commit
  como_usuario git -C "$CASA/Sift" tag "$1" "$2" &&
    echo "tag $1 criada só no clone desta máquina de teste, em $2"
}

# ------------------------------------------------------------------ programas e navegador
passo_preparar() {
  mkdir -p "$T/marcas" "$F" "$H" &&
    cp "$E"/gerar.py "$E"/analises.py "$E"/conferir_banco.py "$E"/tela.py "$H/" &&
    chmod -R a+rX "$H" && chmod 1777 "$T/marcas" &&
    python3 "$E/blocos.py" "$E/blocos.txt" "$B" "$SHA" "$ANTIGO"
}

passo_prog_instalar() {
  abrir prog && rodar prog "$SO/programas-1.$X" 420 &&
    conferir "uv instalado" test -x "$CASA/.local/bin/uv" &&
    conferir "nvm instalado" test -s "$CASA/.nvm/nvm.sh"
}

passo_prog_versoes() { # terminal novo depois de instalar; é o mesmo do passo 2
  tm kill-session -t =prog 2>/dev/null
  abrir p2 && rodar p2 "$SO/programas-2.$X" 420 &&
    conferir "Node 26.8.2" na_tela p2 '^v26\.8\.2' &&
    conferir "uv responde" na_tela p2 '^uv [0-9]' || return 1
  perguntar p2 'command -v bash git; bash --version | head -n1'
}

passo_navegador() { # navegador do ensaio, numa pasta fora da instalação de quem testa
  python3 -m venv "$T/navegador" &&
    "$T/navegador/bin/pip" install --quiet --disable-pip-version-check playwright==1.66.1 &&
    PLAYWRIGHT_BROWSERS_PATH=$T/navegadores "$T/navegador/bin/playwright" install --only-shell chromium &&
    echo "navegador do ensaio pronto"
}

# ------------------------------------------------------------------ a) instalação do zero
baixar() { # bloco, commit esperado
  local r=0
  servir p2 "$1" 600 || return 1
  conferir "a tela do app abre (HTTP 200)" test "$(cat "$T/pagina")" = 200 || r=1
  conferir "o script principal da tela abre (HTTP 200)" test "$(cat "$T/script")" = 200 || r=1
  conferir "dados em Sift/saida" grep -q 'Sift/saida' "$T/status.json" || r=1
  clone_em "$2" || r=1
  conferir ".env criado" test -f "$CASA/Sift/.env" || r=1
  parar p2 || r=1
  build_ok p2 1 || r=1
  return $r
}

passo_p2_baixar() { baixar "$D/p2-baixar.$X" "$SHA"; }

passo_p2_chave() {
  local antes
  antes=$(marcas p2)
  anunciar "$D/p2-chave.$X"
  colar p2 "$B/$D/p2-chave.$X"
  if ! esperar_tela p2 '^Cole a chave e aperte Enter: *$' 30; then
    mostrar p2
    echo "FALHOU: o bloco não parou para colar"
    return 1
  fi
  sleep 1
  digitar p2 'valor-inventado-de-ensaio'
  esperar_marca p2 "$antes" 30 || {
    mostrar p2
    return 1
  }
  perguntar p2 'echo "tamanho=${#ANTHROPIC_API_KEY}"'
  conferir "variável com 25 caracteres" na_tela p2 '^tamanho=25' &&
    conferir "o valor colado não apareceu na tela" test "$(tela p2 | grep -c 'valor-inventado')" = 0
}

passo_p2_consulta() {
  subir_e_parar p2 "$D/p2-consulta.$X" 600 sift-prova && build_ok p2 2
}

passo_p2_apagar() {
  rodar p2 "$D/p2-apagar.$X" 60 || return 1
  perguntar p2 'echo "chave=${ANTHROPIC_API_KEY-apagada}"'
  conferir "variável apagada" na_tela p2 '^chave=apagada' &&
    conferir "pasta de teste apagada" test ! -e "$CASA/sift-prova"
}

passo_p2_testes() {
  rodar p2 "$D/p2-testes.$X" 420
  conferir "13 coletados, 13 pulados" na_tela p2 '^13 skipped'
}

passo_p4_preparar() { # Linux
  abrir p4 && perguntar p4 'cd ~/Sift' && rodar p4 linux/p4-preparar.sh 120 &&
    conferir ".env da instalação com 600" test "$(modo "$ARQ_ENV")" = 600
}

instalar_linux() { # commit da v0.1.0
  rodar p4 linux/p4-instalar.sh 960
  conferir "Implantada v0.1.0" na_tela p4 'Implantada v0\.1\.0 \(anterior: nenhuma\)' &&
    implantado_em "$1"
}

instalar_mac() { # commit da v0.1.0
  local r=0
  tag_no_clone v0.1.0 "$1" && abrir p4 && perguntar p4 'cd ~/Sift' || return 1
  subir_e_parar p4 mac/p4-instalar.zsh 600 'Sift/saida' || r=1
  conferir "clone na v0.1.0" test "$(como_usuario git -C "$CASA/Sift" describe --tags)" = v0.1.0 || r=1
  clone_em "$1" || r=1
  build_ok p4 1 || r=1
  return $r
}

passo_p4_instalar() {
  if [ "$SO" = mac ]; then instalar_mac "$SHA"; else tag_no_clone v0.1.0 "$SHA" && instalar_linux "$SHA"; fi
}

passo_p4_abrir() { # comando de todo dia; com o app no ar, confere a versão e abre a tela no navegador
  local r=0
  ligar || return 1
  conferir "/api/status traz ${DADOS#"$CASA"/}" grep -q -- "${DADOS#"$CASA"/}" "$T/status.json" || r=1
  conferir "a tela do app abre (HTTP 200)" test "$(cat "$T/pagina")" = 200 || r=1
  clone_em "$SHA" || r=1
  [ "$SO" = mac ] || implantado_em "$SHA" || r=1
  navegar abrir "$URL" "$F/a-tela.png" || r=1
  desligar || r=1
  return $r
}

# ------------------------------------------------------------------ c) produto com 10 critérios
passo_c_criar() {
  local r=0
  ligar || return 1
  navegar criar "$URL" "$F/c-criar.png" || r=1
  desligar || r=1
  return $r
}

passo_c_ler() { # o app sobe de novo: os 10 têm de voltar do banco
  local r=0
  ligar || return 1
  navegar ler "$URL" "$F/c-ler.png" || r=1
  desligar || r=1
  return $r
}

# ------------------------------------------------------------------ backup e restauração (passo 7)
passo_p7_backup() {
  abrir p7 && rodar p7 "$D/p7-backup.$X" 180 || return 1
  conferir "Backup criado:" na_tela p7 'Backup criado:' || return 1
  ls -l "$CASA/backups-sift"
}

passo_p7_restaurar() {
  local nome
  nome=$(ls -t "$CASA"/backups-sift/sift-backup-*.tar.gz | head -n1)
  nome=${nome##*/}
  [ -n "$nome" ] || {
    echo "FALHOU: não há backup para restaurar"
    return 1
  }
  echo "nome do arquivo posto no bloco: $nome"
  sed "s/NOME-DO-ARQUIVO\.tar\.gz/$nome/" "$B/$D/p7-restaurar.$X" >"$B/$D/p7-restaurar-com-nome.$X"
  rodar p7 "$D/p7-restaurar-com-nome.$X" 180
  conferir "Restaurado em:" na_tela p7 'Restaurado em:'
}

passo_p7_apagar() {
  rodar p7 "$D/p7-apagar.$X" 60 || return 1
  conferir "pasta do teste apagada" test -z "$(ls -d "$CASA"/ensaio-restauracao.* 2>/dev/null)"
}

# ------------------------------------------------------------------ b) atualização de um banco antigo
passo_b_antigo_baixar() { baixar "antigo/$D/p2-baixar.$X" "$ANTIGO"; }

passo_b_antigo_instalar() {
  if [ "$SO" = mac ]; then
    instalar_mac "$ANTIGO"
  else
    tag_no_clone v0.1.0 "$ANTIGO" && abrir p4 && perguntar p4 'cd ~/Sift' &&
      rodar p4 linux/p4-preparar.sh 120 && instalar_linux "$ANTIGO"
  fi
}

passo_b_gerar() { # análises criadas pelo código da versão anterior, com o app parado
  local codigo=$RAIZ/atual
  [ "$SO" = mac ] && codigo=$CASA/Sift
  if como_usuario "$codigo/.venv/bin/python" "$H/gerar.py" "$codigo" "$DADOS" "$CASA/trabalho-ensaio"; then
    echo "banco antigo: feito nesta máquina, com o código da versão anterior" | tee -a "$T/notas.txt"
    return 0
  fi
  echo "::warning::gerar o banco nesta máquina falhou; vai o banco feito no Linux"
  [ -d "$DADOS" ] && mv "$DADOS" "$DADOS.falhou"
  mkdir -p "$DADOS" && tar -xzf "$GITHUB_WORKSPACE/ensaio-pacote/saida-antiga-linux.tar.gz" -C "$DADOS" || return 1
  chmod 700 "$DADOS"
  [ "$SO" = mac ] || chown -R ensaio:ensaio "$DADOS"
  echo "banco antigo: FEITO NO LINUX (gerar nesta máquina falhou)" | tee -a "$T/notas.txt"
}

passo_b_antigo_ler() { # na versão anterior: o que a pessoa vê antes de atualizar
  local r=0
  ligar || return 1
  retrato coletar "$URL" "$T/antes.json" "$T/empresa.txt" || r=1
  navegar aviso "$URL" "$T/empresa.txt" "$F/b-antes.png" sem-aviso || r=1
  desligar || r=1
  banco "$DADOS" antes || r=1
  return $r
}

passo_b_backup_antes() { # Mac: no modo A, o backup antes de atualizar é à mão
  abrir p7 && rodar p7 mac/p7-backup.zsh 180 || return 1
  conferir "Backup criado:" na_tela p7 'Backup criado:'
}

passo_b_atualizar() {
  local r=0 ini
  como_usuario git -C "$CASA/Sift" cat-file -e "$SHA^{commit}" 2>/dev/null ||
    como_usuario git -C "$CASA/Sift" fetch origin "$SHA" || return 1
  tag_no_clone v0.2.0 "$SHA" || return 1
  perguntar p4 'cd ~/Sift'
  ini=$SECONDS
  if [ "$SO" = mac ]; then
    servir p4 mac/atualizar.zsh 900 || return 1
    duracao "atualização no Mac (git checkout + ./subir.sh, até o app responder)" $((SECONDS - ini))
    conferir "a tela do app abre (HTTP 200)" test "$(cat "$T/pagina")" = 200 || r=1
    parar p4 || r=1
    conferir "clone na v0.2.0" test "$(como_usuario git -C "$CASA/Sift" describe --tags)" = v0.2.0 || r=1
  else
    rodar p4 linux/atualizar.sh 960
    duracao "atualização no Linux (implantar.sh v0.2.0)" $((SECONDS - ini))
    conferir "Implantada v0.2.0 (anterior: v0.1.0)" na_tela p4 'Implantada v0\.2\.0 \(anterior: v0\.1\.0\)' || r=1
  fi
  return $r
}

passo_b_abrir() { # versão nova sobre o banco antigo
  local r=0
  ligar || return 1
  if [ "$SO" = mac ]; then
    clone_em "$SHA" || r=1
  else
    atual_e v0.2.0 || r=1
    implantado_em "$SHA" || r=1
  fi
  retrato coletar "$URL" "$T/depois.json" && retrato comparar "$T/antes.json" "$T/depois.json" || r=1
  navegar aviso "$URL" "$T/empresa.txt" "$F/b-depois.png" || r=1
  desligar || r=1
  return $r
}

passo_b_banco() { banco "$DADOS"; }
passo_b_backup() { passo_p7_backup; }
passo_b_restaurar() { passo_p7_restaurar; }

passo_b_restaurado() { # abre a cópia restaurada e lê a mesma análise
  local r=0
  servir p7 "$D/restaurado-abrir.$X" 300 || return 1
  conferir "o app abriu a cópia restaurada" grep -q 'ensaio-restauracao' "$T/status.json" || r=1
  retrato coletar "$URL" "$T/restaurado.json" && retrato comparar "$T/depois.json" "$T/restaurado.json" || r=1
  navegar aviso "$URL" "$T/empresa.txt" "$F/b-restaurado.png" || r=1
  parar p7 || r=1
  return $r
}

passo_b_apagar() { passo_p7_apagar; }

# ------------------------------------------------------------------ volta de versão (só Linux)
passo_v_recusa() { # a versão antiga não pode abrir o banco já migrado
  local antes fim
  abrir p9 || return 1
  antes=$(marcas p9)
  anunciar linux/antiga-recusa.sh
  colar p9 "$B/linux/antiga-recusa.sh"
  fim=$((SECONDS + 240))
  while [ "$(marcas p9)" -le "$antes" ]; do
    if curl -fsS --max-time 3 "$URL/api/status" >"$T/status.json" 2>/dev/null; then
      mostrar p9
      echo "FALHOU: a versão antiga abriu o banco migrado: $(cat "$T/status.json")"
      parar p9
      return 1
    fi
    if [ $SECONDS -ge $fim ]; then
      mostrar p9
      echo "FALHOU: não recusou nem abriu em 240 s"
      return 1
    fi
    sleep 2
  done
  sleep 1
  mostrar p9
  conferir "o comando saiu com erro" test "$(tail -n1 "$T/marcas/p9")" != 0 &&
    conferir "a recusa fala do banco mais novo" na_tela p9 'mais nova do Sift|0022'
}

passo_v_verificar() { # runbook "Voltar de versão": com o app no ar, só conferir
  local r=0
  ligar || return 1
  rodar p9 linux/reversao-verificar.sh 120 || r=1
  conferir "Reversão possível: v0.2.0 -> v0.1.0" na_tela p9 'Reversão possível: v0\.2\.0 -> v0\.1\.0' || r=1
  desligar || r=1
  return $r
}

passo_v_reverter() {
  local r=0 ini=$SECONDS
  rodar p9 linux/reverter.sh 300 || r=1
  duracao "reversão no Linux (reverter.sh)" $((SECONDS - ini))
  conferir "Restaurado em:" na_tela p9 'Restaurado em:' || r=1
  conferir "Revertido: v0.2.0 -> v0.1.0" na_tela p9 'Revertido: v0\.2\.0 -> v0\.1\.0' || r=1
  return $r
}

passo_v_abrir() { # versão anterior de volta, com a mesma análise
  local r=0
  ligar || return 1
  atual_e v0.1.0 || r=1
  implantado_em "$ANTIGO" || r=1
  retrato coletar "$URL" "$T/revertido.json" && retrato comparar "$T/antes.json" "$T/revertido.json" || r=1
  navegar aviso "$URL" "$T/empresa.txt" "$F/v-revertido.png" sem-aviso || r=1
  desligar || r=1
  banco "$DADOS" antes || r=1
  return $r
}

"passo_$1"
