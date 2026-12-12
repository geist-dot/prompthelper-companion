"""Isolated stdio tests: fake backend for exact wire capture, then real backend without turns."""
import json, os, pathlib, shutil, subprocess, tempfile, threading, queue, uuid

ROOT=pathlib.Path(__file__).resolve().parents[1]
CSC=pathlib.Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
REAL=pathlib.Path(r'C:\Program Files\WindowsApps\OpenAI.Codex_26.1120.6357.0_x64__2p2nqsd0c76g0\app\resources\codex.exe')
if not REAL.exists():
 candidates=sorted(pathlib.Path(r'C:\Program Files\WindowsApps').glob('OpenAI.Codex_*_x64__2p2nqsd0c76g0/app/resources/codex.exe'),reverse=True)
 if candidates: REAL=candidates[0]
OUT=ROOT/'artifacts/prompt-proxy-test';OUT.mkdir(parents=True,exist_ok=True)
subprocess.run([str(CSC),'/nologo','/codepage:65001','/target:exe','/r:System.Web.Extensions.dll','/out:'+str(OUT/'proxy.exe'),str(ROOT/'tools/prompt-proxy/PromptProxy.cs')],check=True)
if os.environ.get('PROMPT_TEST_PACKAGED_PROXY'):
 shutil.copyfile(ROOT.parent/'package/prompt-proxy.exe',OUT/'proxy.exe')
