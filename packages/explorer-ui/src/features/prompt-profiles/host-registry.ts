import {nativeAccountServices} from '../../../../../resources/account-host-capabilities.js';
type Native=Record<string,any>;
function failure(stage:string,count:number):never{throw Error(`提示词宿主接入失败 / Prompt host capability unavailable: stage=${stage}; matches=${count}`);}

/** Borrow a resident manager; only appearance reading and a temporary local action are used. */
export async function resolveLocalRegistry(profile:Native,load:(path:string)=>Promise<Native>):Promise<Native>{
  const initial=await load(profile.initial),shared=await load(profile.shared);
  const getters=[...new Set(Object.values(initial).filter(v=>typeof v==='function'&&/AppServerManager RPC is unavailable for hostId:/.test(Function.prototype.toString.call(v))&&/\.forHost\(/.test(Function.prototype.toString.call(v))))] as Function[];
  if(getters.length!==1)failure('manager-getter',getters.length);
  const services=nativeAccountServices(shared);
  if(services.length!==1)failure('app-services',services.length);
  const service=services[0]!;
  if(typeof service.appActions.runInPrimaryWindow!=='function')failure('primary-action-dispatch',0);
  // On numbered hosts the exported dispatcher imports the registry lazily.
  // Reading appearance loads that module without changing the current theme.
  if(profile.actions?.some((p:string)=>p.endsWith('#cc-host=actions')))
    await service.appActions.runInPrimaryWindow({action:{type:'app.appearance.get'}});
  const registries=new Set<Native>();
  for(const path of profile.actions??[]){const r=(await load(path)).appActionRegistry;if(r&&['get','set','delete'].every(k=>typeof r[k]==='function'))registries.add(r);}
  if(registries.size!==1)failure('action-registry-after-warmup',registries.size);
  const actions=[...registries][0]!,key='code-codex.internal.prompts.'+crypto.randomUUID();let found:Native|undefined;
  actions.set(key,(_action:Native,{scope}:Native)=>{
    if(!scope||typeof scope.get!=='function')failure('action-scope',0);
    const candidates=new Set<Native>();
    getters[0]!(new Proxy(scope,{get(target,k){if(k==='get')return(...a:any[])=>{const v=target.get(...a);if(v&&typeof Object.getOwnPropertyDescriptor(v,'forHost')?.value==='function')candidates.add(v);return v;};const v=Reflect.get(target,k,target);return typeof v==='function'?v.bind(target):v;}}),'local');
    if(candidates.size!==1)failure('resident-manager-registry',candidates.size);
    found=[...candidates][0];return true;
  });
  try{await service.appActions.runInPrimaryWindow({action:{type:key}});}finally{actions.delete(key);}
  if(!found)failure('resident-manager-ready',0);
  return found!;
}
