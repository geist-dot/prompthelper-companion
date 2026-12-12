import blocks from './native-blocks.json';

export const WORK_PROFILE_ID = 'builtin-work';
export const AUDIT_PROFILE_ID = 'builtin-audit';
export const isBuiltinProfileId = (id: string): boolean => id === WORK_PROFILE_ID || id === AUDIT_PROFILE_ID;

export type Choice = 'native'|'on'|'off';
export type OriginChoice = 'native'|'codex'|'work';
export interface PromptProfile {
  id:string; name:string;
  origin?:OriginChoice;
  base:{mode:'native'|'replace';text:string};
  developer:{mode:'native'|'replace';text:string};
  nontechnical:Choice; writing:Choice;
  resolved?:{developerInstructions?:string|null|undefined};
}
export interface PromptSettings {version:1;enabled:boolean;selected:string;profiles:PromptProfile[];bindings:Record<string,PromptProfile>}
export type Params = Record<string,any>;
export const freshProfile=():PromptProfile=>({id:crypto.randomUUID(),name:'自定义 / Custom',origin:'codex',base:{mode:'native',text:''},developer:{mode:'native',text:''},nontechnical:'native',writing:'native'});
export function freshSettings():PromptSettings {const p=freshProfile();return{version:1,enabled:false,selected:p.id,profiles:[p],bindings:{}};}
export function validateProfile(p:any):asserts p is PromptProfile {
  if(!p||typeof p.id!=='string'||!p.id||typeof p.name!=='string'||!p.name.trim()||p.name.length>120)throw Error('指令方案名称或标识无效 / Invalid profile');
  if(p.origin!==undefined&&!['native','codex','work'].includes(p.origin))throw Error('来源选择无效 / Invalid origin');
  for(const key of ['base','developer'])if(!p[key]||!['native','replace'].includes(p[key].mode)||typeof p[key].text!=='string'||p[key].text.length>200000)throw Error('指令文本无效或超过 200000 字符 / Invalid instruction text');
  for(const key of ['nontechnical','writing'])if(!['native','on','off'].includes(p[key]))throw Error('无效的规则选项 / Invalid rule choice');
}
export function parseSettings(text:string|null):PromptSettings {
  if(text===null)return freshSettings();
  const s=JSON.parse(text);
  if(s?.version!==1||typeof s.enabled!=='boolean'||!Array.isArray(s.profiles)||!s.profiles.length||s.profiles.length>52||!s.bindings||typeof s.bindings!=='object'||Array.isArray(s.bindings))throw Error('指令方案存储格式无效 / Invalid prompt storage');
  s.profiles.forEach(validateProfile);
  if(new Set(s.profiles.map((p:PromptProfile)=>p.id)).size!==s.profiles.length||!s.profiles.some((p:PromptProfile)=>p.id===s.selected))throw Error('选中方案不存在或标识重复 / Invalid selection');
  for(const [id,p] of Object.entries(s.bindings)){if(!id||id.length>200)throw Error('Invalid binding');validateProfile(p);}
  return s;
}

/** Remove only the exact top-level block; never consume XML or the next section. */
export function removeBlock(text:string,title:string):string {
  const lines=text.split('\n'),header='### '+title;let count=0,inside=false,fence:string|undefined;const out:string[]=[];
  for(const line of lines){
    const marker=line.trimStart().match(/^(`{3,}|~{3,})/)?.[1];
    if(marker){if(!fence)fence=marker[0];else if(marker[0]===fence)fence=undefined;}
    if(!fence&&line.trim()===header){if(++count>1)throw Error(`重复规则段，未发送 / Duplicate block: ${title}`);inside=true;continue;}
    if(inside&&!fence&&(/^(?:#{1,3}\s|<\/?app-context>|<skills_instructions>|<\/skills_instructions>|<tools>|<permissions instructions>)/.test(line.trimStart())))inside=false;
    if(!inside)out.push(line);
  }
  return out.join('\n');
}
function applyBlock(text:string,title:string,choice:Choice,body:string):string {
  if(choice==='native')return text;
  text=removeBlock(text,title);
  if(choice==='off')return text;
  const closing='</app-context>',i=text.indexOf(closing);
  return i<0?`${text.trimEnd()}\n\n${body}\n`:`${text.slice(0,i).trimEnd()}\n\n${body}\n${text.slice(i)}`;
}
export function transformInstructions(params:Params,p:PromptProfile):Params {
  validateProfile(p);const next={...params};
  if(p.base.mode==='replace')next.baseInstructions=p.base.text;
  if(p.developer.mode==='replace')next.developerInstructions=p.developer.text;
  if(p.nontechnical!=='native'||p.writing!=='native'){
    if(next.developerInstructions!=null&&typeof next.developerInstructions!=='string')throw Error('开发者指令格式不可识别 / Unsupported developer instructions');
    let text=next.developerInstructions??'';
    text=applyBlock(text,'Non-technical UI',p.nontechnical,blocks.nontechnical);
    text=applyBlock(text,'Writing blocks',p.writing,blocks.writing);
    next.developerInstructions=text;
  }
  return next;
}
export function sameProfile(a:PromptProfile,b:PromptProfile):boolean{const values=(p:PromptProfile)=>[p.id,p.name,p.origin??'native',p.base.mode,p.base.text,p.developer.mode,p.developer.text,p.nontechnical,p.writing];return JSON.stringify(values(a))===JSON.stringify(values(b));}

export interface Capture {method:string;threadId?:string|undefined;profile:string;outcome:'prepared'|'returned'|'failed';before:{baseInstructions?:string|null;developerInstructions?:string|null};after:{baseInstructions?:string|null;developerInstructions?:string|null};at:string}
export class PromptController {
  last?:Capture; changed=()=>{}; error?:string;
  constructor(public settings:PromptSettings){}
}