fake='''using System;using System.Web.Script.Serialization;using System.Collections.Generic;class Fake {static void Main(){Console.InputEncoding=new System.Text.UTF8Encoding(false);Console.OutputEncoding=new System.Text.UTF8Encoding(false);var j=new JavaScriptSerializer{MaxJsonLength=32000000};string s;while((s=Console.ReadLine())!=null){var r=j.Deserialize<Dictionary<string,object>>(s);if(!r.ContainsKey("id"))continue;var method=(string)r["method"];object result=method=="thread/start"?(object)new{thread=new{id="fixture-"+Guid.NewGuid().ToString("N"),originator=((Dictionary<string,object>)r["params"]).ContainsKey("fixtureUnknownOrigin")?null:"Codex Desktop"},request=r["params"]}:new{request=r.ContainsKey("params")?r["params"]:null};Console.WriteLine(j.Serialize(new{id=r["id"],result=result}));}}}'''
(OUT/'fake.cs').write_text(fake,encoding='utf8');subprocess.run([str(CSC),'/nologo','/target:exe','/r:System.Web.Extensions.dll','/out:'+str(OUT/'fake.exe'),str(OUT/'fake.cs')],check=True)
data=OUT/('data-'+uuid.uuid4().hex[:10]);data.mkdir()
shutil.copyfile(ROOT/'packages/explorer-ui/src/features/prompt-profiles/native-blocks.json',data/'native-blocks.json')
def configure(real): (OUT/'proxy-config.json').write_text(json.dumps({'realExecutable':str(real),'dataRoot':str(data)}),encoding='utf8')
class RPC:
 def __init__(self,real,env=None):
  configure(real);self.p=subprocess.Popen([str(OUT/'proxy.exe'),'app-server','--listen','stdio://'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=open(OUT/'backend-stderr.log','w',encoding='utf8'),encoding='utf8',env=env,bufsize=1);self.q=queue.Queue();self.serial=0
  def pump():
   for line in self.p.stdout:
    try:self.q.put(json.loads(line))
    except Exception:self.q.put({'bad':line})
  threading.Thread(target=pump,daemon=True).start()
 def call(self,method,params=None):
  self.serial+=1;rid=self.serial;self.p.stdin.write(json.dumps({'id':rid,'method':method,'params':params or {}},ensure_ascii=False)+'\n');self.p.stdin.flush()
  while True:
   v=self.q.get(timeout=20)
   if v.get('id')==rid:
    if 'error' in v:raise RuntimeError(v['error']['message'])
    return v.get('result')
 def close(self):
  self.p.stdin.close()
  try:self.p.wait(timeout=10)
  except subprocess.TimeoutExpired:self.p.terminate();self.p.wait(timeout=5)

checks=[]
rpc=RPC(OUT/'fake.exe')
try:
 assert rpc.call('prompt-helper/ping')['transport']=='stdio-final';checks.append('proxy is identified on the actual stdio wire')
 original={'model':'fixture','developerInstructions':'<app-context>\n### Non-technical UI\nOld UI\n### Other\nKeep\n</app-context>','approvalPolicy':'never','sandbox':'danger-full-access','config':{'untouched':['a',1,True]}}
 assert rpc.call('thread/start',original)['request']==original;checks.append('disabled passes native request unchanged')
 settings0=rpc.call('prompt-helper/settings.read')
 audit=next(p for p in settings0['profiles'] if p['id']=='builtin-audit')
 audit_base=json.loads((data/'native-blocks.json').read_text(encoding='utf8'))['auditBase']
 work=next(p for p in settings0['profiles'] if p['id']=='builtin-work')
 for profile, error in [(dict(audit,base=dict(audit['base'],text='tampered')), 'Built-in Audit profile cannot be modified'), (dict(audit,origin='work'), 'Built-in Audit profile cannot be modified'), (dict(audit,sandbox='workspace-write'), 'Built-in Audit profile cannot be modified'), (dict(audit,approvalPolicy='on-request'), 'Built-in Audit profile cannot be modified'), (dict(work,base=dict(work['base'],text='tampered')), 'Built-in profile instructions cannot be modified')]:
  try:rpc.call('prompt-helper/creation.reserve',{'profile':profile});raise AssertionError('tampered built-in profile accepted')
  except RuntimeError as e:assert error in str(e)
 checks.append('tampered built-in reservation profiles are rejected')
 early={'before':{'present':False,'serviceName':None},'after':{'present':False,'serviceName':None}}
 ticket=rpc.call('prompt-helper/creation.reserve',{'profile':audit,'earlyOrigin':early})['ticket']
 ar=rpc.call('thread/start',dict(original,developerInstructions='<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>'))
 atid=ar['thread']['id']
 for wire in (ar['request'],rpc.call('thread/resume',{'threadId':atid,'sandbox':'workspace-write','approvalPolicy':'on-request'})['request']):
  assert wire['baseInstructions']==audit_base and wire['sandbox']=='read-only' and wire['approvalPolicy']=='never'
 for override in ({'sandbox':'workspace-write'},{'approvalPolicy':'on-request'},{'sandboxPolicy':{'type':'workspaceWrite'}}):
  try:rpc.call('turn/start',dict(override,threadId=atid,input=[]));raise AssertionError('audit escalation forwarded')
  except RuntimeError as e:assert 'Audit thread is locked to read-only sandbox and never approval policy' in str(e)
 assert rpc.call('turn/start',{'threadId':atid,'sandboxPolicy':{'type':'readOnly'},'input':[]})['request']['threadId']==atid
 checks.append('audit profile locks new and resumed threads and rejects turn escalation')
 work=next(p for p in settings0['profiles'] if p['id']=='builtin-work')
 expected=json.loads((data/'native-blocks.json').read_text(encoding='utf8'))['workBase']
 for origin, service in [('codex', None), ('work', 'codex_work_desktop')]:
  early={'before':{'present':False,'serviceName':None},'after':{'present':service is not None,'serviceName':service}}
  reservation=rpc.call('prompt-helper/creation.reserve',{'profile':dict(work,origin=origin),'earlyOrigin':early})
  request=dict(original,developerInstructions=original['developerInstructions']+'<prompt-helper-reservation>'+reservation['ticket']+'</prompt-helper-reservation>')
  if service:request['serviceName']=service
  result=rpc.call('thread/start',request)
  assert result['request']['baseInstructions']==expected
  assert result['request']['developerInstructions']==original['developerInstructions']
  assert rpc.call('thread/resume',{'threadId':result['thread']['id']})['request']['baseInstructions']==expected
 checks.append('built-in Work text reaches new and resumed threads under either origin')
 settings=rpc.call('prompt-helper/settings.read');settings['enabled']=True;p=settings['profiles'][0];p['name']='写作 · 保留技术';p['base']={'mode':'replace','text':'CUSTOM 基础'};p['nontechnical']='off';p['writing']='on';rpc.call('prompt-helper/settings.write',{'settings':settings})
 try:rpc.call('thread/start',original);raise AssertionError('unreserved start passed')
 except RuntimeError as e:assert 'not reserved' in str(e)
 checks.append('unreserved/prewarm path cannot silently bypass a selected profile')
 reserve=rpc.call('prompt-helper/creation.reserve');request=dict(original);request['developerInstructions']+='\n<prompt-helper-reservation>'+reserve['ticket']+'</prompt-helper-reservation>'
 result=rpc.call('thread/start',request);tid=result['thread']['id'];wire=result['request'];assert wire['baseInstructions']=='CUSTOM 基础';assert 'Old UI' not in wire['developerInstructions'];assert '### Writing blocks' in wire['developerInstructions'];assert 'prompt-helper-reservation' not in wire['developerInstructions'];assert wire['sandbox']==original['sandbox'];assert wire['config']==original['config'];checks.append('final instructions transformed, metadata stripped, other fields preserved')
 assert rpc.call('prompt-helper/thread.profile',{'threadId':tid})['id']==p['id'];checks.append('binding is committed before success response is emitted')
 settings=rpc.call('prompt-helper/settings.read');settings['profiles'][0]['base']['text']='NEW';rpc.call('prompt-helper/settings.write',{'settings':settings});resumed=rpc.call('thread/resume',{'threadId':tid})['request'];assert resumed['baseInstructions']=='CUSTOM 基础';assert '### Other\nKeep' in resumed['developerInstructions'];checks.append('resume pins original scheme and retains omitted native context')
 unknown={'threadId':'old-thread','baseInstructions':'native'};assert rpc.call('thread/resume',unknown)['request']==unknown;checks.append('existing unbound chats unchanged')
 turn={'threadId':tid,'model':'changed-model','input':[]};assert rpc.call('turn/start',turn)['request']==turn;checks.append('turn/model/permission protocol remains untouched')
 capture=rpc.call('prompt-helper/capture.read');assert capture['outcome']=='returned';checks.append('capture reports actual returned request')
finally:rpc.close()

# Exercise developer replacement on the exact forwarded request and pinned resume.
rpc=RPC(OUT/'fake.exe')
try:
 settings=rpc.call('prompt-helper/settings.read');p=settings['profiles'][0]
 p['base']={'mode':'native','text':''};p['developer']={'mode':'replace','text':'DEV-REPLACE-TEST'};p['nontechnical']='native';p['writing']='native'
 rpc.call('prompt-helper/settings.write',{'settings':settings})
 ticket=rpc.call('prompt-helper/creation.reserve')['ticket']
 request={'baseInstructions':'BASE-UNCHANGED','developerInstructions':'ORIGINAL-CLIENT-CONTEXT<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>','sandbox':'read-only'}
 response=rpc.call('thread/start',request);tid=response['thread']['id'];wire=response['request']
 assert wire['baseInstructions']=='BASE-UNCHANGED' and wire['developerInstructions']=='DEV-REPLACE-TEST' and wire['sandbox']=='read-only'
 capture=rpc.call('prompt-helper/capture.read');assert capture['outcome']=='returned' and capture['after']['developerInstructions']=='DEV-REPLACE-TEST'
 checks.append('developer replacement forwards exactly the configured text while preserving base and sandbox')
 settings['profiles'][0]['developer']['text']='NEW-DEFAULT';rpc.call('prompt-helper/settings.write',{'settings':settings})
 rpc.close();rpc=RPC(OUT/'fake.exe')
 assert rpc.call('thread/resume',{'threadId':tid})['request']['developerInstructions']=='DEV-REPLACE-TEST'
 checks.append('developer replacement remains pinned after profile edit and proxy restart')
 settings['profiles'][0]['developer']['text']='';rpc.call('prompt-helper/settings.write',{'settings':settings})
 ticket=rpc.call('prompt-helper/creation.reserve')['ticket']
 response=rpc.call('thread/start',{'developerInstructions':'old<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>'})
 assert response['request']['developerInstructions']==''
 checks.append('empty developer replacement explicitly clears the field')
finally:rpc.close()

# A dedicated draft reserves its own selected snapshot even when the old
# global enable switch is off; it must not change the global selection.
rpc=RPC(OUT/'fake.exe')
try:
 settings=rpc.call('prompt-helper/settings.read');settings['enabled']=False
 p=dict(settings['profiles'][0]);p['name']='Dedicated selection';p['base']={'mode':'replace','text':'DRAFT-ONLY'}
 rpc.call('prompt-helper/settings.write',{'settings':settings})
 ticket=rpc.call('prompt-helper/creation.reserve',{'profile':p})['ticket']
 r=rpc.call('thread/start',{'baseInstructions':'native','developerInstructions':'<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>'})
 assert r['request']['baseInstructions']=='DRAFT-ONLY'
 assert rpc.call('prompt-helper/thread.profile',{'threadId':r['thread']['id']})['name']=='Dedicated selection'
 assert rpc.call('prompt-helper/settings.read')['enabled'] is False
 checks.append('dedicated draft reserves its own profile without modifying global defaults')
finally:rpc.close()

# The renderer reports its pre-planning choice; the stdio boundary records
# what it actually sees without claiming to have observed the search planner.
rpc=RPC(OUT/'fake.exe')
try:
 settings=rpc.call('prompt-helper/settings.read');p=dict(settings['profiles'][0]);p['origin']='work'
 work_early={'before':{'present':False,'serviceName':None},'after':{'present':True,'serviceName':'codex_work_desktop'}}
 ticket=rpc.call('prompt-helper/creation.reserve',{'profile':p,'earlyOrigin':work_early})['ticket']
 response=rpc.call('thread/start',{'serviceName':'codex_work_desktop','developerInstructions':'<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>'})
 tid=response['thread']['id'];capture=rpc.call('prompt-helper/capture.read')
 assert capture['origin']['choice']=='work' and capture['origin']['creationInput']==work_early
 assert capture['origin']['wireServiceName']=={'present':True,'value':'codex_work_desktop'}
 assert rpc.call('prompt-helper/thread.profile',{'threadId':tid})['origin']=='work'
 rpc.call('thread/resume',{'threadId':tid});assert rpc.call('prompt-helper/capture.read')['origin']['choice']=='work'
 checks.append('origin snapshot and early/final evidence survive through binding and resume')
 try:rpc.call('prompt-helper/creation.reserve',{'profile':p});raise AssertionError('explicit work origin accepted without early evidence')
 except RuntimeError as e:assert 'requires early creation evidence' in str(e)
 ticket=rpc.call('prompt-helper/creation.reserve',{'profile':p,'earlyOrigin':work_early})['ticket']
 try:rpc.call('thread/start',{'serviceName':'codex_desktop','developerInstructions':'<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>'});raise AssertionError('wrong wire origin accepted')
 except RuntimeError as e:assert 'source differs' in str(e)
 checks.append('explicit origin without early evidence or mismatched wire service is rejected')
 p['origin']='codex'
 absent={'present':False,'serviceName':None}
 for fields,observed in [({'serviceName':1},'non-string'),({'serviceName':'codex_work_desktop'},'"codex_work_desktop"')]:
  ticket=rpc.call('prompt-helper/creation.reserve',{'profile':p,'earlyOrigin':{'before':absent,'after':absent}})['ticket']
  try:rpc.call('thread/start',dict(fields,developerInstructions='<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>'));raise AssertionError('mismatched source forwarded')
  except RuntimeError as e:assert 'serviceName='+observed+'. thread/start was not forwarded' in str(e)
 checks.append('rejected starts identify the observed source and immediately release their reservation')
 ticket=rpc.call('prompt-helper/creation.reserve',{'profile':p,'earlyOrigin':{'before':absent,'after':absent}})['ticket']
 try:rpc.call('thread/start',{'fixtureUnknownOrigin':True,'developerInstructions':'<prompt-helper-reservation>'+ticket+'</prompt-helper-reservation>'});raise AssertionError('unconfirmed backend origin accepted')
 except RuntimeError as e:assert 'did not confirm' in str(e)
 rejected=rpc.call('prompt-helper/capture.read')
 assert rejected['outcome']=='origin_unconfirmed' and rpc.call('prompt-helper/thread.profile',{'threadId':rejected['threadId']}) is None
 checks.append('missing backend origin blocks the first turn and leaves the created thread unbound')
 try:rpc.call('prompt-helper/creation.reserve',{'profile':p,'earlyOrigin':work_early});raise AssertionError('invalid early ordinary origin accepted')
 except RuntimeError as e:assert 'must be absent' in str(e)
 p['origin']='bogus'
 try:rpc.call('prompt-helper/creation.reserve',{'profile':p});raise AssertionError('invalid origin accepted')
 except RuntimeError as e:assert 'Invalid profile origin' in str(e)
 checks.append('mismatched early ordinary origin and invalid profile origin are rejected')
finally:rpc.close()

# Use the genuine installed backend in a disposable CODEX_HOME. Never call turn/start.
if REAL.exists():
 realdata=OUT/'real-home';realdata.mkdir(exist_ok=True);env=dict(os.environ,CODEX_HOME=str(realdata),CODEX_SQLITE_HOME=str(realdata/'sqlite'));env.pop('CODEX_CLI_PATH',None)
 # Desktop bootstrap invokes these without an RPC stream. Output must remain
 # byte-identical even when our own parent has redirected Windows pipe handles.
 configure(REAL)
 for args in (['--version'],['app-server','--print-startup-config']):
  direct=subprocess.run([str(REAL),*args],input=b'',capture_output=True,env=env,timeout=30)
  delegated=subprocess.run([str(OUT/'proxy.exe'),*args],input=b'',capture_output=True,env=env,timeout=30)
  assert direct.returncode==delegated.returncode==0,(args,direct.returncode,delegated.returncode)
  assert direct.stdout==delegated.stdout,(args,'delegated CLI output differs')
  checks.append('genuine non-RPC CLI output preserved: '+' '.join(args))
 rpc=RPC(REAL,env)
 try:
  rpc.call('initialize',{'clientInfo':{'name':'prompt_helper_verification','version':'0.1.0'},'capabilities':{'experimentalApi':True}})
  settings=rpc.call('prompt-helper/settings.read');settings['enabled']=True;settings['profiles'][0]['base']={'mode':'replace','text':'NEW'};settings['profiles'][0]['developer']={'mode':'replace','text':'REAL-DEVELOPER-REPLACE-TEST'};rpc.call('prompt-helper/settings.write',{'settings':settings});p=settings['profiles'][0]
  reserved=rpc.call('prompt-helper/creation.reserve')
  actual=rpc.call('thread/start',{'model':'gpt-6.1-terra','approvalPolicy':'never','sandbox':'read-only','cwd':str(realdata),'baseInstructions':'native','developerInstructions':'<app-context>\n### Other\nKeep\n</app-context>\n<prompt-helper-reservation>'+reserved['ticket']+'</prompt-helper-reservation>'})
  tid=actual['thread']['id'];assert rpc.call('prompt-helper/thread.profile',{'threadId':tid})['id']==p['id'];checks.append('genuine backend accepts transformed thread/start with no model turn')
  capture=rpc.call('prompt-helper/capture.read');assert capture['outcome']=='returned' and capture['after']['developerInstructions']=='REAL-DEVELOPER-REPLACE-TEST';checks.append('genuine backend accepts developer replacement and capture records returned request')
  rpc.call('thread/inject_items',{'threadId':tid,'items':[{'type':'message','role':'user','content':[{'type':'input_text','text':'Offline transport verification only; no inference requested.'}]}]})
  rpc.close();rpc=RPC(REAL,env);rpc.call('initialize',{'clientInfo':{'name':'prompt_helper_verification','version':'0.1.0'},'capabilities':{'experimentalApi':True}})
  rpc.call('thread/resume',{'threadId':tid});checks.append('genuine backend accepts pinned thread/resume with no model turn')
  capture=rpc.call('prompt-helper/capture.read');assert capture['after']['developerInstructions']=='REAL-DEVELOPER-REPLACE-TEST';checks.append('genuine backend resumes with pinned developer replacement')
  found=[]
  for file in (realdata/'sessions').rglob('*.jsonl'):
   for line in file.open(encoding='utf8'):
    item=json.loads(line)
    if item.get('type')=='session_meta' and item['payload'].get('id')==tid:found.append(item['payload'].get('base_instructions'))
  assert found and found[0]['text']=='NEW' and found[0]['provenance']['type']=='custom';checks.append('genuine backend persists the replacement as custom base instructions')
  source_observations=[]
  for choice,fields in [('codex',{}),('codex',{'serviceName':None}),('codex',{'serviceName':'codex_desktop'}),('work',{'serviceName':'codex_work_desktop'})]:
   service=fields.get('serviceName')
   profile=dict(p);profile['origin']=choice
   after={'present':False,'serviceName':None} if choice=='codex' else {'present':True,'serviceName':service}
   reservation=rpc.call('prompt-helper/creation.reserve',{'profile':profile,'earlyOrigin':{'before':{'present':False,'serviceName':None},'after':after}})
   response=rpc.call('thread/start',{'model':'gpt-6.1-terra','approvalPolicy':'never','sandbox':'read-only','cwd':str(realdata),**fields,'developerInstructions':'<prompt-helper-reservation>'+reservation['ticket']+'</prompt-helper-reservation>'})
   cap=rpc.call('prompt-helper/capture.read');assert cap['origin']['choice']==choice and cap['origin']['wireServiceName']=={'present':'serviceName' in fields,'value':service}
   created_tid=response['thread']['id'];created_origin=response['thread'].get('originator')
   expected_origin='Codex Desktop' if choice=='codex' else 'codex_work_desktop'
   assert created_origin==expected_origin,(choice,created_origin)
   rpc.call('thread/inject_items',{'threadId':created_tid,'items':[{'type':'message','role':'user','content':[{'type':'input_text','text':'Offline origin verification only.'}]}]})
   rpc.close();rpc=RPC(REAL,env);rpc.call('initialize',{'clientInfo':{'name':'prompt_helper_verification','version':'0.1.0'},'capabilities':{'experimentalApi':True}})
   resumed=rpc.call('thread/resume',{'threadId':created_tid});resumed_origin=resumed['thread'].get('originator')
   assert resumed_origin==created_origin and rpc.call('prompt-helper/thread.profile',{'threadId':created_tid})['origin']==choice
   source_observations.append({'choice':choice,'wireServiceName':cap['origin']['wireServiceName'],'returnedOriginator':created_origin,'resumedOriginator':resumed_origin})
  (OUT/'origin-observations.json').write_text(json.dumps(source_observations,indent=2),encoding='utf8')
  checks.append('genuine backend retains both returned originators after proxy/backend restart without a model turn')
 finally:rpc.close()
result={'passed':len(checks),'failed':0,'checks':checks,'modelTurnsSent':0};(OUT/'result.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8');print(json.dumps(result,ensure_ascii=True))
