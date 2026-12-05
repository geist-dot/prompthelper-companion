import {qualifyHostModules,loadHostNamespace,nativeAccountServices} from '../../../../../resources/account-host-capabilities.js';
import {findCodexNumberedRuntimes} from './host-discovery';

type Native=Record<string,any>;
export interface LocalProject {id:string;name:string;roots:string[]}
export interface NewChatHost {projects():Promise<LocalProject[]>; open(projectId:string):Promise<string>; current():Promise<{threadId:string;projectId:string}>}

// Inspect only already initialized modules. Module IDs are bundler details;
// identify definitions by their semantics and require each capability to be
// unique. Never execute an unloaded factory or select an ambiguous candidate.
export function checkedNewChatHost(runtime:Native,service:Native,actions:Map<string,any>):NewChatHost {
  const ids=Object.keys(runtime.c??{});if(ids.length>32768)throw Error('宿主模块过多 / Native module budget exceeded');
  const modules:{source:string;exports:Native}[]=[];let bytes=0;
  for(const id of ids){
    const factory=Object.getOwnPropertyDescriptor(runtime.m??{},id)?.value,cached=Object.getOwnPropertyDescriptor(runtime.c??{},id)?.value;
    if(typeof factory!=='function'||!cached?.exports||cached.error)continue;
    const source=Function.prototype.toString.call(factory);bytes+=source.length;if(bytes>64*1024*1024)throw Error('宿主模块过大 / Native module source budget exceeded');
    modules.push({source,exports:cached.exports});
  }
  function candidates(signatures:string[]):Native[]{return modules.filter(m=>signatures.every(s=>m.source.includes(s))).map(m=>m.exports);}
  function dataExportsOf(ns:Native):unknown[]{
    const descriptors=Object.getOwnPropertyDescriptors(ns);if(Object.keys(descriptors).length>512)throw Error('宿主导出过多 / Native export budget exceeded');
    // Project-key and parser definition modules expose data properties on the
    // inspected host. Do not execute arbitrary export getters during scanning.
    return Object.values(descriptors).filter(d=>d.enumerable&&Object.hasOwn(d,'value')).map(d=>d.value);
  }
  function unique(role:string,values:unknown[]):any {const found=[...new Set(values.filter(v=>v!==undefined&&v!==null))];if(found.length!==1)throw Error(`宿主能力不唯一或尚未就绪 / Native capability unavailable: ${role}; matches=${found.length}`);return found[0];}
  function exportRole(role:string,signatures:string[],key:string,predicate:(v:any)=>boolean):any {
    const ns=unique(role+'-module',candidates(signatures).filter(ns=>!!Object.getOwnPropertyDescriptor(ns,key)));
    const d=Object.getOwnPropertyDescriptor(ns,key)!;let value;try{value=d.get?d.get.call(ns):d.value;}catch{throw Error('宿主能力读取失败 / Native capability unavailable: '+role);}
    if(!predicate(value))throw Error('宿主能力格式无效 / Native capability unavailable: '+role);return value;
  }
  const globalRead=exportRole('global-read',['get-global-state','Global state is unavailable'],'Ts',v=>typeof v==='function');
  const navigation=exportRole('new-chat',['startNewConversation','activeProject','prepareNavigation'],'startNewConversation',v=>typeof v==='function');
  const route=exportRole('route',['AppNavigationSignalBridge is missing','navigateToLocalConversation'],'gM',v=>!!v);
  const assignments=exportRole('thread-project',['THREAD_PROJECT_ASSIGNMENTS','projectKind','rootPaths'],'Gm',v=>!!v);
  const selectedProject=exportRole('selected-project',['THREAD_PROJECT_ASSIGNMENTS','projectKind','rootPaths'],'Gt',v=>!!v);
  const locationState=exportRole('location',['backKey','forwardKey','pathname','search'],'x2',v=>!!v);
  const drafts=exportRole('draft',['clientNewThreadId','draftThreadLocationId'],'RH',v=>!!v);
  const draftKey=exportRole('draft-key',['new-conversation','panel-new-conversation'],'w9',v=>typeof v==='function');
  const projectKey=unique('local-project-key',candidates(['LOCAL_PROJECTS','WORKSPACE_ROOT_OPTIONS']).flatMap(dataExportsOf).filter((v:any)=>{
    if(!v||typeof v!=='object')return false;const d=Object.getOwnPropertyDescriptor(v,'LOCAL_PROJECTS');return d?.value==='local-projects';
  }));
  const parser=unique('local-project-parser',candidates(['rootPaths','safeParse','Object.fromEntries','createdAt','updatedAt']).flatMap(dataExportsOf).filter((v:any)=>typeof v==='function'&&Function.prototype.toString.call(v).includes('safeParse')&&Function.prototype.toString.call(v).includes('Object.fromEntries')));
  try{
    const valid={id:'fixture-project',name:'Fixture',rootPaths:['C:/fixture'],createdAt:1,updatedAt:1};
    const invalid={...valid,id:'invalid-project',rootPaths:[42]};const output=parser({'fixture-project':valid,'invalid-project':invalid});
    if(!output||typeof output!=='object'||Array.isArray(output)||Object.keys(output).length!==1||output['fixture-project']?.name!=='Fixture'||output['fixture-project']?.rootPaths?.[0]!=='C:/fixture'||Object.hasOwn(output,'invalid-project'))throw Error('probe mismatch');
  }catch{throw Error('宿主项目解析能力验证失败 / Native capability unavailable: local-project-parser; invalid probe');}
  if(!service?.appActions||typeof service.appActions.runInPrimaryWindow!=='function'||!actions||!['get','set','delete'].every(k=>typeof (actions as any)[k]==='function'))throw Error('宿主操作入口不可用 / Native action registry unavailable');
  async function projects():Promise<LocalProject[]> {
    const data=await globalRead(projectKey.LOCAL_PROJECTS);
    const values=parser(data?.value);
    if(!values||typeof values!=='object'||Array.isArray(values))throw Error('无法读取项目列表 / Unable to read projects');
    return Object.entries(values).map(([id,item])=>{
      const project=item as Native;
      if(!id||!project||typeof project!=='object')throw Error('项目列表格式不受支持 / Unsupported project');
      const roots=project.rootPaths;
      if(!Array.isArray(roots)||roots.some((p:unknown)=>typeof p!=='string')||!roots.length)throw Error('项目目录不可用 / Project roots unavailable: '+id);
      return {id,name:typeof project.name==='string'&&project.name.trim()?project.name:id,roots:[...roots]};
    });
  }
  return {projects,async current(){
    const key='code-codex.internal.current-chat.'+crypto.randomUUID();
    actions.set(key,(_action:Native,{scope}:Native)=>{
      if(!scope||typeof scope.get!=='function')throw Error('宿主上下文不可用 / Native scope unavailable');
      const path=scope.get(route)?.pathname,match=typeof path==='string'?/^\/local\/([a-zA-Z0-9_-]{1,128})\/?$/.exec(path):null;
      if(!match)throw Error('当前不是本地对话 / Current chat is not local');
      const assignment=scope.get(assignments)?.[match[1]];
      if(assignment?.projectKind!=='local'||typeof assignment.projectId!=='string')throw Error('无法确认当前对话项目 / Current project unavailable');
      return {threadId:match[1],projectId:assignment.projectId};
    });
    try{return await service.appActions.runInPrimaryWindow({action:{type:key}});}
    finally{actions.delete(key);}
  },async open(projectId:string){
    if(!(await projects()).some(p=>p.id===projectId))throw Error('所选项目不可用 / Selected project unavailable');
    const key='code-codex.internal.new-chat.'+crypto.randomUUID();
    actions.set(key,async(_action:Native,{scope}:Native)=>{
      if(!scope||typeof scope.get!=='function')throw Error('宿主上下文不可用 / Native scope unavailable');
      const location=draftKey({entrypoint:'home'}),previous=scope.get(drafts,location),previousLocation=scope.get(locationState);let accepted=false;
      if(typeof previousLocation?.key!=='string')throw Error('无法确认当前路由状态 / Native location unavailable');
      navigation(scope,{activeProject:{projectKind:'local',projectId},freshDraft:true,onNavigate:()=>{accepted=true;}});
      const draftId=scope.get(drafts,location);
      if(!accepted||typeof draftId!=='string'||!draftId||draftId===previous)throw Error('无法确认新的草稿已打开 / Native new draft not confirmed');
      let confirmed=false;for(let i=0;i<60;i++){
        const current=scope.get(locationState),project=current?.state?.project??scope.get(selectedProject);
        if(scope.get(route)?.pathname==='/'&&current?.pathname==='/'&&typeof current.key==='string'&&current.key!==previousLocation.key&&project?.type==='local'&&project.projectId===projectId){confirmed=true;break;}
        await new Promise(r=>setTimeout(r,50));
      }
      if(!confirmed||scope.get(drafts,location)!==draftId)throw Error('无法确认新草稿路由与项目 / Native new draft route or project unconfirmed');
      return draftId;
    });
    try{const result=await service.appActions.runInPrimaryWindow({action:{type:key}});if(typeof result!=='string'||!result)throw Error('新建对话未确认 / Native navigation unconfirmed');return result;}
    finally{actions.delete(key);}
  }};
}

