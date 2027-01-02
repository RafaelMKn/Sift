# Ensaio no Windows: cada passo cola um bloco numa janela do Windows PowerShell que fica aberta entre os steps.
# Ambiente: E (esta pasta), ENSAIO_TMP, SHA (commit em teste), ANTIGO (versão anterior).
param([Parameter(Mandatory = $true)][string]$Passo)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding($false) } catch { }
$env:PYTHONUTF8 = '1'

$E = $env:E
$T = $env:ENSAIO_TMP
$SHA = $env:SHA
$ANTIGO = $env:ANTIGO
$F = "$T\fotos"
$H = "$T\ferramentas"
$URL = 'http://127.0.0.1:8000'
$CASA = Join-Path $env:USERPROFILE 'Usuário de Ensaio'
$REPO = "$CASA\Sift"
$DADOS = "$REPO\saida"
$TAR = "$env:SystemRoot\System32\tar.exe"
$script:falhas = 0

function Conferir([string]$d, $ok) { if ($ok) { Write-Host "OK: $d" } else { Write-Host "FALHOU: $d"; $script:falhas++ } }
function Janela([string]$n) { [int](Get-Content "$T\$n.pid") }

function Helper([string]$acao, [string]$n, [hashtable]$op) {
  foreach ($k in 'C_ARQ', 'C_PADRAO', 'C_URL', 'C_LIVRE', 'C_SEG') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
  foreach ($k in $op.Keys) { Set-Item "Env:C_$k" "$($op[$k])" }
  $env:C_ACAO = $acao
  $env:C_ALVO = Janela $n
  $env:C_ERRO = "$T\console.erro"
  Remove-Item $env:C_ERRO -ErrorAction SilentlyContinue
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$E\console.ps1" | Out-Host
  if ($LASTEXITCODE -ne 0) {
    if (Test-Path $env:C_ERRO) { Get-Content $env:C_ERRO | Out-Host }
    throw "console.ps1 ($acao) falhou (código $LASTEXITCODE)"
  }
}
function Esperar([string]$n, [hashtable]$op) {
  $op['ARQ'] = "$T\$n.tela"
  Helper 'esperar' $n $op
  [string](Get-Content "$T\$n.tela.res")
}
function Tela([string]$n) { (Get-Content "$T\$n.tela" -Encoding UTF8) -join "`n" }
function Mostrar([string]$n) {
  $l = @(Get-Content "$T\$n.tela" -Encoding UTF8)
  $ini = [int](Get-Content "$T\$n.lido")
  if ($l.Count -gt $ini) { $l[$ini..($l.Count - 1)] | ForEach-Object { Write-Host $_ } }
  Set-Content "$T\$n.lido" ([Math]::Max($l.Count - 1, 0))
}
function Digitar([string]$n, [string]$texto) {
  [IO.File]::WriteAllText("$T\digitar.txt", $texto, (New-Object Text.UTF8Encoding($false)))
  Helper 'digitar' $n @{ ARQ = "$T\digitar.txt" }
}
function Ler-Bloco([string]$nome) { ((Get-Content "$T\blocos\$nome" -Raw -Encoding UTF8) -replace "`r`n", "`n").TrimEnd("`n") }
function Colar([string]$n, [string]$nome, [string]$texto) {
  Write-Host "----- bloco $nome"
  Write-Host $texto
  Write-Host '----- tela'
  Digitar $n ($texto + "`n")
  Start-Sleep -Seconds 3
}

