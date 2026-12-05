"""Exercise the real launcher script without opening or closing desktop windows.

The substitute UI launcher checks directory preparation, then initializes the
genuine installed App Server. No inference, login, or existing home is used.
"""
import json, os, pathlib, shutil, subprocess, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts' / 'prompt-startup-test'
OUT.mkdir(parents=True, exist_ok=True)
run = pathlib.Path(tempfile.mkdtemp(prefix='首次启动 with spaces-', dir=OUT))
official_root = subprocess.check_output(['powershell.exe', '-NoProfile', '-Command',
    "(Get-AppxPackage OpenAI.Codex | Sort-Object Version -Descending | Select-Object -First 1).InstallLocation"], text=True).strip()
official = pathlib.Path(official_root) / 'app' / 'resources' / 'codex.exe'
assert official.is_file(), official
stub = run / 'LaunchProbe.cs'
stub.write_text(r'''
using System;
using System.IO;
using System.Diagnostics;
using System.Threading.Tasks;
class LaunchProbe {
 static int Main(string[] args) {
  string home=Environment.GetEnvironmentVariable("CODEX_HOME");
  string sqlite=Environment.GetEnvironmentVariable("CODEX_SQLITE_HOME");
  if(!Directory.Exists(home)||!Directory.Exists(sqlite)) {Console.Error.WriteLine("ISOLATED_DIRECTORIES_MISSING");return 41;}
  if(args.Length<1||args[0]!="attach"||Array.IndexOf(args,"--app-server")<0||Array.IndexOf(args,"--ui-bundle")<0)return 45;
  var info=new ProcessStartInfo(Environment.GetEnvironmentVariable("PROMPT_STARTUP_TEST_REAL"),"app-server --listen stdio://");
  info.UseShellExecute=false;info.CreateNoWindow=true;
  info.RedirectStandardInput=true;info.RedirectStandardOutput=true;info.RedirectStandardError=true;
  using(var child=Process.Start(info)) {
   var errors=Task.Factory.StartNew(()=>child.StandardError.ReadToEnd());
   child.StandardInput.WriteLine("{\"id\":1,\"method\":\"initialize\",\"params\":{\"clientInfo\":{\"name\":\"prompt_startup_regression\",\"version\":\"0.1.1\"},\"capabilities\":{\"experimentalApi\":false}}}");
   var response=Task.Factory.StartNew(()=>child.StandardOutput.ReadLine());
   if(!response.Wait(10000)){child.Kill();return 42;}
   string line=response.Result;
   child.StandardInput.Close();
   var drain=Task.Factory.StartNew(()=>child.StandardOutput.ReadToEnd());
   if(!child.WaitForExit(10000)){child.Kill();return 43;}
   if(child.ExitCode!=0||line==null||!line.Contains("\"result\"")){Console.Error.WriteLine(errors.Result);return 44;}
   File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"initialize.json"),line);
  }
  return 0;
 }
}
''', encoding='utf-8')
package = run / '实验包'
package.mkdir()
script = package / 'Start-PromptHelper.ps1'
shutil.copyfile(ROOT / 'tools' / 'prompt-proxy' / script.name, script)
(package / 'prompt-proxy.exe').touch()
(package / 'explorer-prompts.js').touch()
csc = pathlib.Path(os.environ['WINDIR']) / 'Microsoft.NET' / 'Framework64' / 'v4.0.30319' / 'csc.exe'
subprocess.run([str(csc), '/nologo', '/target:exe', '/out:' + str(package / 'code-codex.exe'), str(stub)], check=True, capture_output=True)
keys = ['CODEX_CLI_PATH', 'CODEX_APP_SERVER_FORCE_CLI', 'CODEX_APP_SERVER_USE_LOCAL_DAEMON', 'CODEX_ELECTRON_USER_DATA_PATH', 'CODEX_HOME', 'CODEX_SQLITE_HOME']
env = dict(os.environ, PROMPT_STARTUP_TEST_REAL=str(official))
for key in keys:
    env[key] = 'startup-test-original-' + key
