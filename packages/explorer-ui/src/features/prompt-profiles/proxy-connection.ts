import {qualifyHostModules,loadHostNamespace} from '../../../../../resources/account-host-capabilities.js';
import {findCodexNumberedRuntimes,findCodexAppInitialModules} from './host-discovery';
import {PromptController,freshSettings,parseSettings,sameProfile,type PromptSettings} from './policy';
import type {PromptRuntime} from './runtime';
import {resolveLocalRegistry} from './host-registry';
import {readDraftState,writeDraftState} from './draft-state';
import {originForCreate,originEvidence} from './origin';
type Native=Record<string,any>;

/** Borrow the existing local RPC registry; never create/dispose an official manager. */
export async function localRegistry():Promise<Native>{
  let numbered=findCodexNumberedRuntimes();
  if(!numbered.length){
    // Older core inventory readers may omit hints for a newer numbered entry.
    // Inspect only already loaded, same-origin script entries, never factories.
    const entries=[...new Set(Array.from(document.scripts,e=>{try{const u=new URL(e.src,location.href),p='.'+u.pathname;return u.protocol===location.protocol&&u.host===location.host&&!u.search&&!u.hash&&/^\.\/assets\/\d+\.[\w-]+\.js$/.test(p)?p:'';}catch{return '';}}).filter(Boolean))];
    if(entries.length>16)throw Error(`Prompt host capability unavailable: stage=entry-budget; matches=${entries.length}`);
    const found:string[]=[];
    for(const path of entries){const ns=await import(/* @vite-ignore */path);if(Object.values(ns).some(v=>{if(typeof v!=='function')return false;const d=Object.getOwnPropertyDescriptors(v);return d.c?.value&&d.m?.value&&typeof d.e?.value==='function'&&typeof d.C?.value==='function';}))found.push(path);}
    numbered=found;
  }
  const splitShared=performance.getEntriesByType('resource').map(e=>e.name).filter(e=>/\/app-shared-[\w-]+\.js$/.test(e)).map(e=>'.'+new URL(e).pathname);
  const manifest:any=numbered.length?{runtimes:numbered}:{initial:findCodexAppInitialModules().map(e=>'.'+new URL(e).pathname),shared:splitShared};
  const profile=await qualifyHostModules(manifest) as Native;
  return resolveLocalRegistry(profile,loadHostNamespace);
}

