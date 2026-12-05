import {validateProfile,type PromptProfile} from './policy';

export interface DraftChoice {projectId:string;profile:PromptProfile;draftId?:string;origin?:'codex'|'work'}
export type WorkMode='continuous'|'group'|'developer';
export interface ModeConfig {mode:WorkMode;group:{projectIds:string[];profileId:string};developer:Record<string,string>}
export interface State {version:1;continuous:boolean;last?:DraftChoice;pending?:DraftChoice;modeConfig:ModeConfig}
const KEY='code-codex:minimal-new-chat:v1';
export function defaultModeConfig():ModeConfig{return {mode:'continuous',group:{projectIds:[],profileId:''},developer:{}};}
function config(value:any):ModeConfig {
  if(value===undefined)return defaultModeConfig();
  if(!value||!['continuous','group','developer'].includes(value.mode)||!value.group||!Array.isArray(value.group.projectIds)||value.group.projectIds.some((id:any)=>typeof id!=='string'||!id)||new Set(value.group.projectIds).size!==value.group.projectIds.length||typeof value.group.profileId!=='string'||!value.developer||typeof value.developer!=='object'||Array.isArray(value.developer))throw Error('模式设置损坏 / Invalid mode settings');
  const developer:Record<string,string>=Object.create(null);
  for(const [id,profile] of Object.entries(value.developer)){if(!id||typeof profile!=='string'||!profile)throw Error('项目方案绑定无效 / Invalid project profile binding');developer[id]=profile;}
  return {mode:value.mode,group:{projectIds:[...value.group.projectIds],profileId:value.group.profileId},developer};
}
function choice(value:any):DraftChoice|undefined {
  if(value===undefined)return undefined;
  if(!value||typeof value.projectId!=='string'||!value.projectId)throw Error('新建设置损坏 / Invalid draft project');
  if(value.draftId!==undefined&&(typeof value.draftId!=='string'||!value.draftId))throw Error('新建设置损坏 / Invalid draft identity');
  validateProfile(value.profile);
  return {projectId:value.projectId,profile:value.profile,...(value.origin==='codex'||value.origin==='work'?{origin:value.origin}:{}),...value.draftId?{draftId:value.draftId}:{}};
}
export function readDraftState():State {
  const raw=localStorage.getItem(KEY);if(raw===null)return {version:1,continuous:false,modeConfig:defaultModeConfig()};
  const value=JSON.parse(raw);
  if(value?.version!==1||typeof value.continuous!=='boolean')throw Error('新建设置损坏 / Invalid draft settings');
  return {version:1,continuous:value.continuous,last:choice(value.last),pending:choice(value.pending),modeConfig:config(value.modeConfig)};
}
export function writeDraftState(state:State):void {localStorage.setItem(KEY,JSON.stringify(state));}