export async function resolveNewChatHost():Promise<NewChatHost>{
  let paths=[...findCodexNumberedRuntimes()];
  if(!paths.length){
    const entries=[...new Set(Array.from(document.scripts,e=>{try{const u=new URL(e.src,location.href),p='.'+u.pathname;return u.protocol===location.protocol&&u.host===location.host&&!u.search&&!u.hash&&/^\.\/assets\/\d+\.[\w-]+\.js$/.test(p)?p:'';}catch{return '';}}).filter(Boolean))];
    if(entries.length>16)throw Error('宿主入口过多 / Native entry budget exceeded');
    for(const path of entries){const ns=await import(/* @vite-ignore */path);if(Object.values(ns).some((v:any)=>typeof v==='function'&&v.c&&v.m&&typeof v.e==='function'&&typeof v.C==='function'))paths.push(path);}
  }
  if(!paths.length||paths.length>4)throw Error('未找到唯一宿主运行时 / Native runtime unavailable');
  const profile=await qualifyHostModules({initial:[],shared:[],runtimes:paths}) as Native;
  const candidates:Native[]=[];
  for(const path of paths){const namespace=await import(/* @vite-ignore */path);for(const value of Object.values(namespace) as any[])if(typeof value==='function'&&value.c&&value.m&&typeof value.e==='function'&&typeof value.C==='function'&&!candidates.includes(value))candidates.push(value);}
  if(candidates.length!==1)throw Error('未找到唯一宿主运行时 / Native runtime unavailable');
  const shared=await loadHostNamespace(profile.shared),services=nativeAccountServices(shared);
  if(services.length!==1)throw Error('宿主服务不唯一 / Native services unavailable');
  // Loads the already-supported action registry through a read-only native action.
  await services[0]!.appActions.runInPrimaryWindow({action:{type:'app.appearance.get'}});
  const registries=new Set<Map<string,any>>();
  for(const path of profile.actions??[]){const ns=await loadHostNamespace(path),r=ns.appActionRegistry;if(r&&['get','set','delete'].every(k=>typeof r[k]==='function'))registries.add(r);}
  if(registries.size!==1)throw Error('宿主操作入口不唯一 / Native action registry unavailable');
  return checkedNewChatHost(candidates[0]!,services[0]!,[...registries][0]!);
}