function Abrir([string]$n, [string]$politica = 'Restricted') {
  # ambiente de uma janela nova: PATH do registro, pasta de usuário do ensaio, sem as variáveis do CI
  $antes = @{}
  Get-ChildItem Env: | ForEach-Object { $antes[$_.Name] = $_.Value }
  # SetEnvironmentVariable apaga também a variável vazia, que o Remove-Item Env: do 5.1 recusa
  Get-ChildItem Env: | Where-Object { $_.Name -match '^(CI$|GITHUB_|RUNNER_|ACTIONS_|C_|ENSAIO_TMP$|E$|SHA$|ANTIGO$|PYTHONUTF8$|PLAYWRIGHT_|PSModulePath$|PSExecutionPolicyPreference$)' } | ForEach-Object { [Environment]::SetEnvironmentVariable($_.Name, $null) }
  $env:USERPROFILE = $CASA
  $env:HOMEDRIVE = Split-Path $CASA -Qualifier
  $env:HOMEPATH = Split-Path $CASA -NoQualifier
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
  $ini = @'
$Host.UI.RawUI.BufferSize = New-Object Management.Automation.Host.Size(200, 9000)
Add-Type -Namespace W -Name K -MemberDefinition '[DllImport("kernel32.dll")] public static extern bool SetConsoleCtrlHandler(System.IntPtr h, bool add);'
[void][W.K]::SetConsoleCtrlHandler([IntPtr]::Zero, $false)
if ($HOME -ne $env:USERPROFILE) { Set-Variable HOME $env:USERPROFILE -Force }
Set-Location $HOME
Clear-Host
'@
  $cod = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($ini))
  $p = Start-Process powershell.exe -ArgumentList "-NoLogo -NoProfile -NoExit -ExecutionPolicy $politica -EncodedCommand $cod" -PassThru
  foreach ($k in $antes.Keys) { [Environment]::SetEnvironmentVariable($k, $antes[$k]) }
  Set-Content "$T\$n.pid" $p.Id
  Set-Content "$T\$n.lido" 0
  Start-Sleep -Seconds 5
  $r = Esperar $n @{ LIVRE = 1; SEG = 60 }
  Write-Host "== janela nova: $n (Windows PowerShell, política $politica)"
  Mostrar $n
  if ($r -ne 'livre') { throw "a janela $n não abriu ($r)" }
}

