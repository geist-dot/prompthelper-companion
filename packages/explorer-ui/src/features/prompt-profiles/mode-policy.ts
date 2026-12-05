import type {ModeConfig} from './draft-state';
import type {LocalProject} from './native-new-chat';
import type {PromptProfile} from './policy';

/** Validate every configured candidate; do not silently drop missing entries. */
export function validateMode(config:ModeConfig,projects:LocalProject[],profiles:PromptProfile[]):void {
  const projectIds=new Set(projects.map(p=>p.id)),profileIds=new Set(profiles.map(p=>p.id));
  if(config.mode==='group'){
    if(!config.group.projectIds.length||!config.group.profileId)throw Error('请先设置群组项目和共用方案 / Configure group projects and profile');
    if(config.group.projectIds.some(id=>!projectIds.has(id))||!profileIds.has(config.group.profileId))throw Error('群组项目或共用方案已不可用 / Group project or profile unavailable');
  }
  if(config.mode==='developer'){
    const entries=Object.entries(config.developer);
    if(!entries.length)throw Error('请先为项目绑定方案 / Configure project profiles');
    if(entries.some(([id,p])=>!projectIds.has(id)||!profileIds.has(p)))throw Error('开发者模式的项目或方案已不可用 / Developer project or profile unavailable');
  }
}
export function modeProjects(config:ModeConfig,projects:LocalProject[]):LocalProject[] {
  if(config.mode==='group')return projects.filter(p=>config.group.projectIds.includes(p.id));
  if(config.mode==='developer')return projects.filter(p=>Object.hasOwn(config.developer,p.id));
  return projects;
}
export function modeProfile(config:ModeConfig,projectId:string):string|undefined {
  if(config.mode==='group')return config.group.profileId;
  if(config.mode==='developer')return config.developer[projectId];
  return undefined;
}
