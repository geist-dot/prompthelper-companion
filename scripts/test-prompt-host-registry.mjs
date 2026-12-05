import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {build}=createRequire(process.env.PROMPT_BUILD_DEPS+'/package.json')('esbuild');
import {mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
const out=resolve('artifacts/prompt-host-registry');await mkdir(out,{recursive:true});
await build({entryPoints:['packages/explorer-ui/src/features/prompt-profiles/host-registry.ts'],bundle:true,platform:'node',format:'esm',outfile:resolve(out,'registry.mjs')});
const {resolveLocalRegistry}=await import(pathToFileURL(resolve(out,'registry.mjs')));
function fixture({lazy=true,modern=true,duplicate=false,brokenScope=false}={}){
 const actions=new Map();let warmed=!lazy,warmups=0;
 const registry={forHost(){return {}}};
 function getter(scope,host){const v=scope.get('manager');if(!v)throw Error('AppServerManager RPC is unavailable for hostId: '+host);return v.forHost(host);}
 const dispatch=async({action})=>{if(action.type==='app.appearance.get'){warmed=true;warmups++;return {mode:'dark'}}return actions.get(action.type)(action,{scope:brokenScope?null:{get(){return registry}}});};
 const service={appServerManagers:modern?()=>{}:{},executionHosts:modern?()=>{}:{},appActions:modern?Object.assign(()=>{},{runInPrimaryWindow:dispatch}):{runInPrimaryWindow:dispatch},...modern?{}:{clientCoordination:{}}};
 const namespaces={initial:{getter},shared:{service,...duplicate?{other:{...service}}:{}},actions:()=>warmed?{appActionRegistry:actions}:{dispatcher:async()=>{}}};
 const profile={initial:'initial',shared:'shared',actions:['actions#cc-host=actions']};
 const load=async p=>p.startsWith('actions')?namespaces.actions():namespaces[p];
 return {actions,registry,profile,load,get warmups(){return warmups}};
}
let passed=0;
for(const modern of [true,false]){const f=fixture({modern});assert.equal(await resolveLocalRegistry(f.profile,f.load),f.registry);assert.equal(f.warmups,1);assert.equal(f.actions.size,0);passed++;}
const duplicate=fixture({duplicate:true});await assert.rejects(()=>resolveLocalRegistry(duplicate.profile,duplicate.load),/stage=app-services; matches=2/);passed++;
const broken=fixture({brokenScope:true});await assert.rejects(()=>resolveLocalRegistry(broken.profile,broken.load),/stage=action-scope/);assert.equal(broken.actions.size,0);passed++;
const absent=fixture();await assert.rejects(()=>resolveLocalRegistry(absent.profile,async p=>p==='initial'?{}:absent.load(p)),/stage=manager-getter; matches=0/);passed++;
const unavailable=fixture();await assert.rejects(()=>resolveLocalRegistry(unavailable.profile,async p=>p.startsWith('actions')?{}:unavailable.load(p)),/stage=action-registry-after-warmup; matches=0/);passed++;
const result={passed,failed:0,checks:['Callable services without clientCoordination and lazy registry','Legacy object services retained','Ambiguous services rejected','Temporary action cleaned after scope failure','Missing getter diagnosed','Missing registry after warmup diagnosed'],modelTurnsSent:0};await writeFile(resolve(out,'result.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
