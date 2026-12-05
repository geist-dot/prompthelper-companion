import {createProxyRuntime} from './proxy-connection';
import {PromptController,type PromptSettings,type PromptProfile} from './policy';

export interface PromptRuntime {
  controller:PromptController; status:string; ready:boolean; captures:number;
  saveSettings(s:PromptSettings):Promise<void>;
  reloadSettings():Promise<void>;
  threadProfile(id:string):Promise<PromptProfile|null>;
  dispose():void; refresh():Promise<void>;
}
const KEY=Symbol.for('code-codex:prompt-runtime:v1');
export function createPromptRuntime():PromptRuntime {
  const host=window as unknown as Record<symbol,PromptRuntime>;
  host[KEY]?.dispose();const runtime=createProxyRuntime();host[KEY]=runtime;return runtime;
}