function Esperar-Livre([string]$n, [string]$nome, [int]$seg) {
  $r = Esperar $n @{ LIVRE = 1; SEG = $seg }
  Mostrar $n
  if ($r -ne 'livre') { Conferir "o bloco $nome terminou em até $seg s" $false }
}
function Rodar([string]$n, [string]$nome, [int]$seg) {
  Colar $n $nome (Ler-Bloco $nome)
  Esperar-Livre $n $nome $seg
}
function Perguntar([string]$n, [string]$cmd) {
  Digitar $n ($cmd + "`n")
  Start-Sleep -Seconds 2
  [void](Esperar $n @{ LIVRE = 1; SEG = 60 })
  Mostrar $n
}
function Limpar-App {
  $velhos = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object { $_.CommandLine -like '*raio_x*' })
  if ($velhos.Count) { $velhos | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Write-Host '(app antigo encerrado pelo ensaio)'; Start-Sleep -Seconds 2 }
}
function Codigo-HTTP([string]$u) {
  try { (Invoke-WebRequest -UseBasicParsing $u -TimeoutSec 10).StatusCode }
  catch { if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 } }
}
function Script-Principal {
  $html = (Invoke-WebRequest -UseBasicParsing $URL -TimeoutSec 10).Content
  $m = [regex]::Match($html, 'src="(/[^"]+\.js)"')
  if (-not $m.Success) { Write-Host 'script principal da tela: não achado'; return 0 }
  $c = Codigo-HTTP ($URL + $m.Groups[1].Value)
  Write-Host "script principal da tela: $($m.Groups[1].Value) HTTP $c"
  return $c
}
function Conferir-Build([string]$n, [int]$vezes) {
  $t = Tela $n
  Conferir "npm run build terminou ($vezes nesta janela)" ([regex]::Matches($t, 'built in ').Count -ge $vezes)
  Conferir 'nenhum erro de TypeScript ou do Vite na tela' ($t -notmatch 'error TS\d+|error during build|Build failed|build do front falhou')
}
function Servir([string]$n, [string]$nome, [int]$seg) {
  Limpar-App
  Colar $n $nome (Ler-Bloco $nome)
  $r = Esperar $n @{ URL = "$URL/api/status"; LIVRE = 1; SEG = $seg }
  Mostrar $n
  if ($r -ne 'http') { Write-Host "o app não respondeu ($r)" }
  return ($r -eq 'http')
}
function Parar([string]$n) {
  Helper 'ctrlc' $n @{}
  $r = Esperar $n @{ LIVRE = 1; SEG = 40 }
  Mostrar $n
  Start-Sleep -Seconds 3
  $vivo = $true
  try { [void](Invoke-WebRequest -UseBasicParsing "$URL/api/status" -TimeoutSec 3) } catch { $vivo = $false }
  Conferir 'Ctrl+C devolveu o prompt e parou o app' (($r -eq 'livre') -and (-not $vivo))
  if ($vivo) {
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object { $_.CommandLine -like '*raio_x*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    Write-Host '(app encerrado pelo ensaio)'
    Start-Sleep -Seconds 2
  }
}
function Estado { (Invoke-WebRequest -UseBasicParsing "$URL/api/status" -TimeoutSec 10).Content }
function Subir-E-Parar([string]$n, [string]$nome, [int]$seg, [string]$trecho) {
  if (Servir $n $nome $seg) {
    $st = Estado
    Write-Host "/api/status: $st"
    $pg = Codigo-HTTP $URL
    Write-Host "página inicial: HTTP $pg"
    Conferir "/api/status traz $trecho" ($st -match $trecho)
    Conferir 'a tela do app abre (HTTP 200)' ($pg -eq 200)
    Conferir 'o script principal da tela abre (HTTP 200)' ((Script-Principal) -eq 200)
    Parar $n
  } else { Conferir "o app subiu com o bloco $nome" $false }
}

function Janela-Aberta([string]$n) { (Test-Path "$T\$n.pid") -and [bool](Get-Process -Id (Janela $n) -ErrorAction SilentlyContinue) }
# sobe o app com o comando de todo dia, numa janela só para isso
function Ligar {
  if (-not (Janela-Aberta 'app')) { Abrir 'app' }
  if (Servir 'app' 'windows\p4-diario.ps1' 300) { return $true }
  Conferir 'o app subiu com o comando de todo dia' $false
  return $false
}
function Desligar { Parar 'app' }

function Rodar-Programa([string]$exe, [object[]]$argumentos) {
  $antes = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  & $exe @argumentos | Out-Host
  $c = $LASTEXITCODE
  $ErrorActionPreference = $antes
  return ($c -eq 0)
}
function Navegar([string[]]$argumentos) {
  $env:PLAYWRIGHT_BROWSERS_PATH = "$T\navegadores"
  $ok = Rodar-Programa "$T\navegador\Scripts\python.exe" (@("$H\tela.py") + $argumentos)
  Remove-Item Env:PLAYWRIGHT_BROWSERS_PATH
  Conferir "navegador: $($argumentos[0])" $ok
}
function Retrato-Coletar([string]$saida) {
  $a = @("$H\analises.py", 'coletar', $URL, "$T\$saida")
  if ($saida -eq 'antes.json') { $a += "$T\empresa.txt" }
  Conferir "análises lidas pela API ($saida)" (Rodar-Programa 'python' $a)
}
function Retrato-Comparar([string]$a, [string]$b) { Conferir "mesma análise em $a e $b" (Rodar-Programa 'python' @("$H\analises.py", 'comparar', "$T\$a", "$T\$b")) }
function Banco([string]$pasta, [string]$quando = '') {
  $a = @("$H\conferir_banco.py", $pasta)
  if ($quando) { $a += $quando }
  Conferir 'banco íntegro e na migração esperada' (Rodar-Programa 'python' $a)
}
function Nota([string]$texto) { Write-Host $texto; Add-Content "$T\notas.txt" $texto -Encoding UTF8 }
function Clone-Em([string]$commit) { Conferir "git rev-parse HEAD = $commit" ((git -C $REPO rev-parse HEAD) -eq $commit) }

function Baixar([string]$bloco, [string]$commit) {
  Subir-E-Parar 'p2' $bloco 600 'Sift.{1,4}saida'
  Clone-Em $commit
  Conferir '.env criado' (Test-Path "$REPO\.env")
  Conferir-Build 'p2' 1
}
function Instalar([string]$commit) {
  git -C $REPO tag v0.1.0 $commit
  Write-Host "tag v0.1.0 criada só no clone desta máquina de teste, em $commit"
  Abrir 'p4'
  Perguntar 'p4' 'cd Sift'
  Subir-E-Parar 'p4' 'windows\p4-instalar-novo.ps1' 600 'Sift.{1,4}saida'
  Conferir 'clone na v0.1.0' ((git -C $REPO describe --tags) -eq 'v0.1.0')
  Clone-Em $commit
  Conferir-Build 'p4' 1
}
function P7-Backup {
  Abrir 'p7'
  Rodar 'p7' 'windows\p7-backup.ps1' 180
  Conferir 'Backup criado:' ((Tela 'p7') -match 'Backup criado:')
  Get-ChildItem "$CASA\backups-sift" | ForEach-Object { Write-Host "  $($_.Name)  $($_.Length) bytes" }
}
function P7-Restaurar {
  $nome = Get-ChildItem "$CASA\backups-sift" -Filter 'sift-backup-*.tar.gz' | Sort-Object LastWriteTime | Select-Object -Last 1 -ExpandProperty Name
  if (-not $nome) { Conferir 'há um backup para restaurar' $false; return }
  Write-Host "nome do arquivo posto no bloco: $nome"
  Colar 'p7' 'windows\p7-restaurar.ps1' ((Ler-Bloco 'windows\p7-restaurar.ps1').Replace('NOME-DO-ARQUIVO.tar.gz', $nome))
  Esperar-Livre 'p7' 'windows\p7-restaurar.ps1' 180
  Conferir 'Restaurado em:' ((Tela 'p7') -match 'Restaurado em:')
}
function P7-Apagar {
  Rodar 'p7' 'windows\p7-apagar.ps1' 60
  Conferir 'pasta do teste apagada' (@(Get-ChildItem $CASA -Filter 'ensaio-restauracao.*').Count -eq 0)
}

try {
  switch ($Passo) {
    'preparar' {
      New-Item -ItemType Directory -Force $CASA, $F, $H | Out-Null
      Copy-Item "$E\gerar.py", "$E\analises.py", "$E\conferir_banco.py", "$E\tela.py" $H
      Conferir 'blocos do guia preparados' (Rodar-Programa 'python' @("$E\blocos.py", "$E\blocos.txt", "$T\blocos", $SHA, $ANTIGO))
      Write-Host ([Environment]::OSVersion.VersionString)
      Write-Host "PowerShell $($PSVersionTable.PSVersion)"
      Write-Host "já na máquina: $(git --version); node $(node --version)"
      Write-Host "uv já na máquina: $([bool](Get-Command uv -ErrorAction SilentlyContinue))"
      Get-ExecutionPolicy -List | Out-Host
      Write-Host "pasta de usuário do ensaio: $CASA"
    }
    'prog_instalar' {
      Abrir 'prog'
      Rodar 'prog' 'windows\programas-1.ps1' 420
      Conferir 'uv instalado na pasta do usuário' (Test-Path "$CASA\.local\bin\uv.exe")
      Conferir 'Node 26.8.2 instalado pelo MSI' ((& "$env:ProgramFiles\nodejs\node.exe" --version) -eq 'v26.8.2')
    }
    'prog_versoes' {
      Stop-Process -Id (Janela 'prog') -Force -ErrorAction SilentlyContinue
      Abrir 'p2'
      Rodar 'p2' 'windows\programas-2.ps1' 120
      $t = Tela 'p2'
      Conferir 'Node 26.8.2 na janela nova' ($t -match '(?m)^v26\.8\.2')
      Conferir 'uv na janela nova' ($t -match '(?m)^uv \d')
      Conferir 'git na janela nova' ($t -match '(?m)^git version')
    }
    'navegador' {
      Conferir 'ambiente do navegador criado' (Rodar-Programa 'python' @('-m', 'venv', "$T\navegador"))
      Conferir 'playwright instalado' (Rodar-Programa "$T\navegador\Scripts\python.exe" @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', 'playwright==1.66.1'))
      $env:PLAYWRIGHT_BROWSERS_PATH = "$T\navegadores"
      Conferir 'navegador do ensaio pronto' (Rodar-Programa "$T\navegador\Scripts\python.exe" @('-m', 'playwright', 'install', '--only-shell', 'chromium'))
    }
    'p2_politica_force' {
      Rodar 'p2' 'windows\p2-politica-force.ps1' 60
      Perguntar 'p2' '"politica=" + (Get-ExecutionPolicy -Scope Process)'
      Conferir 'a janela passou a RemoteSigned' ((Tela 'p2') -match '(?m)^politica=RemoteSigned')
      Conferir 'sem pergunta de confirmação' ((Tela 'p2') -notmatch 'Do you want to change the execution policy')
    }
    'p2_baixar' { Baixar 'windows\p2-baixar.ps1' $SHA }
    'p2_chave' {
      Colar 'p2' 'windows\p2-chave.ps1' (Ler-Bloco 'windows\p2-chave.ps1')
      $r = Esperar 'p2' @{ PADRAO = '(?m)^Cole a chave e aperte Enter:'; SEG = 30 }
      Conferir 'o bloco parou para colar' ($r -eq 'texto')
      Digitar 'p2' "valor-inventado-de-ensaio`n"
      Start-Sleep -Seconds 2
      [void](Esperar 'p2' @{ LIVRE = 1; SEG = 30 })
      Mostrar 'p2'
      Perguntar 'p2' '"tamanho=" + $env:ANTHROPIC_API_KEY.Length'
      $t = Tela 'p2'
      Conferir 'variável com 25 caracteres' ($t -match '(?m)^tamanho=25')
      Conferir 'o valor colado não apareceu na tela' ($t -notmatch 'valor-inventado')
      Write-Host "na tela aparecem asteriscos no lugar do valor: $($t -match 'aperte Enter: \*+')"
    }
    'p2_consulta' {
      Subir-E-Parar 'p2' 'windows\p2-consulta.ps1' 600 'sift-prova'
      Conferir-Build 'p2' 2
    }
    'p2_apagar' {
      Rodar 'p2' 'windows\p2-apagar.ps1' 60
      Perguntar 'p2' '"chave presente: " + (Test-Path Env:ANTHROPIC_API_KEY)'
      Conferir 'variável apagada' ((Tela 'p2') -match '(?m)^chave presente: False')
      Conferir 'pasta de teste apagada' (-not (Test-Path "$CASA\sift-prova"))
    }
    'p2_testes' {
      Rodar 'p2' 'windows\p2-testes.ps1' 420
      Conferir '13 coletados, 13 pulados' ((Tela 'p2') -match '(?m)^13 skipped')
    }
    'p4_instalar' { Instalar $SHA }
    'p4_abrir' {
      if (Ligar) {
        Conferir '/api/status traz Sift\saida' ((Estado) -match 'Sift.{1,4}saida')
        Conferir 'a tela do app abre (HTTP 200)' ((Codigo-HTTP $URL) -eq 200)
        Clone-Em $SHA
        Navegar @('abrir', $URL, "$F\a-tela.png")
        Desligar
      }
    }
    'c_criar' { if (Ligar) { Navegar @('criar', $URL, "$F\c-criar.png"); Desligar } }
    'c_ler' { if (Ligar) { Navegar @('ler', $URL, "$F\c-ler.png"); Desligar } }
    'p7_backup' { P7-Backup }
    'p7_restaurar' { P7-Restaurar }
    'p7_apagar' { P7-Apagar }
    'b_antigo_baixar' { Baixar 'antigo\windows\p2-baixar.ps1' $ANTIGO }
    'b_antigo_instalar' { Instalar $ANTIGO }
    'b_gerar' {
      $cat = "$T\catalogo-jornada"
      New-Item -ItemType Directory -Force $cat | Out-Null
      Conferir 'catálogo sintético extraído' (Rodar-Programa $TAR @('-xzf', "$env:GITHUB_WORKSPACE\ensaio-pacote\catalogo-jornada.tar.gz", '-C', $cat))
      if (Rodar-Programa "$REPO\.venv\Scripts\python.exe" @("$H\gerar.py", $REPO, $DADOS, "$T\trabalho-ensaio", $cat)) {
        Nota 'banco antigo: feito nesta máquina, com o código da versão anterior'
      } else {
        Write-Host '::warning::gerar o banco nesta máquina falhou; vai o banco feito no Linux'
        if (Test-Path $DADOS) { Rename-Item $DADOS 'saida.falhou' }
        New-Item -ItemType Directory -Force $DADOS | Out-Null
        Conferir 'banco feito no Linux posto em Sift\saida' (Rodar-Programa $TAR @('-xzf', "$env:GITHUB_WORKSPACE\ensaio-pacote\saida-antiga-linux.tar.gz", '-C', $DADOS))
        Nota 'banco antigo: FEITO NO LINUX (gerar nesta máquina falhou)'
      }
    }
    'b_antigo_ler' {
      if (Ligar) {
        Retrato-Coletar 'antes.json'
        Navegar @('aviso', $URL, "$T\empresa.txt", "$F\b-antes.png", 'sem-aviso')
        Desligar
      }
      Banco $DADOS 'antes'
    }
    'b_backup_antes' { P7-Backup }
    'b_atualizar' {
      git -C $REPO cat-file -e "$SHA^{commit}"
      if ($LASTEXITCODE) { git -C $REPO fetch origin $SHA }
      git -C $REPO tag v0.2.0 $SHA
      Write-Host "tag v0.2.0 criada só no clone desta máquina de teste, em $SHA"
      Perguntar 'p4' 'cd "$HOME\Sift"'
      $c = [Diagnostics.Stopwatch]::StartNew()
      if (Servir 'p4' 'windows\atualizar.ps1' 900) {
        Nota "atualização no Windows (git checkout + .\subir.ps1, até o app responder): $([int]$c.Elapsed.TotalSeconds) s"
        Conferir 'a tela do app abre (HTTP 200)' ((Codigo-HTTP $URL) -eq 200)
        Parar 'p4'
      } else { Conferir 'o app subiu depois da atualização' $false }
      Conferir 'clone na v0.2.0' ((git -C $REPO describe --tags) -eq 'v0.2.0')
    }
    'b_abrir' {
      if (Ligar) {
        Clone-Em $SHA
        Retrato-Coletar 'depois.json'
        Retrato-Comparar 'antes.json' 'depois.json'
        Navegar @('aviso', $URL, "$T\empresa.txt", "$F\b-depois.png")
        Desligar
      }
    }
    'b_banco' { Banco $DADOS }
    'b_backup' { P7-Backup }
    'b_restaurar' { P7-Restaurar }
    'b_restaurado' {
      if (Servir 'p7' 'windows\restaurado-abrir.ps1' 300) {
        Conferir 'o app abriu a cópia restaurada' ((Estado) -match 'ensaio-restauracao')
        Retrato-Coletar 'restaurado.json'
        Retrato-Comparar 'depois.json' 'restaurado.json'
        Navegar @('aviso', $URL, "$T\empresa.txt", "$F\b-restaurado.png")
        Parar 'p7'
      } else { Conferir 'o app abriu a cópia restaurada' $false }
    }
    'b_apagar' { P7-Apagar }
    default { throw "passo desconhecido: $Passo" }
  }
} catch {
  Write-Host "ERRO do ensaio: $_"
  Write-Host $_.ScriptStackTrace
  exit 2
}
if ($script:falhas) { exit 1 }
exit 0
