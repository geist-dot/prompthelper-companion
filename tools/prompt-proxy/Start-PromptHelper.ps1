[CmdletBinding()]
param(
  [switch]$QuietLaunch,
  [switch]$Isolated
)
$ErrorActionPreference='Stop'
$taskPackage=$PSScriptRoot
$taskCore=Join-Path $taskPackage 'code-codex.exe'
$taskProxy=Join-Path $taskPackage 'prompt-proxy.exe'
$taskBundle=Join-Path $taskPackage 'explorer-prompts.js'
foreach($taskPath in @($taskCore,$taskProxy,$taskBundle)){if(-not(Test-Path -LiteralPath $taskPath -PathType Leaf)){throw "Missing package file: $taskPath"}}
$taskHost=Get-AppxPackage 'OpenAI.Codex' | Sort-Object Version -Descending | Select-Object -First 1
if(-not $taskHost){throw 'Official Codex Desktop installation was not found.'}
$taskReal=Join-Path $taskHost.InstallLocation 'app\resources\codex.exe'
if(-not(Test-Path -LiteralPath $taskReal)){throw 'Official Codex runtime was not found.'}
[xml]$taskManifest=Get-Content -LiteralPath (Join-Path $taskHost.InstallLocation 'AppxManifest.xml') -Raw
$taskApp=$taskManifest.SelectSingleNode("//*[local-name()='Application' and @Id='App']")
if(-not $taskApp){throw 'Official desktop application manifest entry was not found.'}
$taskAliasName=$taskApp.SelectSingleNode(".//*[local-name()='ExecutionAlias']/@Alias").Value
if(-not $taskAliasName -or [IO.Path]::GetFileName($taskAliasName) -ne $taskAliasName){throw 'Official desktop execution alias is invalid.'}
$taskAlias=Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\$($taskHost.PackageFamilyName)\$taskAliasName"
if(-not(Test-Path -LiteralPath $taskAlias)){throw 'Official desktop execution alias was not found.'}
$taskOfficialImage=[IO.Path]::GetFullPath((Join-Path $taskHost.InstallLocation $taskApp.Executable))
$taskExisting=Get-CimInstance Win32_Process -Filter "Name='ChatGPT.exe' OR Name='Codex.exe'" | Where-Object { $_.ExecutablePath -and [IO.Path]::GetFullPath($_.ExecutablePath) -eq $taskOfficialImage }
if($taskExisting){throw '请先正常退出已打开的 Codex 桌面窗口，再启动 PromptHelper。未自动终止任何进程。'}
$taskData=Join-Path $taskPackage 'data'
New-Item -ItemType Directory -Force $taskData | Out-Null
$taskLogs=Join-Path $taskPackage 'logs'
New-Item -ItemType Directory -Force $taskLogs | Out-Null

