[CmdletBinding()]
param(
  [string]$DataRoot,
  [int]$Port = 18765,
  [switch]$NoWindow
)
$ErrorActionPreference = 'Stop'
$companionDir = $PSScriptRoot
$companionPy = Join-Path $companionDir 'companion.py'

if (-not $DataRoot) {
  $pkgData = Join-Path (Split-Path -Parent $companionDir) 'data'
  if (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $companionDir) 'prompt-proxy.exe')) {
    $DataRoot = $pkgData
  } else {
    $repoData = Join-Path (Resolve-Path (Join-Path $companionDir '..\..\..\..\..')).Path 'outputs\PromptHelper-无控制台版\data'
    $DataRoot = $repoData
  }
}
$DataRoot = [IO.Path]::GetFullPath($DataRoot)
$serverJson = Join-Path $DataRoot 'companion-runtime\server.json'
$logDir = Join-Path (Split-Path -Parent $DataRoot) 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$errLog = Join-Path $logDir ("companion-server-{0}.err.log" -f $PID)
$outLog = Join-Path $logDir ("companion-server-{0}.out.log" -f $PID)

function Find-RealPython {
  $candidates = @()
  foreach ($cmd in (Get-Command python.exe -All -ErrorAction SilentlyContinue)) {
    if ($cmd.Source -and ($cmd.Source -notmatch '\\WindowsApps\\')) {
      $candidates += $cmd.Source
    }
  }
  $candidates += @(
    "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
    "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
    "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
  )
  foreach ($p in $candidates) {
    if ($p -and (Test-Path -LiteralPath $p)) { return $p }
  }
  throw "未找到可用的 Python 可执行文件（python.exe）。"
}

function Test-CompanionHealthy([string]$JsonPath) {
  if (-not (Test-Path -LiteralPath $JsonPath)) { return $null }
  try {
    $info = Get-Content -LiteralPath $JsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not (Get-Process -Id ([int]$info.pid) -ErrorAction SilentlyContinue)) { return $null }
    $resp = Invoke-RestMethod -Uri ("http://127.0.0.1:{0}/api/health" -f $info.port) -Headers @{ 'X-Companion-Token' = $info.token } -TimeoutSec 1
    if ($resp.ok) { return $info }
  } catch { }
  return $null
}

$sideHost = Join-Path $companionDir 'PromptHelperSide.exe'
$hasSideHost = Test-Path -LiteralPath $sideHost
$clock = [Diagnostics.Stopwatch]::StartNew()
$running = Test-CompanionHealthy $serverJson
if (-not $running) {
  $pyExe = Find-RealPython
  $argStr = ('-B "{0}" --data-root "{1}" serve --port {2}' -f $companionPy, $DataRoot, $Port)
  if ($hasSideHost) {
    $process = Start-Process -FilePath $sideHost -ArgumentList ('"' + $pyExe + '" ' + $argStr) -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog -PassThru
  } else {
    $process = Start-Process -FilePath $pyExe -ArgumentList $argStr -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog -PassThru
  }
  while ($clock.Elapsed.TotalSeconds -lt 12) {
    Start-Sleep -Milliseconds 250
    $running = Test-CompanionHealthy $serverJson
    if ($running) { break }
    $process.Refresh()
    if ($process.HasExited) { break }
  }
  if (-not $running) {
    $detail = if (Test-Path -LiteralPath $errLog) { (Get-Content -LiteralPath $errLog -Raw -ErrorAction SilentlyContinue) } else { '' }
    throw ("PromptHelper Companion 服务未能在 12 秒内就绪。`n" + $detail)
  }
}

$url = "http://127.0.0.1:$($running.port)/"
Write-Host "PromptHelper Companion running at $url (PID $($running.pid))"

if ($NoWindow) { exit 0 }
$trayScript = Join-Path $companionDir 'SideTray.ps1'
if ($hasSideHost -and (Test-Path $trayScript) -and ($DataRoot -eq (Join-Path (Split-Path $companionDir) 'data'))) {
  Start-Process $sideHost -WindowStyle Hidden -ArgumentList 'tray'
  $hostFile=Join-Path $companionDir 'companion_window.py'
  $existing=Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe' OR Name='PromptHelperSide.exe'" | Where-Object {
    $_.CommandLine -and $_.CommandLine.Contains('"'+$hostFile+'"') -and $_.CommandLine.Contains($DataRoot) -and $_.CommandLine.Contains($url)
  } | Select-Object -First 1
  if($existing){
    $win=Get-Process -Id $existing.ProcessId -ErrorAction SilentlyContinue
    if($win){
      . "$companionDir\SideFocus.ps1"
      Restore-SideWindow $win
      exit 0
    }
  }
}

Add-Type -AssemblyName System.Windows.Forms
$screen = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$winW = 340
$winH = [Math]::Min(860, [Math]::Max(620, $screen.Height - 40))
$posX = [Math]::Max(20, $screen.Right - $winW - 14)
$posY = $screen.Top + 20
$profileDir = Join-Path $DataRoot 'companion-runtime\window-profile'
New-Item -ItemType Directory -Force -Path $profileDir | Out-Null

# Prefer native frameless Edge WebView2 host (custom titlebar, independent of Windows AccentColor)
$pyExe = Find-RealPython
$pywExe = Join-Path (Split-Path -Parent $pyExe) 'pythonw.exe'
$hostPy = Join-Path $companionDir 'companion_window.py'
$hasWebView = $false
if (Test-Path -LiteralPath $hostPy) {
  try {
    & $pyExe -c "import importlib.util; raise SystemExit(importlib.util.find_spec('webview') is None)" 2>$null
    if ($LASTEXITCODE -eq 0) { $hasWebView = $true }
  } catch { }
}

if ($hasWebView) {
  $runnerExe = if (Test-Path -LiteralPath $pywExe) { $pywExe } else { $pyExe }
  $webviewProfile = Join-Path $DataRoot 'companion-runtime\webview-profile'
  New-Item -ItemType Directory -Force -Path $webviewProfile | Out-Null
  $winArgs = @(
    '-B', ('"{0}"' -f $hostPy),
    '--url', $url,
    '--width', "$winW",
    '--height', "$winH",
    '--x', "$posX",
    '--y', "$posY",
    '--profile-dir', ('"{0}"' -f $webviewProfile)
  )
  if ($hasSideHost) {
    Start-Process -FilePath $sideHost -ArgumentList (@(('"{0}"' -f $runnerExe)) + $winArgs) | Out-Null
  } else {
    Start-Process -FilePath $runnerExe -ArgumentList $winArgs | Out-Null
  }
  exit 0
}

$browser = @(
  'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
  'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
  'C:\Program Files\Google\Chrome\Application\chrome.exe'
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1

if (-not $browser) {
  Start-Process $url
  exit 0
}

Start-Process -FilePath $browser -ArgumentList @(
  "--app=$url",
  ('--user-data-dir="{0}"' -f $profileDir),
  "--window-size=$winW,$winH",
  "--window-position=$posX,$posY",
  '--disable-extensions',
  '--no-first-run'
) | Out-Null




