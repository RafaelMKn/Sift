#!/usr/bin/env bash
# Atualiza o staging local para um ref: tag SemVer, branch (main) ou commit do repositório.
#   scripts/staging-atualizar.sh <ref>
# Para o serviço, implanta com scripts/implantar.sh (backup, smoke E2E, troca atômica de 'atual'),
# sobe de novo e roda um lote sintético ponta a ponta. Manual: não há cron nem timer.
# Se o ref não for uma tag SemVer, cria uma tag SÓ LOCAL (v0.0.0-stg.<commit>) num espelho em
# <raiz>/fonte.git; nada é enviado ao GitHub e nenhuma release é criada.
# Regra de falha: qualquer falha deixa o serviço que estava no ar respondendo.
#   - antes de parar o serviço (ref, origem, variável recusados; busca do ref): nada é tocado;
#   - implantação falhou (preparo, backup, smoke): 'atual' não muda e a versão antiga volta a subir;
#   - versão nova implantada, mas não subiu ou não passou no lote: volta sozinho para a anterior;
#   - erro, Ctrl-C ou kill DEPOIS da troca de 'atual' e antes do fim do lote: mesmo caminho da linha
#     anterior (staging.sh reverter). Se a reversão for recusada, o serviço não fica parado: sobe o
#     'atual' que houver, avisando que ele não foi validado.
# A implantação roda com ambiente mínimo (env -i): o ambiente do operador não chega ao preparo.
# Variáveis: SIFT_LOCAL_ROOT, SAIDA e PORTA, como em staging.sh, mais
#   SIFT_STAGING_FONTE  repositório de onde buscar o ref (padrão: o deste script; pode ser URL).
#                       A origem nunca é impressa nem gravada como foi digitada: o terminal e
#                       logs/atualizacoes.log só recebem um identificador público (esquema e host de
#                       uma URL; 'repositório local' para um caminho). Usuário, senha, caminho,
#                       parâmetros de consulta e a saída do git não aparecem em lugar nenhum.
#                       Forma inválida (começa com '-', espaço ou controle, 'transporte::') é recusada.
#   PREPARAR_CMD, SMOKE_CMD, WEB_DIST_TAR  repassadas ao implantar.sh
#   STAGING_DEPLOY_ENV  nomes extras a repassar à implantação, separados por vírgula ou espaço. Lido
#                       em tokens literais (sem curinga nem expansão). Cada item precisa ser um nome
#                       de variável; item malformado é recusado SEM mostrar o conteúdo. Só passam
#                       nomes da lista permitida (UV_*, npm_config_*, PIP_*, ...); nome de IA,
#                       provedor, segredo ou configuração é recusado, antes de tocar no serviço.
# Valores repassados à implantação são validados antes de qualquer efeito: proxy só aceita
# [esquema://]host[:porta] (sem usuário, senha, caminho nem consulta); qualquer outro valor que seja URL
# não pode ter usuário, senha, consulta nem fragmento. Valor recusado nunca é impresso.
# Volta atrás com scripts/staging.sh reverter.
set -euo pipefail

