// Offline contract check of two specific installed factories. They run only in
// a restricted VM with synthetic validators/data, never inside the user's app.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
const archive=String.raw`C:\Program Files\WindowsApps\OpenAI.Codex_26.1120.6357.0_x64__2p2nqsd0c76g0\app\resources\app.asar`;
const fd=fs.openSync(archive,'r');
function readAt(offset,length){const b=Buffer.alloc(length);fs.readSync(fd,b,0,length,offset);return b;}
const header=readAt(0,16),base=8+header.readUInt32LE(4),tree=JSON.parse(readAt(16,header.readUInt32LE(12)).toString());
function asset(parts){let n=tree;for(const p of parts)n=n.files[p];return readAt(base+Number(n.offset),n.size).toString();}
function extract(assetText,id){const start=assetText.indexOf(id+'(');assert(start>=0,'missing factory '+id);const rest=assetText.slice(start),end=/\},[A-Za-z0-9_$]{4}\([^)]*\)\{/.exec(rest.slice(id.length+4));assert(end,'missing factory boundary '+id);return rest.slice(0,id.length+4+end.index+1);}
const factories={
  keys:extract(asset(['webview','assets','348410.f0081c7d18.js']),'HI9o'),
  parser:extract(asset(['webview','assets','async','976185.d6427dfaa7.js']),'ZRtB'),
};fs.closeSync(fd);
class Schema {
  constructor(check){this.check=check;} min(){return this;} startsWith(){return this;} transform(){return this;}
  optional(){const old=this.check;this.check=v=>v===undefined||old(v);return this;} catch(){return this;}
  safeParse(v){return this.check(v)?{data:v}:{data:undefined};}
}
const z={YjP:()=>new Schema(v=>typeof v==='string'),aig:()=>new Schema(v=>typeof v==='number'),YOg:s=>new Schema(v=>Array.isArray(v)&&v.every(x=>s.check(x))),Ikc:shape=>new Schema(v=>!!v&&typeof v==='object'&&Object.entries(shape).every(([k,s])=>s.check(v[k]))),euz:expected=>new Schema(v=>v===expected),g1P:()=>new Schema(v=>!!v&&typeof v==='object'&&!Array.isArray(v)),L5J:()=>new Schema(()=>true)};
function loadFactory(text){const fn=new vm.Script('(function '+text+')').runInNewContext({}, {timeout:1000});const out={};const req=id=>id==='ASxG'?z:id==='fqor'?{N:v=>v}:id==='ZIaK'?{JH:v=>v}:(()=>{throw Error('Unexpected dependency '+id)})();req.j='348410';req.d=(target,getters={},values={})=>{for(const [key,get] of Object.entries(getters))Object.defineProperty(target,key,{enumerable:true,get});for(const [key,value] of Object.entries(values))Object.defineProperty(target,key,{enumerable:true,value});};fn({},out,req);return {fn,out};}
const realKeys=loadFactory(factories.keys),realParser=loadFactory(factories.parser);
assert.equal(realKeys.out.Q2.LOCAL_PROJECTS,'local-projects');
const {checkedNewChatHost}=await import(pathToFileURL(resolve('artifacts/native-new-chat/adapter.mjs')));
const projects={'fixture-project':{id:'fixture-project',name:'Fixture',rootPaths:['C:/fixture'],createdAt:1,updatedAt:1}};
const runtime={m:{keys:realKeys.fn,parser:realParser.fn,g:function(){'get-global-state';'Global state is unavailable'},n:function(){'startNewConversation';'activeProject';'prepareNavigation'},r:function(){'AppNavigationSignalBridge is missing';'navigateToLocalConversation'},a:function(){'THREAD_PROJECT_ASSIGNMENTS';'projectKind';'rootPaths'},l:function(){'backKey';'forwardKey';'pathname';'search'},d:function(){'clientNewThreadId';'draftThreadLocationId'},k:function(){'new-conversation';'panel-new-conversation'}},c:{keys:{exports:realKeys.out},parser:{exports:realParser.out},g:{exports:{Ts:async()=>({value:projects})}},n:{exports:{startNewConversation:()=>{}}},r:{exports:{gM:'route'}},a:{exports:{Gm:'assignment',Gt:'selected'}},l:{exports:{x2:'location'}},d:{exports:{RH:'draft'}},k:{exports:{w9:()=> 'new-conversation'}}}};
const h=checkedNewChatHost(runtime,{appActions:{runInPrimaryWindow:async()=>{}}},new Map());assert.equal((await h.projects())[0].name,'Fixture');
console.log('Installed ASAR key and parser factories passed semantic discovery in an isolated VM with synthetic dependencies; no real host was opened.');