export function createProxyRuntime():PromptRuntime{
  const controller=new PromptController(freshSettings());let disposed=false,timer:ReturnType<typeof setTimeout>|undefined,poll:ReturnType<typeof setInterval>|undefined,restore:(()=>void)|undefined;
  let rpc:((method:string,params?:Native)=>Promise<any>)|undefined;
  const runtime:PromptRuntime={controller,ready:false,captures:0,status:'正在连接独立请求代理 / Connecting stdio proxy',
    dispose(){disposed=true;clearTimeout(timer);clearInterval(poll);restore?.();},
    async saveSettings(settings:PromptSettings){if(!rpc||!runtime.ready)throw Error('请求代理未就绪 / Proxy unavailable');controller.settings=parseSettings(JSON.stringify(await rpc('prompt-helper/settings.write',{settings})));controller.changed();},
    async reloadSettings(){if(rpc){controller.settings=parseSettings(JSON.stringify(await rpc('prompt-helper/settings.read')));controller.changed();}},
    async threadProfile(id:string){if(!rpc||!runtime.ready)throw Error('请求代理未就绪 / Proxy unavailable');return await rpc('prompt-helper/thread.profile',{threadId:id});},
    async refresh(){
      if(disposed||runtime.ready)return;
      try{
        const registry=await localRegistry();if(disposed)return;
        const original=registry.forHost,manager=original.call(registry,'local');
        if(typeof manager.sendRequest!=='function')throw Error('本地 RPC 不可用 / Local RPC unavailable');
        rpc=(method,params={})=>manager.sendRequest(method,params,{timeoutMs:10000});
        const ping=await rpc('prompt-helper/ping');if(ping?.version!==1||ping.transport!=='stdio-final')throw Error('未连接到提示词代理，请使用独立测试启动器 / Prompt proxy not connected');
        controller.settings=parseSettings(JSON.stringify(await rpc('prompt-helper/settings.read')));
        const descriptor=Object.getOwnPropertyDescriptor(registry,'forHost');if(!descriptor?.writable)throw Error('创建入口不可调整 / Creation registry immutable');
        const cache=new WeakMap<object,Native>();let active=true;
        const wrapper=function(this:Native,...args:any[]){
          const target=original.apply(this,args);if(!active||args[0]!=='local')return target;
          let wrapped=cache.get(target);if(wrapped)return wrapped;
          wrapped=new Proxy(target,{get(obj,key){
            if(key==='prewarmThreadStart'&&(controller.settings.enabled||readDraftState().pending))return()=>Promise.resolve(null);
            if((key==='prewarmConversation'||key==='prewarmCloudConversation')&&(controller.settings.enabled||readDraftState().pending))return(...args:any[])=>{const dispose=(Symbol as any).dispose;if(dispose)args[1]?.[dispose]?.();return Promise.resolve(null);};
            if(key!=='startConversation')return Reflect.get(obj,key,obj);
            return async(params:Native,options:Native={},...rest:any[])=>{
              const settings=parseSettings(JSON.stringify(await rpc!('prompt-helper/settings.read')));controller.settings=settings;
              const state=readDraftState(),pending=state.pending;
              if(pending){
                if(!pending.draftId||options.clientThreadId!==pending.draftId)throw Error('当前草稿与所选草稿不一致；首轮已阻止，请重新新建 / Draft identity does not match selection');
                if(params.projectAssignment?.projectKind!=='local'||params.projectAssignment?.projectId!==pending.projectId)throw Error('当前草稿的项目与所选项目不一致；首轮已阻止，请重新新建 / Draft project does not match selection');
                const selected=settings.profiles.find(p=>p.id===pending.profile.id);
                if(!selected||!sameProfile(selected,pending.profile))throw Error('所选方案已删除或修改；首轮已阻止，请重新选择 / Selected profile is unavailable or changed');
              }
              if(!settings.enabled&&!pending)return target.startConversation(params,options,...rest);
              const selected=pending?.origin?{...pending.profile,origin:pending.origin}:pending?.profile??settings.profiles.find(p=>p.id===settings.selected);
              if(!selected)throw Error('所选方案不可用 / Selected profile unavailable');
              if(selected.origin==='codex'||selected.origin==='work'){
                if(typeof target.clearPrewarmedThreads!=='function')throw Error('无法确认清除旧预热，已阻止创建 / Cannot clear prewarmed threads');
                await target.clearPrewarmedThreads();
              }
              const request=originForCreate(params,selected.origin),earlyOrigin={before:originEvidence(params),after:originEvidence(request)};
              const reservation=await rpc!('prompt-helper/creation.reserve',{profile:selected,earlyOrigin});const ticket=reservation.ticket;
              try{
                return await target.startConversation({...request,additionalDeveloperInstructions:(request.additionalDeveloperInstructions??'')+`\n<prompt-helper-reservation>${ticket}</prompt-helper-reservation>`},{...options,
                  afterConversationCreated:async(id:string,...a:any[])=>{
                    const latest=parseSettings(JSON.stringify(await rpc!('prompt-helper/settings.read'))),bound=await rpc!('prompt-helper/thread.profile',{threadId:id});
                    if(!bound||!sameProfile(bound,reservation.profile))throw Error('创建结果未确认所选指令，首轮已阻止；请重新新建 / Unverified prompt profile; first turn blocked');
                    if(pending){const current=readDraftState();if(!current.pending||current.pending.draftId!==pending.draftId||current.pending.projectId!==pending.projectId||current.pending.origin!==pending.origin||!sameProfile(current.pending.profile,pending.profile))throw Error('新建选择已变化；首轮已阻止 / Draft selection changed');writeDraftState({...current,last:{projectId:pending.projectId,profile:pending.profile,origin:pending.origin},pending:undefined});}
                    controller.settings=latest;controller.changed();return options.afterConversationCreated?.(id,...a);
                  }},...rest);
              }finally{await rpc!('prompt-helper/creation.cancel',{ticket}).catch(()=>{});}
            };
          }});cache.set(target,wrapped!);return wrapped;
        };
        registry.forHost=wrapper;restore=()=>{active=false;if(registry.forHost===wrapper)registry.forHost=original;};
        runtime.ready=true;runtime.status='已连接最终 stdio 请求代理 / Final stdio proxy connected';
        poll=setInterval(()=>{if(!rpc||disposed)return;void rpc('prompt-helper/capture.read').then(c=>{if(c?.at&&c.at!==controller.last?.at){controller.last=c;runtime.captures++;controller.changed();}},error=>{runtime.status='代理连接异常 / Proxy connection error: '+String(error);controller.changed();});},1500);
      }catch(error){runtime.status=String(error);if(!disposed)timer=setTimeout(()=>void runtime.refresh(),3000);}
      controller.changed();
    }};
  void runtime.refresh();return runtime;
}