falhar() { printf 'ERRO: %s\n' "$1" >&2; exit 1; }
passo() { printf '==> %s\n' "$1"; }
(( $# == 1 )) || { printf 'Uso: %s <ref>\n' "$0" >&2; exit 2; }
ref=$1
[[ $ref =~ ^[A-Za-z0-9._/-]+$ && $ref != -* ]] ||
  falhar "ref inválido (use tag SemVer, branch ou commit: letras, dígitos e . _ / -); o conteúdo não é repetido."

# Ambiente da implantação: só o necessário. Chaves, tokens e .env do operador não passam.
repassar=(PATH HOME LC_ALL TERM TMPDIR XDG_CACHE_HOME XDG_DATA_HOME XDG_CONFIG_HOME
  UV_CACHE_DIR UV_PYTHON_INSTALL_DIR npm_config_cache NPM_CONFIG_CACHE
  http_proxy https_proxy no_proxy HTTP_PROXY HTTPS_PROXY NO_PROXY SSL_CERT_FILE SSL_CERT_DIR
  SIFT_LOCAL_ROOT SAIDA PORTA SIFT_PY PREPARAR_CMD SMOKE_CMD WEB_DIST_TAR
  SIFT_SMOKE_ESPERA_S)
# STAGING_DEPLOY_ENV: bloqueio por padrão. Nome reservado (IA, provedor, segredo, interpretador,
# carregador, git, configuração do Sift ou já fixado abaixo) é recusado; os demais só passam se
# estiverem na lista permitida. Nada é ignorado em silêncio: o script para antes de tocar em algo.
reservado='^(OPENAI|ANTHROPIC|OPENROUTER|CLAUDE|AZURE|GEMINI|GOOGLE|VERTEX|MISTRAL|GROQ|OLLAMA'
reservado+='|LITELLM|COHERE|DEEPSEEK|XAI|TOGETHER|FIREWORKS|PERPLEXITY|HF|HUGGINGFACE|BEDROCK|AWS'
reservado+='|CRAWL4AI|SIFT|RAIO_X|LD|DYLD|GIT|BASH|NODE|NPM_CONFIG_USERCONFIG|LC|LANG)(_|$)'
reservado+='|KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH|_BASE_URL$|_API_BASE$|_API_URL$|_ENDPOINT$'
reservado+='|^PYTHON|_MODEL$|_PROVIDER$|^DATABASE_URL$|^ENV$|^IFS$|^SHELLOPTS$|^CDPATH$|^PS4$'
permitido='^(UV_[A-Z0-9_]+|npm_config_[a-z0-9_]+|NPM_CONFIG_[A-Z0-9_]+|PIP_[A-Z0-9_]+'
permitido+='|TZ|CI|NO_COLOR|FORCE_COLOR|PLAYWRIGHT_BROWSERS_PATH)$'
# 1) Lê a lista em tokens LITERAIS: 'read' não expande curingas nem executa nada, e 'set -f' garante
#    que nenhum outro ponto do bloco expanda. Separadores: vírgula e espaço. Quebra de linha ou tab
#    ficam dentro do token e são recusados na checagem de forma. O estado do noglob é restaurado.
noglob_ligado=0; [[ $- == *f* ]] && noglob_ligado=1
set -f
extras=()
IFS=', ' read -r -d '' -a extras < <(printf '%s' "${STAGING_DEPLOY_ENV:-}") || true
# 2) Forma primeiro, com mensagem genérica: o conteúdo do item (que pode ser 'NOME=valor') nunca é
#    impresso. Só depois das formas valem as regras abaixo, que já citam um nome validado.
posicao=0
for extra in "${extras[@]}"; do
  posicao=$((posicao + 1))
  [[ $extra =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] \
    || falhar "STAGING_DEPLOY_ENV: item inválido na posição $posicao; use só nomes de variáveis. O serviço não foi tocado."
done
for extra in "${extras[@]}"; do
  for fixo in "${repassar[@]}"; do
    [[ $extra != "$fixo" ]] || falhar "STAGING_DEPLOY_ENV: '$extra' já é repassada; tire da lista. O serviço não foi tocado."
  done
  [[ ! ${extra^^} =~ $reservado ]] \
    || falhar "STAGING_DEPLOY_ENV: '$extra' é reservada (IA, provedor, segredo ou configuração); a IA do staging é só simulada. O serviço não foi tocado."
  [[ $extra =~ $permitido ]] \
    || falhar "STAGING_DEPLOY_ENV: '$extra' está fora da lista permitida (UV_*, npm_config_*, NPM_CONFIG_*, PIP_*, TZ, CI, NO_COLOR, FORCE_COLOR, PLAYWRIGHT_BROWSERS_PATH). O serviço não foi tocado."
  repassar+=("$extra")
done
(( noglob_ligado )) || set +f

# Valores que vão para a implantação: conferidos ANTES de qualquer efeito, sem nunca mostrar o valor
# (o tipo de erro e o nome da variável bastam). Credencial costuma vir em proxy, índice de pacotes ou
# registro: 'usuario:senha@host', '?token=...' ou '#...'. O script não vê segredo no caminho de uma URL.
re_host='([A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])(:[0-9]+)?'
re_esquema='[A-Za-z][A-Za-z0-9+.-]*'
re_proxy="^(${re_esquema}://)?${re_host}/?\$"
re_url="^${re_esquema}://${re_host}(/[A-Za-z0-9._~%+/-]*)?\$"
re_no_proxy='^[][A-Za-z0-9._*:/, -]*$'
valor_aceito() {
  local nome=${1,,} valor=$2
  case $nome in
    preparar_cmd | smoke_cmd) return 0 ;; # comandos do operador, não endereços; o script não os imprime
    no_proxy | *_no_proxy) [[ $valor =~ $re_no_proxy ]] ;;
    *proxy*) [[ -z $valor || $valor =~ $re_proxy ]] ;;
    *) [[ $valor != *://* || $valor =~ $re_url ]] ;;
  esac
}
for nome in "${repassar[@]}"; do
  [[ -n ${!nome+x} ]] || continue
  valor_aceito "$nome" "${!nome}" ||
    falhar "variável '$nome': valor recusado (URL com usuário, senha, consulta ou fragmento, ou proxy fora de [esquema://]host[:porta]); o valor não é mostrado. O serviço não foi tocado."
done

# A mesma faixa do implantar.sh, conferida aqui para a recusa não chegar a parar o serviço.
if [[ -n ${SIFT_SMOKE_ESPERA_S+x} ]]; then
  [[ $SIFT_SMOKE_ESPERA_S =~ ^[0-9]{1,4}$ ]] &&
    (( 10#$SIFT_SMOKE_ESPERA_S >= 1 && 10#$SIFT_SMOKE_ESPERA_S <= 3600 )) ||
    falhar "SIFT_SMOKE_ESPERA_S inválida (use um número inteiro de segundos, de 1 a 3600). O serviço não foi tocado."
fi

aqui=$(cd -- "$(dirname -- "$0")" && pwd)
fonte=${SIFT_STAGING_FONTE:-$(cd -- "$aqui/.." && pwd)}
# Origem: só um identificador público vai ao terminal e ao log (nunca o valor digitado).
remota=0
[[ $fonte == *://* || $fonte =~ ^[^/]*: ]] && remota=1
if [[ $fonte == -* || $fonte =~ [[:cntrl:]] || $fonte =~ ^[A-Za-z0-9+.-]+:: ]] ||
  { (( remota )) && [[ $fonte =~ [[:space:]] ]]; }; then
  falhar "SIFT_STAGING_FONTE: origem recusada (forma inválida: começa com '-', tem espaço ou caractere de controle, ou usa 'transporte::'); o valor não é mostrado. O serviço não foi tocado."
fi
origem='repositório local'
if [[ $fonte == *://* ]]; then
  esquema=${fonte%%://*}
  autoridade=${fonte#*://}
  autoridade=${autoridade%%[/?#]*}
  host=${autoridade##*@}
  if [[ $esquema == file ]]; then
    :
  elif [[ $esquema =~ ^${re_esquema}$ && $host =~ ^${re_host}$ ]]; then
    origem=$esquema://$host
  else
    origem='origem remota'
  fi
elif (( remota )); then
  host=${fonte%%:*}
  host=${host##*@}
  if [[ $host =~ ^${re_host}$ ]]; then origem=ssh://$host; else origem='origem remota'; fi
fi
raiz=${SIFT_LOCAL_ROOT:-$HOME/.local/share/sift-staging}
mkdir -p -- "$raiz"
raiz=$(cd -- "$raiz" && pwd)
export SIFT_LOCAL_ROOT=$raiz SAIDA=${SAIDA:-$raiz/saida} PORTA=${PORTA:-18761}
espelho=$raiz/fonte.git
semver='^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$'

[[ -d $espelho ]] || git init --quiet --bare "$espelho"
passo "Buscando $ref em $origem"
# O Git não grava a origem em disco: --no-write-fetch-head impede o FETCH_HEAD (que guardaria a origem
# como digitada), e o commit buscado vem numa ref local temporária, que só tem o SHA e é apagada na
# saída, qualquer que seja ela. Não há janela em que a origem fique no espelho.
busca_tmp=refs/staging-busca/atual
limpar_busca() { git -C "$espelho" update-ref -d "$busca_tmp" >/dev/null 2>&1 || true; }
trap limpar_busca EXIT
if [[ $ref =~ $semver ]]; then
  alvo_busca=+refs/tags/$ref:refs/tags/$ref
else
  alvo_busca=+$ref:$busca_tmp
fi
# A saída do git repete a URL (com usuário, senha e consulta): é descartada, não filtrada.
if ! git -C "$espelho" fetch --quiet --no-tags --no-write-fetch-head -- "$fonte" "$alvo_busca" >/dev/null 2>&1; then
  falhar "não consegui buscar '$ref' em $origem; o serviço não foi tocado. A saída do git não é mostrada porque repete a origem."
fi
if [[ $ref =~ $semver ]]; then
  tag=$ref
else
  commit=$(git -C "$espelho" rev-parse --verify "$busca_tmp^{commit}")
  tag=v0.0.0-stg.${commit:0:12}
  git -C "$espelho" tag -f "$tag" "$commit" >/dev/null
  limpar_busca
fi
commit=$(git -C "$espelho" rev-parse "refs/tags/$tag^{commit}")
mkdir -p -- "$raiz/logs"
printf '[%s] atualizar ref=%s tag=%s commit=%s fonte=%s\n' "$(date -u +%FT%TZ)" "$ref" "$tag" "$commit" "$origem" >>"$raiz/logs/atualizacoes.log"
if [[ -d $raiz/$tag ]]; then
  printf 'Nada a fazer: %s (%s) já está implantada em %s.\n' "$tag" "${commit:0:12}" "$raiz"
  exit 0
fi

ambiente_implantacao=()
for nome in "${repassar[@]}"; do
  [[ -n ${!nome+x} ]] && ambiente_implantacao+=("$nome=${!nome}")
done
# Valores fixos por último: em 'env -i', a última atribuição vence. A IA do staging é só simulada.
ambiente_implantacao+=(LANG=C.UTF-8 PYTHON_DOTENV_DISABLED=1 SIFT_ALLOW_LOCAL_CLI=0
  OPENAI_API_KEY=ficticia-staging "SIFT_REPO=$espelho")

estava_no_ar=0
if bash "$aqui/staging.sh" status >/dev/null 2>&1; then estava_no_ar=1; fi
parado=0
# A versão ativa antes de tudo: comparar com o 'atual' de agora diz se a troca já aconteceu, em
# qualquer ponto da interrupção. A pasta dela fica intacta até o fim do lote (nada a apaga).
atual_antes=$(readlink -- "$raiz/atual" 2>/dev/null || true)

# Caminho único de recuperação depois da troca de 'atual' (reprovação no lote ou interrupção):
# staging.sh reverter confere tudo com o serviço no ar, restaura o backup e sobe a versão anterior.
# Reversão recusada não deixa o serviço parado: sobe o que 'atual' apontar, avisando que não foi validado.
voltar_para_anterior() {
  if bash "$aqui/staging.sh" reverter >&2; then return 0; fi
  printf 'ERRO: não consegui voltar para a versão anterior; a versão em "atual" não foi validada. Confira scripts/staging.sh status.\n' >&2
  if ! bash "$aqui/staging.sh" status >/dev/null 2>&1; then
    printf 'Religando a versão atual para não deixar o serviço parado.\n' >&2
    bash "$aqui/staging.sh" subir >&2 || printf 'ERRO: o serviço não voltou a subir; veja %s/logs/staging.log.\n' "$raiz" >&2
  fi
  return 1
}

# Qualquer saída antes do fim (erro, Ctrl-C, kill) devolve o serviço à versão que estava no ar:
# antes da troca de 'atual', basta subir de novo; depois da troca, é preciso reverter.
encerrar() {
  local codigo=$?
  trap - EXIT
  limpar_busca
  if (( parado && estava_no_ar )); then
    if [[ $(readlink -- "$raiz/atual" 2>/dev/null || true) != "$atual_antes" ]]; then
      printf 'Atualização interrompida depois de trocar "atual"; voltando para a versão anterior.\n' >&2
      voltar_para_anterior || true
    else
      printf 'Atualização não concluída; religando a versão que estava no ar.\n' >&2
      bash "$aqui/staging.sh" subir >&2 || printf 'ERRO: a versão anterior não voltou a subir; veja %s/logs/staging.log.\n' "$raiz" >&2
    fi
  fi
  exit "$codigo"
}
trap encerrar EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

passo "Parando o serviço (o backup de saida/ exige o app fechado)"
parado=1
bash "$aqui/staging.sh" parar

passo "Implantando $tag (${commit:0:12})"
if ! env -i "${ambiente_implantacao[@]}" nice -n 19 ionice -c2 -n7 bash "$aqui/implantar.sh" "$tag"; then
  printf 'Implantação falhou; "atual" não mudou.\n' >&2
  exit 1
fi

# A árvore (hash do conteúdo) do commit implantado vai para /staging/versao: permite conferir, sem
# confiar no nome da tag, que o código servido é o do commit que se queria.
printf 'arvore=%s\n' "$(git -C "$espelho" rev-parse "refs/tags/$tag^{tree}")" >>"$raiz/$tag/.implantacao"

passo "Subindo a versão nova e rodando um lote sintético"
if ! bash "$aqui/staging.sh" subir || ! bash "$aqui/staging.sh" lote 1; then
  printf 'A versão %s foi implantada mas não passou na subida ou no lote.\n' "$tag" >&2
  parado=0
  if (( estava_no_ar )); then
    printf 'Voltando automaticamente para a versão anterior.\n' >&2
    voltar_para_anterior || true
  fi
  exit 1
fi
parado=0
printf 'Staging atualizado para %s (%s).\n' "$tag" "${commit:0:12}"
