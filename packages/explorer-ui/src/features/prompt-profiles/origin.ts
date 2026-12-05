import type {OriginChoice} from './policy';
type Request=Record<string,any>;

/** Apply at the manager boundary, before its native search planning runs. */
export function originForCreate(params:Request,choice:OriginChoice|undefined):Request {
  const source=choice??'native';
  if(!['native','codex','work'].includes(source))throw Error('来源选择无效 / Invalid origin');
  if(source==='native')return {...params};
  const next={...params};
  if(source==='codex')delete next.serviceName;
  else next.serviceName='codex_work_desktop';
  return next;
}
export function originEvidence(params:Request):{present:boolean;serviceName:string|null} {
  const present=Object.hasOwn(params,'serviceName')&&params.serviceName!==undefined;
  if(present&&params.serviceName!==null&&typeof params.serviceName!=='string')throw Error('客户端来源字段无效 / Unsupported native origin');
  return {present,serviceName:present?params.serviceName:null};
}