wrapper = run / 'check.ps1'
wrapper.write_text('''$ErrorActionPreference='Stop'
# Stub only desktop launch and endpoint availability. The core substitute below
# still initializes the genuine official App Server with the actual environment.
function Get-CimInstance { @() }
function Start-Process {
 param($FilePath,$ArgumentList,[switch]$PassThru,[switch]$NoNewWindow)
 if(-not $NoNewWindow){throw 'Direct inherited-environment process creation required'}
 if($env:CODEX_CLI_PATH -notlike '*prompt-proxy.exe'){throw 'Proxy override not present at host launch'}
 if($env:CODEX_APP_SERVER_FORCE_CLI -ne '1'){throw 'CLI transport not forced at host launch'}
 if(($ArgumentList -join ' ') -notmatch '--remote-debugging-port='){throw 'Host debug argument missing'}
 if($FilePath -notlike '*WindowsApps*chatgpt-desktop.exe'){throw 'Expected official desktop execution alias'}
 $p=[PSCustomObject]@{Id=12345;HasExited=$true};$p|Add-Member -MemberType ScriptMethod -Name Refresh -Value {};return $p
}
function Invoke-RestMethod { [PSCustomObject]@{webSocketDebuggerUrl='ws://127.0.0.1/fixture'} }
$original=@{}
foreach($key in @('CODEX_CLI_PATH','CODEX_APP_SERVER_FORCE_CLI','CODEX_APP_SERVER_USE_LOCAL_DAEMON','CODEX_ELECTRON_USER_DATA_PATH','CODEX_HOME','CODEX_SQLITE_HOME')){$original[$key]=[Environment]::GetEnvironmentVariable($key,'Process')}
& (Join-Path $PSScriptRoot '实验包\\Start-PromptHelper.ps1')
foreach($key in $original.Keys){if([Environment]::GetEnvironmentVariable($key,'Process') -cne $original[$key]){throw "Environment not restored: $key"}}
''', encoding='utf-8-sig')
def launch():
    return subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(wrapper)], env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')

# The original defective script must fail this test for the intended reason.
fixed = script.read_text(encoding='utf-8-sig')
old = fixed.replace('New-Item -ItemType Directory -Force $taskHome | Out-Null', '').replace('New-Item -ItemType Directory -Force $taskSqlite | Out-Null', '')
script.write_text(old, encoding='utf-8-sig')
negative = launch()
assert negative.returncode != 0 and 'ISOLATED_DIRECTORIES_MISSING' in negative.stderr, negative
script.write_text(fixed, encoding='utf-8-sig')
positive = launch()
assert positive.returncode == 0, positive.stderr
reply = json.loads((package / 'initialize.json').read_text(encoding='utf-8-sig'))
assert pathlib.Path(reply['result']['codexHome']) == package / 'codex-home', reply
config = json.loads((package / 'proxy-config.json').read_text(encoding='utf-8-sig'))
assert pathlib.Path(config['dataRoot']) == package / 'data'
sentinel = package / 'codex-home' / 'keep.txt'
sentinel.write_text('keep existing isolated state', encoding='utf-8')
repeat = launch()
assert repeat.returncode == 0, repeat.stderr
assert sentinel.read_text(encoding='utf-8') == 'keep existing isolated state'
result = {'passed': 5, 'failed': 0, 'checks': [
    'original missing-directory defect is detected',
    'fresh package creates isolated home and sqlite before child startup',
    'genuine App Server initializes in the prepared isolated home',
    'alias receives proxy environment; verified attach is requested; six overrides restored',
    'repeated startup preserves existing isolated state'],
    'modelTurnsSent': 0, 'desktopWindowsOpenedOrClosed': 0}
(OUT / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(result, ensure_ascii=False))
