import { loadManifest } from './worldStreaming'
const ACCESS_KEY = 'zoo-access'
const REFRESH_KEY = 'zoo-refresh'
const GUEST_KEY = 'zoo-guest-session'

export function getAccessToken() { return localStorage.getItem(ACCESS_KEY) }
export function getRefreshToken() { return localStorage.getItem(REFRESH_KEY) }
export function setTokens(access: string, refresh?: string) {
  localStorage.setItem(ACCESS_KEY, access)
  if (refresh) localStorage.setItem(REFRESH_KEY, refresh)
  window.dispatchEvent(new Event('zoo-auth-change'))
}
export function clearTokens() {
  localStorage.removeItem(ACCESS_KEY); localStorage.removeItem(REFRESH_KEY)
  window.dispatchEvent(new Event('zoo-auth-change'))
}
export function getGuestSessionId(): string {
  let id = sessionStorage.getItem(GUEST_KEY)
  if (!id) { id = `guest-${crypto.randomUUID?.() || Math.random().toString(36).slice(2)}`; sessionStorage.setItem(GUEST_KEY, id) }
  return id
}

export function getDeviceId(): string {
  let id = localStorage.getItem('doodle-zoo-device')
  if (!id) { id = 'dev-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36); localStorage.setItem('doodle-zoo-device', id) }
  return id
}
export function getNickname(): string { return localStorage.getItem('doodle-zoo-nickname') || '访客' }
export function setNickname(n: string) { localStorage.setItem('doodle-zoo-nickname', n) }
export type ThemePref = 'light' | 'dark' | 'system'
export function getThemePref(): ThemePref { const t = localStorage.getItem('doodle-zoo-theme'); return t === 'light' || t === 'dark' || t === 'system' ? t : 'system' }
export function setThemePref(t: ThemePref) { localStorage.setItem('doodle-zoo-theme', t) }
export function isDarkTheme(pref: ThemePref): boolean { return pref === 'dark' || (pref === 'system' && typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches) }

export interface User { id: number; email: string; nickname: string; avatar_url?: string | null; avatarUrl?: string | null; role: string; is_active?: boolean; has_password?: boolean; must_change_password?: boolean; linked?: string[] | Record<string, boolean> }
export interface AuthResult { access_token: string; refresh_token: string; user: User; needs_email_binding?: false }
export interface OAuthPending { needs_email_binding: true; pending_token: string; suggested_email?: string | null }
export class ApiError extends Error { constructor(message: string, public status: number, public data: any) { super(message) } }

let refreshPromise: Promise<boolean> | null = null
async function refreshAccess(): Promise<boolean> {
  const token = getRefreshToken(); if (!token) return false
  if (!refreshPromise) refreshPromise = fetch('/api/v1/auth/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refresh_token: token }) })
    .then(async r => { if (!r.ok) return false; const d = await r.json(); setTokens(d.access_token, d.refresh_token); return true })
    .catch(() => false).finally(() => { refreshPromise = null })
  return refreshPromise
}
export async function apiFetch<T = any>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !(init.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const token = getAccessToken(); if (token) headers.set('Authorization', `Bearer ${token}`)
  const res = await fetch(path, { ...init, headers })
  if (res.status === 401 && retry && await refreshAccess()) return apiFetch<T>(path, init, false)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) { if (res.status === 401) clearTokens(); throw new ApiError(data.error || data.detail || `请求失败 ${res.status}`, res.status, data) }
  return data as T
}

export interface VisitStats { total_visits: number; today_visits: number }
export async function trackVisit(path: string): Promise<VisitStats | null> {
  const marker = `tracked:${path}`
  if (sessionStorage.getItem(marker)) { try { const r=await fetch('/api/analytics/stats/public'); return r.ok?await r.json():null } catch{return null} }
  sessionStorage.setItem(marker,'1'); const body=JSON.stringify({visitor_id:getDeviceId(),path})
  try { const r=await fetch('/api/analytics/track',{method:'POST',headers:{'Content-Type':'application/json'},body}); if(!r.ok)throw 0; return await r.json() }
  catch { try { navigator.sendBeacon('/api/analytics/track',new Blob([body],{type:'application/json'})) } catch{} return null }
}
function dataUrlFile(dataUrl:string):File { const [head,encoded]=dataUrl.split(',');const raw=atob(encoded);const bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);return new File([bytes],'drawing.png',{type:head.match(/data:([^;]+)/)?.[1]||'image/png'}) }
export interface BirthResponse { animalId:number;name:string;status:'queued';birth:{analysis:string;frames:string;relationships:string} }
export interface BirthStatus { animal_id:number;analysis_status:string;frames_status:string;relationships_status:string;analysis_attempts?:number;frame_attempts?:number;relationship_attempts?:number;errors?:Record<string,unknown>;completed_at?:string|null }
export type SpeciesMode = 'preset' | 'custom' | 'ai'
export interface SpeciesOption { id:string; label:string; habitat:string; color:string }
export interface CustomSpeciesOption { id:string; label:string; usageCount:number }
export interface SpeciesCatalog { predefined:SpeciesOption[]; custom:CustomSpeciesOption[] }
export interface AnalyzeSpecies { speciesMode:SpeciesMode; speciesKey?:string; customSpecies?:string }
const guest = () => getGuestSessionId()
export const authApi = {
  me: () => apiFetch<User>('/api/v1/auth/me'), sendCode: (email:string) => apiFetch('/api/v1/auth/send-code',{method:'POST',body:JSON.stringify({email})}),
  verifyCode: (email:string,code:string) => apiFetch<AuthResult>('/api/v1/auth/verify-code',{method:'POST',body:JSON.stringify({email,code})}),
  emailLogin: (email:string,password:string) => apiFetch<AuthResult>('/api/v1/auth/email-login',{method:'POST',body:JSON.stringify({email,password})}),
  changePassword: (old_password:string,new_password:string) => apiFetch('/api/v1/auth/change-password',{method:'POST',body:JSON.stringify({old_password,new_password})}),
  resetPassword: (email:string,code:string,new_password:string) => apiFetch('/api/v1/auth/reset-password',{method:'POST',body:JSON.stringify({email,code,new_password})}),
  profile: (nickname:string) => apiFetch<User>('/api/v1/auth/profile',{method:'PUT',body:JSON.stringify({nickname})}),
  authorize: (provider:string,mode:'login'|'link') => apiFetch<{url:string}>(`/api/v1/auth/oauth/${provider}/authorize?mode=${mode}`),
  callback: (provider:string,code:string,state:string) => apiFetch<AuthResult|OAuthPending>(`/api/v1/auth/oauth/${provider}/callback`,{method:'POST',body:JSON.stringify({code,state})}),
  bindEmail: (pending_token:string,email:string,code:string) => apiFetch<AuthResult>('/api/v1/auth/oauth/bind-email',{method:'POST',body:JSON.stringify({pending_token,email,code})}),
  linked: () => apiFetch<{provider:string;provider_email?:string}[]>('/api/v1/auth/oauth/linked'),
  unlink: (provider:string) => apiFetch(`/api/v1/auth/oauth/linked/${provider}`,{method:'DELETE'}),
  adminLogin: (username:string,password:string) => apiFetch<AuthResult>('/api/v1/auth/admin-login',{method:'POST',body:JSON.stringify({username,password})}),
}
export function acceptAuth(result:AuthResult){ setTokens(result.access_token,result.refresh_token); return result.user }
let snapshotPromise:Promise<{animals:Record<string,any>;world?:{weather:string;season:string;gameDate:string;activeEvent:any};gameTime?:{day:string;hhmm:string;phase:string}}>|undefined
let snapshotAt=0
let snapshotPending=false
function sharedWorldSnapshot(){
  if(!snapshotPromise||(!snapshotPending&&Date.now()-snapshotAt>1000)){snapshotPending=true;snapshotPromise=loadManifest().then(()=>apiFetch<{animals:Record<string,any>;world?:{weather:string;season:string;gameDate:string;activeEvent:any};gameTime?:{day:string;hhmm:string;phase:string}}>('/api/world/snapshot',{signal:AbortSignal.timeout(15000)})).catch(e=>{snapshotPromise=undefined;throw e}).finally(()=>{snapshotPending=false;snapshotAt=Date.now()})}
  return snapshotPromise
}
// Native EventSource cannot attach bearer headers. Keep private notifications on a
// separate fetch stream, restarting and aborting immediately on identity changes.
export function subscribeVisitorEvents(deviceId:string,onEvent:(event:any)=>void):()=>void {
  let stopped=false,generation=0,controller:AbortController|undefined,timer:ReturnType<typeof setTimeout>|undefined
  const connect=async(version:number)=>{
    controller=new AbortController()
    try {
      const token=getAccessToken(),headers=new Headers({Accept:'text/event-stream'})
      if(token)headers.set('Authorization',`Bearer ${token}`)
      const response=await fetch(`/api/visitor/stream?deviceId=${encodeURIComponent(deviceId)}`,{headers,signal:controller.signal,cache:'no-store'})
      if(response.status===401){await refreshAccess();throw new Error('Visitor stream authentication expired')}
      if(!response.ok||!response.body)throw new Error('Visitor stream unavailable')
      const reader=response.body.getReader(),decoder=new TextDecoder();let buffer=''
      try {while(!stopped&&version===generation){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true}).replace(/\r/g,'');let boundary:number;while((boundary=buffer.indexOf('\n\n'))>=0){const block=buffer.slice(0,boundary);buffer=buffer.slice(boundary+2);const lines=block.split('\n'),data=lines.filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trimStart()).join('\n'),type=lines.find(line=>line.startsWith('event:'))?.slice(6).trim();if(data&&version===generation&&!stopped){try{const event=JSON.parse(data);onEvent(type&&!event.type?{...event,type}:event)}catch{ /* Ignore malformed frames and heartbeat comments. */ }}}if(buffer.length>262144)throw new Error('Visitor event frame too large')}}finally{await reader.cancel().catch(()=>{});reader.releaseLock()}
    }catch{ /* Offline/reconnecting: never expose visitor identity or tokens. */ }
    finally{if(!stopped&&version===generation)timer=setTimeout(()=>void connect(version),5000)}
  }
  const restart=()=>{generation++;controller?.abort();if(timer)clearTimeout(timer);void connect(generation)}
  window.addEventListener('zoo-auth-change',restart);restart()
  return()=>{stopped=true;generation++;controller?.abort();if(timer)clearTimeout(timer);window.removeEventListener('zoo-auth-change',restart)}
}
export interface VisitorAffinity { animalId?: number; points:number; streakDays?:number; streak?:number; label?:string; lastInteractGameDate:string|null; tier?:string; greeting?:string }
export type Crop = 'apple'|'carrot'|'seed'|'berry'|'grass'
export interface GardenPlot { id:number; region:string; plotIndex:number; x:number; y:number; crop:Crop|null; state:'empty'|'growing'|'ready'; progress:number; readyGameDate:string|null; remainingYield?:number }
export interface GardenState { plots:GardenPlot[]; plantingRemaining:number }
export const api = {
  affinity:async(deviceId:string)=>{const d=await apiFetch<{affinities?:VisitorAffinity[];animals?:Record<string,VisitorAffinity>}>(`/api/affinity?deviceId=${encodeURIComponent(deviceId)}`);return {affinities:d.affinities||Object.entries(d.animals||{}).map(([id,a])=>({...a,animalId:Number(id)}))}},
  garden:async(deviceId:string):Promise<GardenState>=>{const d=await apiFetch<any>(`/api/garden?deviceId=${encodeURIComponent(deviceId)}`);return {...d,plantingRemaining:d.plantingRemaining??Math.max(0,(d.dailyLimit??3)-(d.plantedToday??0)),plots:(d.plots||[]).map((p:any)=>({...p,progress:p.growthDays?Math.min(1,(p.progress||0)/p.growthDays):(p.progress||0),x:p.x??p.tile?.[0],y:p.y??p.tile?.[1],plotIndex:p.plotIndex??p.plot_index,readyGameDate:p.readyGameDate??p.ready_game_date,remainingYield:p.remainingYield??p.remaining}))}},
  plant:(id:number,crop:Crop,deviceId:string)=>apiFetch(`/api/garden/${id}/plant`,{method:'POST',body:JSON.stringify({crop,deviceId})}),
  harvest:async(id:number,deviceId:string)=>{const d=await apiFetch<any>(`/api/garden/${id}/harvest`,{method:'POST',body:JSON.stringify({deviceId})});return {...d,foodId:d.foodId??d.food,quantity:d.quantity??d.amount} as {foodId?:string;quantity?:number;message?:string}},
  list:(deviceId:string)=>apiFetch(`/api/listAnimals?deviceId=${encodeURIComponent(deviceId)}&guestSessionId=${encodeURIComponent(guest())}`),
  state:(deviceId:string)=>apiFetch(`/api/state?deviceId=${encodeURIComponent(deviceId)}&guestSessionId=${encodeURIComponent(guest())}`),
  species:()=>apiFetch<SpeciesCatalog>('/api/species'),
  analyze:(imageData:string,name:string,randomName:boolean,deviceId:string,artistName:string,chosen:AnalyzeSpecies)=>{const f=new FormData();f.append('image',dataUrlFile(imageData));f.append('name',name);f.append('randomName',String(randomName));f.append('deviceId',deviceId);f.append('guestSessionId',guest());f.append('artistName',artistName||'访客');f.append('speciesMode',chosen.speciesMode);if(chosen.speciesKey)f.append('speciesKey',chosen.speciesKey);if(chosen.customSpecies)f.append('customSpecies',chosen.customSpecies);return apiFetch<BirthResponse>('/api/animals/analyze',{method:'POST',body:f})},
  release:(id:number,deviceId:string)=>apiFetch<{released:true;animalId:number}>(`/api/animals/${id}/release`,{method:'POST',body:JSON.stringify({deviceId,guestSessionId:guest()})}),
  birth:(id:number)=>apiFetch<BirthStatus>(`/api/animals/${id}/birth`),
  retryBirth:(id:number,deviceId:string)=>apiFetch(`/api/animals/${id}/birth/retry`,{method:'POST',body:JSON.stringify({deviceId,guestSessionId:guest()})}),
  retryFrames:(id:number,deviceId:string)=>apiFetch(`/api/animals/${id}/frames/retry`,{method:'POST',body:JSON.stringify({deviceId,guestSessionId:guest()})}),
  panel:(id:number,deviceId:string)=>apiFetch(`/api/animals/${id}/panel?deviceId=${encodeURIComponent(deviceId)}&guestSessionId=${encodeURIComponent(guest())}`),graph:()=>apiFetch('/api/world/graph'),worldMap:()=>apiFetch<any>('/api/world/map'),worldSnapshot:sharedWorldSnapshot,
  event:(animalId:number,action:'feed'|'pet'|'soothe'|'call',deviceId:string,nickname:string,foodId?:string)=>apiFetch('/api/world/events',{method:'POST',body:JSON.stringify({animalId,action,deviceId,nickname,foodId,guestSessionId:guest()})}),
  interact:(animalId:number,action:'feed'|'play'|'soothe',deviceId:string,nickname:string,foodId?:string)=>apiFetch('/api/interactAnimal',{method:'POST',body:JSON.stringify({animalId,action,deviceId,nickname,foodId,guestSessionId:guest()})}),
  rate:(animalId:number,stars:number,deviceId:string,nickname:string)=>apiFetch('/api/rateAnimal',{method:'POST',body:JSON.stringify({animalId,stars,deviceId,nickname,guestSessionId:guest()})}),
  collectFood:(deviceId:string,sourceId:string)=>apiFetch('/api/collectFood',{method:'POST',body:JSON.stringify({deviceId,sourceId})}),claimTask:(deviceId:string,claimTask:string)=>apiFetch('/api/state',{method:'POST',body:JSON.stringify({deviceId,claimTask})}),
  adoptGuest:(deviceId:string)=>apiFetch<{adoptedAnimalId:number|null}>('/api/animals/adopt-guest',{method:'POST',body:JSON.stringify({guestSessionId:guest(),deviceId})}),
  heartbeat:()=>apiFetch('/api/guest/heartbeat',{method:'POST',body:JSON.stringify({guestSessionId:guest()})}),
}
export const adminApi={overview:()=>apiFetch('/api/v1/admin/overview'),users:(q='',page=1)=>apiFetch(`/api/v1/admin/users?q=${encodeURIComponent(q)}&page=${page}`),toggleUser:(id:number)=>apiFetch(`/api/v1/admin/users/${id}/toggle-active`,{method:'POST'}),animals:(page=1)=>apiFetch(`/api/v1/admin/animals?page=${page}`),deleteAnimal:(id:number)=>apiFetch(`/api/v1/admin/animals/${id}`,{method:'DELETE'}),species:()=>apiFetch('/api/v1/admin/species'),toggleSpecies:(id:number)=>apiFetch(`/api/v1/admin/species/${id}/toggle`,{method:'POST'}),stats:()=>apiFetch('/api/admin/analytics/stats')}
