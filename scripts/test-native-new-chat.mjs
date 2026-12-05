import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdir} from 'node:fs/promises';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const {build}=createRequire(process.env.PROMPT_BUILD_DEPS+'/package.json')('esbuild');
await mkdir('artifacts/native-new-chat',{recursive:true});
const out=resolve('artifacts/native-new-chat/adapter.mjs');
await build({entryPoints:['packages/explorer-ui/src/features/prompt-profiles/native-new-chat.ts'],bundle:true,platform:'node',format:'esm',outfile:out});
const {checkedNewChatHost}=await import(pathToFileURL(out));
const projects={p1:{id:'p1',name:'Project one',rootPaths:['C:/one'],createdAt:1,updatedAt:1},p2:{id:'p2',name:'Project two',rootPaths:['D:/two'],createdAt:1,updatedAt:1}};
let draftId='draft-old',pathname='/local/thread-1',locationKey='old-route',routeProject,selectedProject={type:'local',projectId:'p1'},navigationBehavior='accept';const calls=[],actions=new Map(),scope={get(atom,key){return atom==='route'?{pathname}:atom==='location'?{key:locationKey,pathname,state:routeProject?{project:routeProject}:{}}:atom==='selected'?selectedProject:atom==='assignments'?{'thread-1':{projectKind:'local',projectId:'p1'}}:atom==='draft'&&key==='new-conversation'?draftId:null}};
const projectParser=function(input){const schema={safeParse:v=>({data:v&&typeof v.id==='string'&&typeof v.name==='string'&&Array.isArray(v.rootPaths)&&v.rootPaths.every(x=>typeof x==='string')&&typeof v.createdAt==='number'&&typeof v.updatedAt==='number'?v:undefined})};return Object.fromEntries(Object.entries(input??{}).flatMap(([id,v])=>{const r=schema.safeParse(v).data;return r?[[id,r]]:[]}));};
const runtime={m:{
  movedGlobal:function(){'get-global-state';'Global state is unavailable'},
  DBCl:function(){'aggregation barrel; no project strings'},
  movedKeys:function(){'LOCAL_PROJECTS';'WORKSPACE_ROOT_OPTIONS'},
  movedParser:function(){'rootPaths';'safeParse';'Object.fromEntries';'createdAt';'updatedAt'},
  movedNav:function(){'startNewConversation';'activeProject';'prepareNavigation'},
  movedRoute:function(){'AppNavigationSignalBridge is missing';'navigateToLocalConversation'},
  movedAssignments:function(){'THREAD_PROJECT_ASSIGNMENTS';'projectKind';'rootPaths'},
  movedLocation:function(){'backKey';'forwardKey';'pathname';'search'},
  movedDrafts:function(){'clientNewThreadId';'draftThreadLocationId'},movedKeys2:function(){'new-conversation';'panel-new-conversation'},
},c:{
  movedGlobal:{exports:{Ts:async key=>{assert.equal(key,'local-projects');return {value:projects}}}},
  DBCl:{exports:{other:'irrelevant'}},
  movedKeys:{exports:{arbitraryName:{LOCAL_PROJECTS:'local-projects'}}},movedParser:{exports:{arbitraryName:projectParser}},
  movedNav:{exports:{startNewConversation:(s,opts)=>{calls.push({s,activeProject:opts.activeProject,freshDraft:opts.freshDraft});if(navigationBehavior!=='decline')opts.onNavigate();if(navigationBehavior==='accept'){draftId='draft-1';pathname='/';locationKey='new-route';selectedProject={type:'local',projectId:opts.activeProject.projectId};}if(navigationBehavior==='wrong-route'){draftId='draft-other';pathname='/local/thread-1';}if(navigationBehavior==='wrong-project'){draftId='draft-wrong-project';pathname='/';locationKey='another-route';selectedProject={type:'local',projectId:'p2'};}if(navigationBehavior==='route-project'){draftId='draft-route-project';pathname='/';locationKey='route-with-project';routeProject={type:'local',projectId:opts.activeProject.projectId};}}}},
  movedRoute:{exports:{gM:'route'}},movedAssignments:{exports:{Gm:'assignments',Gt:'selected'}},movedLocation:{exports:{x2:'location'}},
  movedDrafts:{exports:{RH:'draft'}},movedKeys2:{exports:{w9:()=> 'new-conversation'}},
}};
const service={appActions:{runInPrimaryWindow:async({action})=>actions.get(action.type)(action,{scope})}};
const host=checkedNewChatHost(runtime,service,actions);
assert.deepEqual(await host.projects(),[{id:'p1',name:'Project one',roots:['C:/one']},{id:'p2',name:'Project two',roots:['D:/two']}]);
assert.deepEqual(await host.current(),{threadId:'thread-1',projectId:'p1'});
assert.equal(await host.open('p2'),'draft-1');
assert.deepEqual(calls,[{s:scope,activeProject:{projectKind:'local',projectId:'p2'},freshDraft:true}]);assert.equal(actions.size,0);
await assert.rejects(()=>host.open('deleted'),/Selected project unavailable/);assert.equal(calls.length,1);
navigationBehavior='decline';await assert.rejects(()=>host.open('p1'),/Native new draft not confirmed/);assert.equal(actions.size,0);
navigationBehavior='unchanged';await assert.rejects(()=>host.open('p1'),/Native new draft not confirmed/);assert.equal(actions.size,0);
navigationBehavior='wrong-route';await assert.rejects(()=>host.open('p1'),/Native new draft route or project unconfirmed/);assert.equal(actions.size,0);
navigationBehavior='wrong-project';await assert.rejects(()=>host.open('p1'),/Native new draft route or project unconfirmed/);assert.equal(actions.size,0);
navigationBehavior='route-project';assert.equal(await host.open('p1'),'draft-route-project');
const broken={...runtime,c:{...runtime.c,movedNav:undefined}};
assert.throws(()=>checkedNewChatHost(broken,service,actions),/Native capability unavailable: new-chat-module; matches=0/);
const duplicate={m:{...runtime.m,secondKeys:runtime.m.movedKeys},c:{...runtime.c,secondKeys:{exports:{other:{LOCAL_PROJECTS:'local-projects'}}}}};
assert.throws(()=>checkedNewChatHost(duplicate,service,actions),/local-project-key; matches=2/);
const duplicateSame={m:{...runtime.m,secondKeys:runtime.m.movedKeys},c:{...runtime.c,secondKeys:{exports:{other:runtime.c.movedKeys.exports.arbitraryName}}}};
assert(checkedNewChatHost(duplicateSame,service,actions));
const duplicateNav={m:{...runtime.m,secondNav:runtime.m.movedNav},c:{...runtime.c,secondNav:{exports:{startNewConversation:()=>{}}}}};
assert.throws(()=>checkedNewChatHost(duplicateNav,service,actions),/new-chat-module; matches=2/);
let unread=0;const irrelevant={m:{...runtime.m,unknown:function(){'unrelated'}},c:{...runtime.c,unknown:{exports:Object.defineProperty({},'danger',{enumerable:true,get(){unread++;throw Error('unexpected getter');}})}}};
assert(checkedNewChatHost(irrelevant,service,actions));assert.equal(unread,0);
const badParser={m:{...runtime.m},c:{...runtime.c,movedParser:{exports:{arbitraryName:function(input){const safeParse=()=>({data:{}});return Object.fromEntries(Object.entries(input??{}).map(([k])=>[k,safeParse().data]));}}}}};
assert.throws(()=>checkedNewChatHost(badParser,service,actions),/local-project-parser; invalid probe/);
let parserSideEffect=0;const evilParser=function(input){parserSideEffect++;const safeParse=()=>({data:{}});return Object.fromEntries(Object.entries(input??{}).map(([k])=>[k,safeParse().data]));};
const ambiguousParser={m:{...runtime.m,secondParser:runtime.m.movedParser},c:{...runtime.c,secondParser:{exports:{parser:evilParser}}}};
assert.throws(()=>checkedNewChatHost(ambiguousParser,service,actions),/local-project-parser; matches=2/);assert.equal(parserSideEffect,0);
let matchedGetterCalls=0;const matchedGetter={m:{...runtime.m,secondKeys:runtime.m.movedKeys},c:{...runtime.c,secondKeys:{exports:Object.defineProperty({},'unsafe',{enumerable:true,get(){matchedGetterCalls++;throw Error('unexpected getter');}})}}};
assert(checkedNewChatHost(matchedGetter,service,actions));assert.equal(matchedGetterCalls,0);
projects.p1.rootPaths=[];await assert.rejects(()=>host.projects(),/Project roots unavailable/);
console.log('Native new-chat bridge: semantic discovery, split exports, ID drift, ambiguity and project validation passed; fixture only.');
