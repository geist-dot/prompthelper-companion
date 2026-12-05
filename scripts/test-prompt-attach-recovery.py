"""Run the actual PowerShell launcher with controlled desktop/core processes.
No desktop is opened, closed or killed; Windows/global configuration is unchanged.
"""
from pathlib import Path
import tempfile,os,subprocess,shutil,json
root=Path(__file__).resolve().parents[1];out=root/'artifacts/attach-recovery';out.mkdir(parents=True,exist_ok=True)
run=Path(tempfile.mkdtemp(prefix='navigation-',dir=out));stub=run/'Attach.cs'
stub.write_text(r'''
using System;using System.IO;
class Attach {
 static int Main(){
  var dir=AppDomain.CurrentDomain.BaseDirectory;var counter=Path.Combine(dir,"counter.txt");
  int n=File.Exists(counter)?int.Parse(File.ReadAllText(counter))+1:1;File.WriteAllText(counter,n.ToString());
  var mode=Environment.GetEnvironmentVariable("TEST_RECOVERY_MODE");
  if(mode=="permanent")return 22;
  if(mode=="transition"&&n>1)return 0;
  var logs=Path.Combine(dir,"logs","runtime");Directory.CreateDirectory(logs);
  File.WriteAllText(Path.Combine(logs,n+".jsonl"),"{\"source\":\"cdp\",\"action\":\"renderer supervisor\",\"details\":{\"phase\":\"renderer_recovery_waiting\",\"sessionError\":\"the target does not contain the supported Codex renderer layout\"}}\n");
  return 1;
 }
}
''',encoding='utf-8')
csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe';binary=run/'core.exe'
subprocess.run([str(csc),'/nologo','/target:exe','/out:'+str(binary),str(stub)],check=True,capture_output=True)
checks=[]
for mode,expected_calls,expected_success in [('transition',2,True),('permanent',1,False),('closed',1,True),('closed_during_wait',1,True),('endpoint_disappeared',1,True),('persistent',11,False)]:
 package=run/mode;package.mkdir();shutil.copyfile(binary,package/'code-codex.exe');shutil.copyfile(root/'tools/prompt-proxy/Start-PromptHelper.ps1',package/'Start-PromptHelper.ps1')
 for name in ('prompt-proxy.exe','explorer-prompts.js'):(package/name).touch()
 wrapper=package/'test.ps1';wrapper.write_text('''$ErrorActionPreference='Stop'
function Get-CimInstance {@()}
function Start-Sleep { $script:slept=$true }
function Start-Process {
 $p=[PSCustomObject]@{Id=12345}
 $p|Add-Member -MemberType ScriptMethod -Name Refresh -Value {}
 $p|Add-Member -MemberType ScriptProperty -Name HasExited -Value {
  if($env:TEST_RECOVERY_MODE -eq 'closed'){return $true}
  if($env:TEST_RECOVERY_MODE -eq 'closed_during_wait' -and $script:slept){return $true}
  $counter=Join-Path $env:TEST_ATTACH_PACKAGE 'counter.txt'
  return $env:TEST_RECOVERY_MODE -eq 'transition' -and (Test-Path -LiteralPath $counter) -and [int](Get-Content -LiteralPath $counter) -ge 2
 }
 return $p
}
function Invoke-RestMethod {if($env:TEST_RECOVERY_MODE -eq 'endpoint_disappeared' -and $script:slept){throw 'endpoint closed'};[PSCustomObject]@{webSocketDebuggerUrl='ws://127.0.0.1/fixture'}}
& (Join-Path $PSScriptRoot 'Start-PromptHelper.ps1')
''',encoding='utf-8-sig')
 env=dict(os.environ,TEST_RECOVERY_MODE=mode,TEST_ATTACH_PACKAGE=str(package))
 result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(wrapper)],env=env,capture_output=True,timeout=30)
 calls=int((package/'counter.txt').read_text());assert calls==expected_calls,(mode,calls,result.stderr[:1000]);assert (result.returncode==0)==expected_success,(mode,result.returncode,result.stderr[:1000])
 if mode=='transition':assert json.loads((package/'data/attach-recovery.json').read_text(encoding='utf-8-sig'))['recoveryCount']==1
 if mode=='permanent':assert not (package/'data/attach-recovery.json').exists()
 checks.append({'case':mode,'attachCalls':calls,'passed':True})
report={'passed':len(checks),'failed':0,'checks':checks,'desktopWindowsOpenedOrClosed':0,'systemSettingsChanged':False};(out/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
