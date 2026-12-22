# Read-only. Only count this installation and its descendants.
$ErrorActionPreference='Stop'
$hostPath=Join-Path $PSScriptRoot 'PromptHelperSide.exe'
$all=Get-CimInstance Win32_Process
$groups=@{}
foreach($p in $all){
 if($p.ExecutablePath -ne $hostPath){continue}
 $groups[[int]$p.ProcessId]=if($p.CommandLine -match 'companion_window\.py'){'Window'}elseif($p.CommandLine -match 'companion\.py'){'Service'}else{'Tray'}
}
if(!$groups.Count){throw 'Companion is not running.'}
$parents=@{}
foreach($p in $all){$parents[[int]$p.ProcessId]=$p}
do{
 $count=$groups.Count
 foreach($p in $all){
  $id=[int]$p.ProcessId
  $parent=[int]$p.ParentProcessId
  if($groups.ContainsKey($id) -or !$groups.ContainsKey($parent) -or $parents[$parent].CreationDate -gt $p.CreationDate){continue}
  $groups[$id]=switch -Regex ($p.Name){
   '^msedgewebview2.exe$' {'WebView2';break}
   '^(prompt-proxy|codex).exe$' {'Codex + proxy';break}
   default {
    if($p.CommandLine -match 'slicer_mcp|bambu-mcp'){'Slicer'}
    elseif($p.CommandLine -match 'mcp-for-blender'){'Blender'}
    elseif($groups[$parent] -eq 'Codex + proxy'){'Other helpers'}
    else{$groups[$parent]}
   }
  }
 }
}while($groups.Count -gt $count)
$rows=Get-CimInstance Win32_PerfRawData_PerfProc_Process | ForEach-Object {
 $name=$groups[[int]$_.IDProcess]
 if($name){[pscustomobject]@{Group=$name;Resident=$_.WorkingSetPrivate;Commit=$_.PrivateBytes}}
}
function Measure-SideGroup($label,$items){
 [pscustomobject]@{Group=$label;Count=$items.Count;PrivateResidentMiB=[math]::Round(($items|Measure-Object Resident -Sum).Sum/1MB,1);PrivateCommitMiB=[math]::Round(($items|Measure-Object Commit -Sum).Sum/1MB,1)}
}
$rows | Group-Object Group | Sort-Object Name | ForEach-Object {Measure-SideGroup $_.Name $_.Group}
Measure-SideGroup 'Total' $rows
