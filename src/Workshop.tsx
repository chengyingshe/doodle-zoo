import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { api, apiFetch, ApiError } from './api'
import { FOOD_MAP } from './data'
import './workshop.css'

export const ITEMS: Record<string, { label: string; icon: string; tier: number }> = {
  berry:{label:'浆果',icon:'●',tier:1},nut:{label:'坚果',icon:'◆',tier:1},honey:{label:'蜂蜜',icon:'▰',tier:1},petal:{label:'花瓣',icon:'✿',tier:1},wood:{label:'木材',icon:'▰',tier:1},stone:{label:'石头',icon:'◆',tier:1},shell:{label:'贝壳',icon:'◒',tier:1},bamboo:{label:'竹子',icon:'Ⅱ',tier:1},
  jam:{label:'果酱',icon:'▣',tier:2},dried_fruit:{label:'干果包',icon:'▧',tier:2},honey_jar:{label:'蜂蜜罐',icon:'▣',tier:2},wood_toy:{label:'木玩具',icon:'♞',tier:2},stone_carving:{label:'石雕',icon:'◆',tier:2},garland:{label:'花环',icon:'❀',tier:2},
  star_candy:{label:'星星糖',icon:'★',tier:3},rainbow_bouquet:{label:'彩虹花束',icon:'✿',tier:3},moonstone:{label:'月光石雕',icon:'☾',tier:3},golden_acorn:{label:'金橡果',icon:'✦',tier:4},
}
const resourceKeys = new Set(['berry','nut','honey','petal','wood','stone','shell','bamboo'])
export const itemName = (key:string) => ITEMS[key]?.label || FOOD_MAP[key]?.label || key
function ItemIcon({item}:{item:string}) { return resourceKeys.has(item) ? <img src={`/tiles/resources/${item}.svg`} alt=""/> : <span aria-hidden="true">{ITEMS[item]?.icon || FOOD_MAP[item]?.emoji || '◇'}</span> }
export interface Crafting { recipe:string; endsAt:number; startedAt?:number; checkedAt?:number; progress?:number }
export function craftProgress(craft:Crafting) {
  // The server converts game duration into Unix milliseconds, including pauses.
  const value=craft.progress ?? (craft.startedAt!==undefined&&craft.endsAt>craft.startedAt ? ((craft.checkedAt??Date.now())-craft.startedAt)/(craft.endsAt-craft.startedAt) : undefined)
  return value!==undefined ? Math.max(0,Math.min(1,value)) : undefined
}
export function CraftProgress({craft,compact=false}:{craft?:Crafting|null;compact?:boolean}) {
  if(!craft)return null
  const progress=craftProgress(craft),text=`加工${itemName(craft.recipe)}`
  return <span className={compact?'craft-progress-bubble':'craft-progress'} title={text}>
    <span>{text}{progress!==undefined?` ${Math.floor(progress*100)}%`:'中'}</span>
    <progress aria-label={text} max={1} value={progress}/>
  </span>
}
interface ResourcePoint { id:string; item:string; stock:number; maxStock?:number; tile:[number,number]; gathering?:boolean }
export function WorkshopMap({width,height,scale,world,animals}:{width:number;height:number;scale:number;world:any;animals:Record<string,any>}) {
  const position=(tile:number[]):CSSProperties=>({left:`${(tile[0]+.5)/width*100}%`,top:`${(tile[1]+.5)/height*100}%`,'--map-scale':scale} as CSSProperties)
  const resources=(Array.isArray(world?.resources)?world.resources:Object.values(world?.resources||{})) as ResourcePoint[]
  const gathering=new Set(Object.values(animals).filter(a=>a.intent==='gather'||a.action==='gather').map(a=>a.resourceTarget))
  return <>
    {world?.workshop?.tile&&<div className="workshop-facility" style={position(world.workshop.tile)} title="工坊 · 动物在这里加工背包中的材料"><img src="/tiles/objects/workshop.svg" alt="工坊小屋"/><b>工坊</b></div>}
    {resources.filter(p=>p.tile&&resourceKeys.has(p.item)).map(p=>{
      const active=p.gathering||gathering.has(p.id),state=active?'gathering':p.stock<=0?'empty':'full',label=`${itemName(p.item)}资源点：${p.stock}/${p.maxStock??5}${active?'，采集中':p.stock<=0?'，等待补充':''}`
      return <span key={p.id} className={`resource-point resource-${state}`} data-resource-id={p.id} data-state={state} style={position(p.tile)} title={label} aria-label={label}><ItemIcon item={p.item}/><small>{active?'采集中':`${p.stock}/${p.maxStock??5}`}</small></span>
    })}
  </>
}
interface InventoryResponse { inventory:Record<string,number>; crafting:Crafting|null; capacity?:number; helpedToday?:boolean; helpGather?:{remaining:number;resetAt?:string} }
export function AnimalBackpack({animalId,deviceId,onChanged}:{animalId:number;deviceId:string;onChanged:()=>void}) {
  const [data,setData]=useState<InventoryResponse|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[feedback,setFeedback]=useState('')
  const epoch=useRef(0),lock=useRef(false)
  async function load(){const version=epoch.current;try{const result=await apiFetch<InventoryResponse>(`/api/animals/${animalId}/inventory?deviceId=${encodeURIComponent(deviceId)}`);if(version===epoch.current){setData(result);setError('')}}catch(e){if(version===epoch.current)setError(e instanceof Error?e.message:'背包加载失败')}}
  useEffect(()=>{
    epoch.current++;setData(null);setFeedback('');void load()
    const receive=(e:Event)=>{const animal=(e as CustomEvent).detail?.animals?.[animalId];if(animal?.inventory)setData(old=>old?{...old,inventory:animal.inventory,crafting:animal.crafting}:old)}
    const auth=()=>{epoch.current++;setData(null);setFeedback('');void load()}
    window.addEventListener('zoo-world',receive);window.addEventListener('zoo-auth-change',auth)
    return()=>{epoch.current++;window.removeEventListener('zoo-world',receive);window.removeEventListener('zoo-auth-change',auth)}
  },[animalId,deviceId])
  async function help(){
    if(lock.current)return;lock.current=true;setBusy(true);setError('');const version=epoch.current
    try{const result=await apiFetch<any>(`/api/animals/${animalId}/help-gather`,{method:'POST',body:JSON.stringify({deviceId})});if(version!==epoch.current)return;setFeedback(result.message||'帮忙采集成功，材料已放入它的背包，亲密度 +1');setData(old=>old?{...old,helpGather:{remaining:0},inventory:result.inventory||old.inventory}:old);window.dispatchEvent(new Event('zoo-affinity-refresh'));onChanged();await load();const snapshot=await api.worldSnapshot();if(version===epoch.current)window.dispatchEvent(new CustomEvent('zoo-world',{detail:snapshot}))}
    catch(e){if(version!==epoch.current)return;if(e instanceof ApiError&&(e.status===429||(e.status===409&&/已经.*采集|今日.*限|今天.*采集/.test(e.message))))setData(old=>old?{...old,helpGather:{remaining:0}}:old);setError(e instanceof Error?e.message:'采集失败，请重试')}
    finally{lock.current=false;setBusy(false)}
  }
  async function eat(item:string){
    if(lock.current)return;lock.current=true;setBusy(true);setError('');const version=epoch.current
    try{const result=await apiFetch<any>(`/api/animals/${animalId}/eat-resource`,{method:'POST',body:JSON.stringify({deviceId,item})});if(version!==epoch.current)return;setFeedback(result.message);setData(old=>old?{...old,inventory:result.inventory}:old);const snapshot=await api.worldSnapshot();if(version===epoch.current)window.dispatchEvent(new CustomEvent('zoo-world',{detail:snapshot}))}
    catch(e){if(version===epoch.current)setError(e instanceof Error?e.message:'食用失败，请重试')}
    finally{lock.current=false;setBusy(false)}
  }
  if(!data)return <section className="animal-backpack" aria-label="动物背包"><p role="status">{error||'正在查看它的背包…'}</p>{error&&<button className="btn" onClick={()=>void load()}>重试</button>}</section>
  const entries=Object.entries(data.inventory||{}).filter(([,qty])=>qty>0),remaining=data.helpGather?.remaining??(data.helpedToday?0:undefined)
  return <section className="animal-backpack" aria-label="动物背包">
    <div className="backpack-heading"><h3>它的背包</h3><small>{entries.length}/{data.capacity??20} 格 · 同类堆叠</small></div>
    <p className="backpack-note">动物采集、收获与加工所得，不是访客的喂食背包。</p>
    <CraftProgress craft={data.crafting}/>
    {entries.length?<div className="animal-inventory-grid">{entries.map(([key,qty])=><div key={key} className={`animal-item tier-${ITEMS[key]?.tier||1}${key==='golden_acorn'?' golden-acorn':''}`}><ItemIcon item={key}/><b>{itemName(key)}</b><strong aria-label={`数量 ${qty}`}>×{qty}</strong>{key==='golden_acorn'&&<small>珍稀收藏</small>}{['berry','nut','honey'].includes(key)&&<button className="btn" disabled={busy} onClick={()=>void eat(key)} aria-label={`吃一份${itemName(key)}`}>吃一份</button>}</div>)}</div>:<p className="empty-note">背包还是空的。帮它采集第一份材料吧。</p>}
    <button className="btn help-gather" disabled={busy||remaining===0} onClick={()=>void help()}>{busy?'正在帮忙采集…':remaining===0?'今日已帮忙采集':'帮忙采集'}</button>
    <small className="help-gather-note">{remaining===0?'每天每只动物限 1 次，明日再来。':'每天每只动物限 1 次 · 材料 +1 · 亲密度 +1'}</small>
    {feedback&&<p role="status">{feedback}</p>}{error&&<p className="err" role="alert">{error}</p>}
  </section>
}
