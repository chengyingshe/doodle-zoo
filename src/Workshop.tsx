import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { api, apiFetch } from './api'
import { FOOD_MAP } from './data'
import './workshop.css'

export const ITEMS: Record<string, { label: string; icon: string; tier: number }> = {
  crop_berry:{label:'种植浆果',icon:'●',tier:1},
  berry:{label:'浆果',icon:'●',tier:1},nut:{label:'坚果',icon:'◆',tier:1},honey:{label:'蜂蜜',icon:'▰',tier:1},petal:{label:'花瓣',icon:'✿',tier:1},wood:{label:'木材',icon:'▰',tier:1},stone:{label:'石头',icon:'◆',tier:1},shell:{label:'贝壳',icon:'◒',tier:1},bamboo:{label:'竹子',icon:'Ⅱ',tier:1},
  jam:{label:'果酱',icon:'▣',tier:2},dried_fruit:{label:'干果包',icon:'▧',tier:2},honey_jar:{label:'蜂蜜罐',icon:'▣',tier:2},wood_toy:{label:'木玩具',icon:'♞',tier:2},stone_carving:{label:'石雕',icon:'◆',tier:2},garland:{label:'花环',icon:'❀',tier:2},bamboo_basket:{label:'竹编篮',icon:'▥',tier:2},
  star_candy:{label:'星星糖',icon:'★',tier:3},rainbow_bouquet:{label:'彩虹花束',icon:'✿',tier:3},moonstone:{label:'月光石雕',icon:'☾',tier:3},star_puppet:{label:'星星木偶',icon:'♟',tier:3},golden_acorn:{label:'金橡果',icon:'✦',tier:4},
}
const resourceKeys = new Set(['berry','nut','honey','petal','wood','stone','shell','bamboo'])
export const itemName = (key:string) => ITEMS[key]?.label || FOOD_MAP[key]?.label || key
function ItemIcon({item}:{item:string}) { return resourceKeys.has(item) ? <img src={`/tiles/resources/${item}.svg`} alt=""/> : <span aria-hidden="true">{ITEMS[item]?.icon || FOOD_MAP[item]?.emoji || '◇'}</span> }
export interface Crafting { craft_id?:string; recipe:string; state?:'crafting'|'paused'; station?:number|null; endsAt?:number; startedAt?:number; checkedAt?:number; progress?:number }
export function craftProgress(craft:Crafting) {
  const value=craft.progress ?? (craft.startedAt!==undefined&&craft.endsAt!==undefined&&craft.endsAt>craft.startedAt ? ((craft.checkedAt??Date.now())-craft.startedAt)/(craft.endsAt-craft.startedAt) : undefined)
  return value!==undefined ? Math.max(0,Math.min(1,value)) : undefined
}
export function CraftProgress({craft,compact=false}:{craft?:Crafting|null;compact?:boolean}) {
  if(!craft)return null
  const progress=craftProgress(craft),paused=craft.state==='paused',text=paused?'暂停加工 · 去吃饭休息啦':`加工${itemName(craft.recipe)}`
  return <span className={`${compact?'craft-progress-bubble':'craft-progress'}${paused?' craft-paused':''}`} title={text} data-craft-state={craft.state||'crafting'}>
    {compact&&<span className="craft-progress-ring" style={{'--craft-angle':`${(progress??0)*360}deg`} as CSSProperties} role="progressbar" aria-label={`${itemName(craft.recipe)}加工进度`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.floor((progress??0)*100)}><i>{paused?'Ⅱ':`${Math.floor((progress??0)*100)}%`}</i></span>}
    <span>{text}{progress!==undefined?` ${Math.floor(progress*100)}%`:'中'}</span>
    {!compact&&<progress aria-label={text} max={1} value={progress}/>}
  </span>
}
interface ResourcePoint { id:string; label?:string; item:string; stock:number; reserved?:number; maxStock?:number; tile:[number,number]; gathering?:boolean }
export function WorkshopMap({width,height,scale,world,animals,names={}}:{width:number;height:number;scale:number;world:any;animals:Record<string,any>;names?:Record<string,string>}) {
  const position=(tile:number[]):CSSProperties=>({left:`${(tile[0]+.5)/width*100}%`,top:`${(tile[1]+.5)/height*100}%`,'--map-scale':scale} as CSSProperties)
  const resources=(Array.isArray(world?.resources)?world.resources:Object.entries(world?.resources||{}).map(([id,p])=>({...p as ResourcePoint,id}))) as ResourcePoint[]
  const gathering=new Set(Object.values(animals).filter(a=>a.intent==='gather'||a.action==='gather').map(a=>a.resourceTarget))
  const workers=Object.entries(animals).filter(([,a])=>a.crafting?.state!=='paused'&&a.crafting?.station!=null)
  const queue=Object.entries(animals).filter(([,a])=>a.workshopArrival!=null&&a.crafting?.station==null&&a.crafting?.state!=='paused')
  return <>
    {world?.workshop?.tile&&<div className="workshop-facility" style={position(world.workshop.tile)} title="工坊 · 3 个工位，最多 2 只排队"><img src="/tiles/objects/workshop.svg" alt="工坊小屋"/><b>工坊</b><div className="workshop-stations">{[0,1,2].map(station=>{const worker=workers.find(([,a])=>a.crafting.station===station);return <span key={station} className={worker?'occupied':''} title={worker?`${worker[1].name||names[worker[0]]||`动物 ${worker[0]}`}正在加工`:'空闲工位'}>{station+1}号<br/>{worker?'加工中':'空闲'}</span>})}</div><small className="workshop-queue">排队 {queue.length}/2{queue.length>0&&` · ${queue.map(([id,a])=>a.name||names[id]||`动物 ${id}`).join('、')}`}</small></div>}
    {resources.filter(p=>p.tile&&resourceKeys.has(p.item)).map(p=>{
      const available=Math.max(0,p.stock-(p.reserved??0)),active=(p.reserved??0)>0||p.gathering||gathering.has(p.id),state=available<=0?'empty':active?'gathering':'full',label=`${p.label||itemName(p.item)}资源点：可用 ${available}/${p.maxStock??5}${active?`，预订 ${p.reserved??1}`:''}`
      return <span key={p.id} className={`resource-point resource-${state}${active?' resource-reserved':''}`} data-resource-id={p.id} data-state={state} style={position(p.tile)} title={label} aria-label={label}><ItemIcon item={p.item}/><small>{p.label?`${p.label} `:""}{available}/{p.maxStock??5}{active?' · 预订中':''}</small></span>
    })}
  </>
}
interface Inventory { bag:Record<string,number>; collection:Record<string,number>; version:number }
type HelpStatus='available'|'helped_today'|'daily_limit'|'bag_full'
interface InventoryResponse { inventory?:Record<string,number>|Inventory; bag?:Record<string,number>; collection?:Record<string,number>; version?:number; crafting:Crafting|null; helpedToday?:boolean; helpGather?:{state?:HelpStatus;remaining?:number;resetAt?:string} }
function inventoryOf(data:InventoryResponse):Inventory {
  const nested=data.inventory&&typeof data.inventory.bag==='object'?data.inventory as Inventory:undefined
  const flat=!nested?data.inventory as Record<string,number>|undefined:undefined
  return {bag:data.bag??nested?.bag??Object.fromEntries(Object.entries(flat??{}).filter(([key,qty])=>typeof qty==='number'&&(ITEMS[key]?.tier??1)<3)),collection:data.collection??nested?.collection??Object.fromEntries(Object.entries(flat??{}).filter(([key,qty])=>typeof qty==='number'&&(ITEMS[key]?.tier??1)>=3)),version:data.version??nested?.version??0}
}
export function AnimalBackpack({animalId,deviceId,onChanged}:{animalId:number;deviceId:string;onChanged:()=>void}) {
  const [data,setData]=useState<InventoryResponse|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[feedback,setFeedback]=useState('')
  const epoch=useRef(0),lock=useRef(false)
  async function load(){const version=epoch.current;try{const result=await apiFetch<InventoryResponse>(`/api/animals/${animalId}/inventory?deviceId=${encodeURIComponent(deviceId)}`);if(version===epoch.current){setData(old=>old&&inventoryOf(old).version>inventoryOf(result).version?{...result,...inventoryOf(old),crafting:old.crafting}:result);setError('')}}catch(e){if(version===epoch.current)setError(e instanceof Error?e.message:'背包加载失败')}}
  useEffect(()=>{
    epoch.current++;setData(null);setFeedback('');void load()
    const receive=(e:Event)=>{const animal=(e as CustomEvent).detail?.animals?.[animalId];if(animal?.inventory)setData(old=>{if(!old)return old;const incoming=inventoryOf({inventory:animal.inventory,crafting:animal.crafting});return incoming.version<inventoryOf(old).version?old:{...old,...incoming,crafting:animal.crafting}})}
    const auth=()=>{epoch.current++;setData(null);setFeedback('');void load()},refresh=()=>void load()
    const timer=setInterval(refresh,30000)
    window.addEventListener('zoo-world',receive);window.addEventListener('zoo-auth-change',auth);window.addEventListener('zoo-inventory-refresh',refresh)
    return()=>{epoch.current++;clearInterval(timer);window.removeEventListener('zoo-world',receive);window.removeEventListener('zoo-auth-change',auth);window.removeEventListener('zoo-inventory-refresh',refresh)}
  },[animalId,deviceId])
  async function help(){
    if(lock.current)return;lock.current=true;setBusy(true);setError('');const version=epoch.current
    try{const result=await apiFetch<InventoryResponse&{message?:string}>(`/api/animals/${animalId}/help-gather`,{method:'POST',body:JSON.stringify({deviceId})});if(version!==epoch.current)return;setFeedback(result.message||'帮忙采集成功，材料已放入它的背包，亲密度 +1');setData(old=>old?{...old,...inventoryOf(result),helpGather:{state:'helped_today'}}:old);window.dispatchEvent(new Event('zoo-affinity-refresh'));onChanged();await load();const snapshot=await api.worldSnapshot();if(version===epoch.current)window.dispatchEvent(new CustomEvent('zoo-world',{detail:snapshot}))}
    catch(e){if(version!==epoch.current)return;await load();if(version===epoch.current)setError(e instanceof Error?e.message:'采集失败，请重试')}
    finally{lock.current=false;setBusy(false)}
  }
  if(!data)return <section className="animal-backpack" aria-label="动物背包"><p role="status">{error||'正在查看它的背包…'}</p>{error&&<button className="btn" onClick={()=>void load()}>重试</button>}</section>
  const inventory=inventoryOf(data),entries=Object.entries(inventory.bag).filter(([,qty])=>qty>0),collection=Object.entries(inventory.collection).filter(([,qty])=>qty>0),used=entries.reduce((total,[,qty])=>total+qty,0)
  const status:HelpStatus=data.helpGather?.state??(data.helpedToday?'helped_today':used>=30?'bag_full':'available')
  const helpLabels:Record<HelpStatus,string>={available:'帮忙采集',helped_today:'今日已帮过',daily_limit:'该动物今日名额已满',bag_full:'背包已满'}
  const grid=(items:[string,number][],collect=false)=><div className={`animal-inventory-grid${collect?' collection-grid':''}`}>{items.map(([key,qty])=><div key={key} className={`animal-item tier-${ITEMS[key]?.tier||1}${key==='golden_acorn'?' golden-acorn':''}`}><ItemIcon item={key}/><b>{itemName(key)}</b><strong aria-label={`数量 ${qty}`}>×{qty}</strong><small>{collect?(key==='golden_acorn'?'珍稀收藏':'精品收藏'):`${qty}/12 件`}</small></div>)}</div>
  return <section className="animal-backpack" aria-label="动物背包" data-inventory-version={inventory.version}>
    <div className="backpack-heading"><h3>它的背包</h3><small>{used}/30 件 · 单种上限 12 件</small></div>
    <p className="backpack-note">动物采集、收获与加工所得，不是访客的喂食背包。加工预留材料暂不计入可用背包。</p>
    <CraftProgress craft={data.crafting}/>
    {entries.length?grid(entries):<p className="empty-note">背包还是空的。帮它采集第一份材料吧。</p>}
    <h3>收藏墙</h3><p className="backpack-note">精品与金橡果不占背包容量。</p>{collection.length?grid(collection,true):<p className="empty-note">等待它的第一件精品。</p>}
    <button className="btn help-gather" data-help-state={status} disabled={busy||status!=='available'} onClick={()=>void help()}>{busy?'正在帮忙采集…':helpLabels[status]}</button>
    <small className="help-gather-note">每位访客每天每只动物限 1 次，每只动物每天最多接受 3 次。按北京时间自然日重置；成功材料 +1、亲密度 +1。</small>
    <details className="workshop-recipes"><summary>工坊配方</summary><ul><li>果酱：浆果 ×3</li><li>干果包：坚果 ×2</li><li>蜂蜜罐：蜂蜜 ×2</li><li>木玩具：木材 ×2</li><li>石雕：石头 ×2</li><li>花环：花瓣 ×3</li><li>竹编篮：竹子 ×2</li><li>星星糖：蜂蜜罐 ×1 + 果酱 ×1</li><li>彩虹花束：花环 ×1 + 干果包 ×1</li><li>月光石雕：石雕 ×1 + 贝壳 ×2</li><li>星星木偶：木玩具 ×1 + 花环 ×1</li></ul></details>
    {feedback&&<p role="status">{feedback}</p>}{error&&<p className="err" role="alert">{error}</p>}
  </section>
}
