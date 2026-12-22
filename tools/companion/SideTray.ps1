param([ValidateSet('open','restart','stop')]$Action,[switch]$Check)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$runtime=Join-Path (Split-Path $PSScriptRoot) 'data\companion-runtime'
$launcher=Join-Path $PSScriptRoot 'Start-Companion.ps1'
$psExe="$PSHOME\powershell.exe"
function Get-SideProcess($file) {
 $path=Join-Path $PSScriptRoot $file
 Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe' OR Name='PromptHelperSide.exe'" | Where-Object {
  $_.CommandLine -and ($_.CommandLine.Contains('"'+$path+'"') -or $_.CommandLine.Contains(' '+$path+' ')) -and ($file -ne 'companion.py' -or $_.CommandLine.Contains(' serve ')) -and $_.CommandLine.Contains((Split-Path $runtime))
 } | ForEach-Object {Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue}
}
function Get-SideInfo {
 $info=Get-Content "$runtime\server.json" -Raw -Encoding UTF8 | ConvertFrom-Json
 if($info.pid -notin @((Get-SideProcess 'companion.py').Id)){throw '服务信息与运行进程不匹配，已取消操作。'}
 return $info
}
function Stop-SideService {
 $servers=@(Get-SideProcess 'companion.py')
 if($servers.Count){
  $info=Get-SideInfo
  if($servers.Count -ne 1 -or $servers[0].Id -ne $info.pid){throw '检测到服务变化，请重试。'}
  $reply=Invoke-RestMethod "http://127.0.0.1:$($info.port)/api/control" -Method Post -Headers @{'X-Companion-Token'=$info.token} -ContentType application/json -Body '{"action":"stop"}' -TimeoutSec 5
  if(!$reply.stopping -or !$servers[0].WaitForExit(10000)){throw '服务尚未退出，请稍后重试。'}
 }
 foreach($window in (Get-SideProcess 'companion_window.py')){
  if(!$window.HasExited){[void]$window.CloseMainWindow()
   if(!$window.WaitForExit(5000)){throw '副手窗口未响应，请关闭窗口后重试。'}
  }
 }
}
function Open-SideWindow {
 $windows=@(Get-SideProcess 'companion_window.py')
 if($windows.Count -and (Get-SideProcess 'companion.py')){
  . "$PSScriptRoot\SideFocus.ps1"
  Restore-SideWindow $windows[0]
  return
 }
 if($windows.Count){Stop-SideService}
 $job=Start-Process $psExe -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -File "'+$launcher+'"') -WindowStyle Hidden -PassThru
 if(!$job.WaitForExit(25000) -or $job.ExitCode -ne 0){throw '启动失败，请查看 logs 目录。'}
}
if($Check){
 $info=Get-SideInfo
 (Invoke-RestMethod "http://127.0.0.1:$($info.port)/api/health" -Headers @{'X-Companion-Token'=$info.token}).ok
 (Get-SideProcess 'companion_window.py').Id
 return
}
function Invoke-SideAction($action){
 try{
  if($action -in 'stop','restart'){
   if(Get-SideProcess 'companion.py'){
    $info=Get-SideInfo
    $health=Invoke-RestMethod "http://127.0.0.1:$($info.port)/api/health" -Headers @{'X-Companion-Token'=$info.token} -TimeoutSec 3
    if($health.backend_running -ne $false){
     if([Windows.Forms.MessageBox]::Show('副手正在执行任务，继续会中断任务。仍要继续吗？','副手','YesNo','Warning','Button2') -ne 'Yes'){exit 2}
    }
   }
   Stop-SideService
  }
  if($action -eq 'stop'){exit 0}
  else{Open-SideWindow}
 }catch{[void][Windows.Forms.MessageBox]::Show($_.Exception.Message,'副手');exit 1}
}
if($Action){Invoke-SideAction $Action}
