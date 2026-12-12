[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Destination,[string]$CoreRoot)
$ErrorActionPreference='Stop'
$taskRoot=Split-Path -Parent $PSScriptRoot
$taskOut=[IO.Path]::GetFullPath($Destination)
New-Item -ItemType Directory -Force $taskOut | Out-Null
$taskCsc=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $taskCsc /nologo /codepage:65001 /target:exe /optimize+ /r:System.Web.Extensions.dll "/out:$taskOut\prompt-proxy.exe" "$taskRoot\tools\prompt-proxy\PromptProxy.cs"
if($LASTEXITCODE -ne 0){throw 'Proxy compilation failed.'}
& $taskCsc /nologo /codepage:65001 /target:winexe /optimize+ /r:System.Windows.Forms.dll "/out:$taskOut\PromptHelper.exe" "$taskRoot\tools\prompt-proxy\PromptHelperLauncher.cs"
if($LASTEXITCODE -ne 0){throw 'Desktop launcher compilation failed.'}
& $taskCsc /nologo /codepage:65001 /target:winexe /optimize+ /r:System.Windows.Forms.dll "/out:$taskOut\PromptHelperCompanion.exe" "$taskRoot\tools\prompt-proxy\PromptHelperCompanionLauncher.cs"
if($LASTEXITCODE -ne 0){throw 'Companion launcher compilation failed.'}
$taskExpected=(Get-Content -LiteralPath "$taskRoot\packages\explorer-ui\package.json" -Raw|ConvertFrom-Json).version
if($CoreRoot){
  $taskInstalled=[IO.Path]::GetFullPath($CoreRoot)
  $taskCore=Join-Path $taskInstalled 'code-codex.exe'
  $taskActual=(Get-Item -LiteralPath $taskCore).VersionInfo.ProductVersion
  if($taskActual -notmatch ('^'+[regex]::Escape($taskExpected)+'($|[.+-])')){throw "Portable core $taskActual differs from UI source $taskExpected"}
  $taskVersion=$taskExpected
}else{
  $taskInstalled=Join-Path $env:LOCALAPPDATA 'Programs\Code-Codex'
  $taskVersion=(Get-Content -LiteralPath (Join-Path $taskInstalled 'current-version') -Raw).Trim()
  if($taskVersion -ne $taskExpected){throw "Installed launcher $taskVersion differs from UI source $taskExpected"}
  $taskCore=Join-Path $taskInstalled "versions\$taskVersion\code-codex.exe"
}
Copy-Item -LiteralPath $taskCore -Destination "$taskOut\code-codex.exe"
Copy-Item -LiteralPath "$taskRoot\tools\prompt-proxy\Start-PromptHelper.ps1" -Destination $taskOut
Copy-Item -LiteralPath "$taskRoot\LICENSE" -Destination $taskOut
Get-ChildItem -LiteralPath $taskInstalled -Filter 'THIRD_PARTY*' -File | Copy-Item -Destination $taskOut
[IO.File]::WriteAllText("$taskOut\storage-layout.json",'{"schema":1,"product":"Code-Codex","layout":"centralized"}',[Text.UTF8Encoding]::new($false))
[IO.File]::WriteAllText("$taskOut\current-version",$taskVersion,[Text.Encoding]::ASCII)
[IO.File]::WriteAllText("$taskOut\install-type",'portable',[Text.Encoding]::ASCII)
New-Item -ItemType Directory -Force "$taskOut\data" | Out-Null
Copy-Item -LiteralPath "$taskRoot\tools\prompt-proxy\windows-defaults.toml" -Destination "$taskOut\data\windows-defaults.toml"
Copy-Item -LiteralPath "$taskRoot\packages\explorer-ui\src\features\prompt-profiles\native-blocks.json" -Destination "$taskOut\data\native-blocks.json"
$taskBundle=[IO.File]::ReadAllText("$taskRoot\artifacts\prompt-only\explorer-prompts.js")
[IO.File]::WriteAllText("$taskOut\explorer-prompts.js",$taskBundle,[Text.UTF8Encoding]::new($false))
[IO.File]::WriteAllText("$taskOut\Start.cmd",'@echo off'+"`r`n"+'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-PromptHelper.ps1"'+"`r`n"+'pause'+"`r`n",[Text.Encoding]::ASCII)
$companionOut = Join-Path $taskOut 'companion'
New-Item -ItemType Directory -Force "$companionOut\static" | Out-Null
foreach($f in @('companion.py','companion_align.py','companion_icon.py','companion_window.py','companion_store.py','companion_runner.py','companion_server.py','companion_mcp.py','health_check.py','Start-Companion.ps1','Start-Companion.cmd')){
  Copy-Item -LiteralPath "$taskRoot\tools\companion\$f" -Destination $companionOut -Force
}
foreach($f in @('index.html','styles.css','app.js')){
  Copy-Item -LiteralPath "$taskRoot\tools\companion\static\$f" -Destination "$companionOut\static" -Force
}
Write-Host "Created isolated package: $taskOut"
