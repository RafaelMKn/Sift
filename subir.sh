#!/usr/bin/env bash
# Sobe o Sift completo (API + front) em http://127.0.0.1:8000.
#   ./subir.sh                     instala, compila e sobe
#   ./subir.sh --dev               API + Vite com recarga automática (http://localhost:5173)
#   ./subir.sh --rapido            pula instalação e build
#   PORTA=8080 SAIDA=saida ./subir.sh
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .githooks/pre-push ] && git rev-parse --is-inside-work-tree >/dev/null 2>&1 &&
   [ "$(git config --get core.hooksPath)" != .githooks ]; then
  git config core.hooksPath .githooks
fi

PORTA="${PORTA:-8000}"
SAIDA="${SAIDA:-saida}"
DEV=0; RAPIDO=0
for a in "$@"; do
  case "$a" in
    --dev) DEV=1 ;;
    --rapido) RAPIDO=1 ;;
    *) echo "opção desconhecida: $a" >&2; exit 2 ;;
  esac
done

passo() { printf '\n\033[35m==> %s\033[0m\n' "$1"; }
falhar() { printf '\033[31mERRO: %s\033[0m\n' "$1" >&2; exit 1; }

if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=.venv/Scripts/python.exe; fi

if [ "$RAPIDO" = 0 ]; then
  passo "Conferindo Python e Node"
  command -v npm >/dev/null || falhar "Node.js 26.x (npm) não encontrado."

  if command -v uv >/dev/null; then
    passo "Sincronizando o ambiente Python com uv.lock"
    uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra crawl
  else
    PYBASE="$(command -v python3 || command -v python || true)"
    [ -n "$PYBASE" ] || falhar "Python 3.12+ não encontrado."
    "$PYBASE" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || falhar "é preciso Python 3.12 ou superior."

    if [ ! -d .venv ]; then passo "Criando ambiente virtual .venv"; "$PYBASE" -m venv .venv; fi
    if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=.venv/Scripts/python.exe; fi

    passo "Instalando o pacote sift (web, crawl, dev)"
    "$PY" -m pip install --quiet --upgrade pip
    "$PY" -m pip install --quiet -e ".[web,crawl,dev]"
  fi
  if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=.venv/Scripts/python.exe; fi

  if [ ! -f .venv/.crawl4ai-ok ]; then
    passo "Instalando o navegador do Crawl4AI (só na primeira vez)"
    if "$(dirname "$PY")/crawl4ai-setup"; then touch .venv/.crawl4ai-ok
    else echo "Aviso: crawl4ai-setup falhou; a consulta ao vivo pode não funcionar." >&2; fi
  fi

  [ -f .env ] || { passo "Criando .env a partir de .env.example"; cp .env.example .env; }

  passo "Instalando dependências do front"
  (cd web && if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi)
  if [ "$DEV" = 0 ]; then passo "Compilando o front (web/dist)"; (cd web && npm run build); fi
fi

[ -x "$PY" ] || falhar ".venv não existe. Rode sem --rapido na primeira vez."
# A mesma checagem da API usa o provedor ativo e lê ambiente e .env.
if ! "$PY" -c 'import sys; from raio_x.provedores_ia import ConfigIA; sys.exit(not ConfigIA(sys.argv[1]).status_ia()["configurado"])' "$SAIDA"; then
  printf '\n\033[33mAviso: provedor de IA ativo não confirmado. Veja /api/config/ia e confira ANTHROPIC_API_KEY, OPENAI_API_KEY ou OPENROUTER_API_KEY. SIFT_ALLOW_LOCAL_CLI=1 é só para uso pessoal local (ADR 0004). Sem provedor pronto, a coleta funciona e a verificação fica pendente.\033[0m\n' >&2
fi

if [ "$DEV" = 1 ]; then
  passo "Modo desenvolvimento: API em :$PORTA e Vite em :5173"
  "$PY" -m raio_x web --saida "$SAIDA" --porta "$PORTA" &
  API_PID=$!
  trap 'kill $API_PID 2>/dev/null || true' EXIT
  (cd web && npm run dev)
  exit 0
fi

passo "Sift em http://127.0.0.1:$PORTA  (Ctrl+C para parar)"
exec "$PY" -m raio_x web --saida "$SAIDA" --porta "$PORTA"
