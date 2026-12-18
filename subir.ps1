<#
.SYNOPSIS
  Sobe o Sift completo (API + front) em http://127.0.0.1:8000.

.DESCRIPTION
  1. Sincroniza .venv com uv.lock ou, sem uv, instala o pacote por pip.
  2. Instala o navegador do Crawl4AI (uma vez).
  3. Cria .env a partir de .env.example, se faltar.
  4. Instala as dependências do front e compila web/dist.
  5. Inicia o Sift (`sift web`, também disponível como `raio-x web`) e abre o navegador.

.EXAMPLE
  .\subir.ps1
  .\subir.ps1 -Porta 8080 -Saida saida
  .\subir.ps1 -Dev          # API + Vite com recarga automática (http://localhost:5173)
  .\subir.ps1 -Rapido       # pula instalação e build (já feitos antes)
#>
param(
  [int]$Porta = 8000,
  [string]$Saida = "saida",
  [switch]$Dev,
  [switch]$Rapido,
  [switch]$SemNavegador
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Passo($texto) { Write-Host "`n==> $texto" -ForegroundColor Magenta }
function Falhar($texto) { Write-Host "ERRO: $texto" -ForegroundColor Red; exit 1 }

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not $Rapido) {
  Passo "Conferindo Python e Node"
  if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Falhar "Node.js 26.x (npm) não encontrado no PATH." }

  if (Get-Command uv -ErrorAction SilentlyContinue) {
    Passo "Sincronizando o ambiente Python com uv.lock"
    & uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra crawl
    if ($LASTEXITCODE -ne 0) { Falhar "uv sync falhou" }
  } else {
    $pyBase = (Get-Command python -ErrorAction SilentlyContinue)
    if (-not $pyBase) { Falhar "Python 3.12+ não encontrado no PATH." }
    $versao = & python -c "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"
    if ([version]$versao -lt [version]"3.12") { Falhar "Python $versao encontrado; é preciso 3.12 ou superior." }

    if (-not (Test-Path $py)) {
      Passo "Criando ambiente virtual .venv"
      & python -m venv .venv
      if ($LASTEXITCODE -ne 0) { Falhar "não foi possível criar .venv" }
    }

    Passo "Instalando o pacote sift (web, crawl, dev)"
    & $py -m pip install --quiet --upgrade pip
    & $py -m pip install --quiet -e ".[web,crawl,dev]"
    if ($LASTEXITCODE -ne 0) { Falhar "pip install falhou" }
  }

  $marcaCrawl = Join-Path $PSScriptRoot ".venv\.crawl4ai-ok"
  if (-not (Test-Path $marcaCrawl)) {
    Passo "Instalando o navegador do Crawl4AI (só na primeira vez)"
    & (Join-Path $PSScriptRoot ".venv\Scripts\crawl4ai-setup.exe")
    if ($LASTEXITCODE -eq 0) { New-Item -ItemType File $marcaCrawl | Out-Null }
    else { Write-Host "Aviso: crawl4ai-setup falhou; a consulta ao vivo pode não funcionar." -ForegroundColor Yellow }
  }

  if (-not (Test-Path ".env")) {
    Passo "Criando .env a partir de .env.example"
    Copy-Item ".env.example" ".env"
  }

  Passo "Instalando dependências do front"
  Push-Location web
  if (Test-Path "package-lock.json") { & npm ci --no-audit --no-fund } else { & npm install --no-audit --no-fund }
  if ($LASTEXITCODE -ne 0) { Pop-Location; Falhar "npm install falhou" }
  if (-not $Dev) {
    Passo "Compilando o front (web/dist)"
    & npm run build
    if ($LASTEXITCODE -ne 0) { Pop-Location; Falhar "build do front falhou" }
  }
  Pop-Location
}

if (-not (Test-Path $py)) { Falhar ".venv não existe. Rode sem -Rapido na primeira vez." }

# A mesma checagem da API usa o provedor ativo e lê ambiente e .env.
$iaPronta = & $py -c "import sys; from raio_x.provedores_ia import ConfigIA; print(int(ConfigIA(sys.argv[1]).status_ia()['configurado']))" $Saida
if ($iaPronta -ne "1") {
  Write-Host "`nAviso: provedor de IA ativo não confirmado. Veja /api/config/ia e confira ANTHROPIC_API_KEY, OPENAI_API_KEY ou OPENROUTER_API_KEY. SIFT_ALLOW_LOCAL_CLI=1 é só para uso pessoal local (ADR 0004). Sem provedor pronto, a coleta funciona e a verificação fica pendente." -ForegroundColor Yellow
}

if ($Dev) {
  Passo "Modo desenvolvimento: API em :$Porta e Vite em :5173"
  $api = Start-Process -PassThru -NoNewWindow -FilePath $py -ArgumentList @("-m", "raio_x", "web", "--saida", $Saida, "--porta", "$Porta")
  try {
    if (-not $SemNavegador) { Start-Process "http://localhost:5173" }
    Push-Location web; & npm run dev; Pop-Location
  } finally {
    if ($api -and -not $api.HasExited) { Stop-Process -Id $api.Id -Force }
  }
  exit 0
}

Passo "Sift em http://127.0.0.1:$Porta  (Ctrl+C para parar)"
if (-not $SemNavegador) {
  Start-Job -ScriptBlock { param($u) Start-Sleep 2; Start-Process $u } -ArgumentList "http://127.0.0.1:$Porta" | Out-Null
}
& $py -m raio_x web --saida $Saida --porta $Porta