@{realExecutable=$taskReal;dataRoot=$taskData}|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $taskPackage 'proxy-config.json') -Encoding utf8
$taskEnv=@{}
foreach($taskKey in @('CODEX_CLI_PATH','CODEX_APP_SERVER_FORCE_CLI','CODEX_APP_SERVER_USE_LOCAL_DAEMON','CODEX_ELECTRON_USER_DATA_PATH','CODEX_HOME','CODEX_SQLITE_HOME')){$taskEnv[$taskKey]=[Environment]::GetEnvironmentVariable($taskKey,'Process')}
try{
  $env:CODEX_CLI_PATH=$taskProxy
  $env:CODEX_APP_SERVER_FORCE_CLI='1'
  $env:CODEX_APP_SERVER_USE_LOCAL_DAEMON='0'

  $taskPortLease=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
  $taskPortLease.Start()
  try{$taskPort=([Net.IPEndPoint]$taskPortLease.LocalEndpoint).Port}finally{$taskPortLease.Stop()}

  if($Isolated){
    $taskHome=Join-Path $taskPackage 'codex-home'
    $taskSqlite=Join-Path $taskHome 'sqlite'
    New-Item -ItemType Directory -Force $taskHome | Out-Null
    New-Item -ItemType Directory -Force $taskSqlite | Out-Null
    $taskConfig=Join-Path $taskHome 'config.toml'
    if(-not (Test-Path -LiteralPath $taskConfig)){
      $taskDefaults=Join-Path $taskPackage 'data\windows-defaults.toml'
      if(Test-Path -LiteralPath $taskDefaults){Copy-Item -LiteralPath $taskDefaults -Destination $taskConfig -ErrorAction Stop}
    }
    $env:CODEX_ELECTRON_USER_DATA_PATH=Join-Path $taskPackage 'host-profile'
    $env:CODEX_HOME=$taskHome
    $env:CODEX_SQLITE_HOME=$taskSqlite
    $taskHostArguments=@("--remote-debugging-port=$taskPort",('--user-data-dir="'+$env:CODEX_ELECTRON_USER_DATA_PATH+'"'))
    Write-Host 'PromptHelper running in isolated test mode.'
  }else{
    # Production mode: use existing official Codex profile, projects, history, and sign-in state.
    [Environment]::SetEnvironmentVariable('CODEX_ELECTRON_USER_DATA_PATH',$null,'Process')
    [Environment]::SetEnvironmentVariable('CODEX_HOME',$null,'Process')
    [Environment]::SetEnvironmentVariable('CODEX_SQLITE_HOME',$null,'Process')
    $taskHostArguments=@("--remote-debugging-port=$taskPort")
    Write-Host 'PromptHelper running against existing Codex profile and projects.'
  }

  $taskLaunched=Start-Process -FilePath $taskAlias -ArgumentList $taskHostArguments -PassThru -NoNewWindow
  @{stage='host-started';mode=$(if($Isolated){'isolated'}else{'native-profile'});aliasPid=$taskLaunched.Id;port=$taskPort;core='0.6.67';transport='execution-alias-and-verified-attach'}|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $taskData 'startup.json') -Encoding utf8
  $taskEndpointReady=$false
  for($taskAttempt=0;$taskAttempt -lt 60;$taskAttempt++){
    try{ $taskEndpoint=Invoke-RestMethod -Uri "http://127.0.0.1:$taskPort/json/version" -TimeoutSec 1; if($taskEndpoint.webSocketDebuggerUrl){$taskEndpointReady=$true;break} }catch{}
    Start-Sleep -Milliseconds 500
  }
  if(-not $taskEndpointReady){throw 'Codex 桌面窗口未暴露调试接口，窗口已保留供排查，未自动关闭。'}
  $taskRecoveryCount=0
  do{
    $taskAttachStarted=Get-Date
    Write-Host "Attaching verified Code-Codex core to desktop on loopback port $taskPort."
    if($QuietLaunch){
      $taskAttachArgs=@('attach','--port',"$taskPort",'--codex-version',"$($taskHost.Version)",'--channel','stable','--app-server',('"' + $taskReal + '"'),'--ui-bundle',('"' + $taskBundle + '"'))
      $taskAttach=Start-Process -FilePath $taskCore -ArgumentList $taskAttachArgs -WindowStyle Hidden -PassThru -Wait `
        -RedirectStandardOutput (Join-Path $taskLogs 'attach.stdout.log') -RedirectStandardError (Join-Path $taskLogs 'attach.stderr.log')
      $taskAttachCode=$taskAttach.ExitCode
    }else{
      & $taskCore attach --port $taskPort --codex-version $taskHost.Version --channel stable --app-server $taskReal --ui-bundle $taskBundle
      $taskAttachCode=$LASTEXITCODE
    }
    $taskLaunched.Refresh()
    $taskNavigationWait=$false
    $taskRecentLog=Get-ChildItem -LiteralPath (Join-Path $taskPackage 'logs\runtime') -Filter '*.jsonl' -ErrorAction SilentlyContinue | Where-Object {$_.LastWriteTime -ge $taskAttachStarted} | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if($taskRecentLog){
      $taskObservation=Get-Content -LiteralPath $taskRecentLog.FullName | ForEach-Object {try{$_|ConvertFrom-Json}catch{}} | Where-Object {$_.source -eq 'cdp' -and $_.action -eq 'renderer supervisor'} | Select-Object -Last 1
      $taskNavigationWait=$taskObservation -and $taskObservation.details.phase -eq 'renderer_recovery_waiting' -and $taskObservation.details.sessionError -match 'supported Codex renderer layout|renderer WebSocket connection failed'
    }
    if($taskLaunched.HasExited){if($taskAttachCode -ne 0 -and -not $taskNavigationWait){throw "Launcher exited with code $taskAttachCode"};break}
    if(-not $taskNavigationWait -or $taskRecoveryCount -ge 10){if($taskAttachCode -ne 0){throw "Launcher exited with code $taskAttachCode"};break}
    $taskRecoveryCount++
    @{stage='reattaching-after-navigation';aliasPid=$taskLaunched.Id;port=$taskPort;recoveryCount=$taskRecoveryCount;previousExitCode=$taskAttachCode}|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $taskData 'attach-recovery.json') -Encoding utf8
    Write-Host 'The desktop is still running after a navigation transition. Reconnecting the verified UI bridge.'
    Start-Sleep -Milliseconds 1500
    $taskLaunched.Refresh()
    if($taskLaunched.HasExited){break}
    try{
      $taskEndpoint=Invoke-RestMethod -Uri "http://127.0.0.1:$taskPort/json/version" -TimeoutSec 1
      if(-not $taskEndpoint.webSocketDebuggerUrl){throw 'Debugging endpoint returned no WebSocket URL.'}
    }catch{
      Write-Host 'The desktop debugging endpoint is no longer available; stopping reconnection.'
      break
    }
  }while(-not $taskLaunched.HasExited)
}finally{foreach($taskKey in $taskEnv.Keys){[Environment]::SetEnvironmentVariable($taskKey,$taskEnv[$taskKey],'Process')}}
