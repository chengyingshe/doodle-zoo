import { FriendsPanel } from './Theater'
import './InteractionFixes.css'
import { AnimalBackpack } from './Workshop'
import { GrowthCard, feedGreeting } from './Growth'
import './AuthTrust.css'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { ReleaseButton } from './ReleaseAnimal'
import { api } from './api'
import { FOOD_MAP, FOODS, dietFor, type Animal } from './data'

const habitatName = (habitat: string) => ({ 水池: '水池与海滩', 雪地: '雪地（雪山观景台）' }[habitat] || habitat)
const relationName = (kind: string) => ({ 熟悉: '玩伴', 陌生: '淡漠', 捕食: '捕食本能', friend: '好友', friendly: '好友', close: '亲密', intimate: '亲密', playmate: '玩伴', familiar: '玩伴', tense: '紧张', tension: '紧张', fear: '敬畏', awe: '敬畏', predator: '捕食本能', predation: '捕食本能', predatory: '捕食本能', neutral: '淡漠', indifferent: '淡漠', stranger: '淡漠' }[kind] || kind || '未分类')
const TRUST_HELP = '信任度表示动物在相处中积累的安全感，越高越愿意亲近对方（0～1）'
function TrustTooltip({ trust }: { trust: number }) {
  const id = useId()
  const [dismissed, setDismissed] = useState(false)
  return <span className={`trust-help${dismissed ? ' tooltip-dismissed' : ''}`} onMouseEnter={()=>setDismissed(false)} onFocus={()=>setDismissed(false)} onKeyDown={e=>{if(e.key==='Escape'){setDismissed(true);e.stopPropagation()}}} aria-describedby={id} tabIndex={0}>
    信任度 {Number(trust).toFixed(2)} ⓘ
    <span className="trust-tooltip" id={id} role="tooltip">{TRUST_HELP}</span>
  </span>
}

const ACTIONS: Record<string,string> = { move:'散步', rest:'休息', sleep:'睡觉', play:'玩耍', eat:'觅食', self_forage:'自主觅食', drink:'饮水', gather:'采集', craft:'加工' }
const n = (v:unknown) => typeof v === 'number' ? Math.round(v) : Number(v || 0)
const dateText = (v:unknown) => v ? new Date(String(v)).toLocaleString() : '还没有互动'
export function scheduleStatus(start: string, end: string, hhmm?: string): 'current' | 'past' | 'upcoming' {
  const minutes = (value?: string) => { const match = /^(\d{1,2}):(\d{2})$/.exec(value || ''); return match ? Number(match[1]) * 60 + Number(match[2]) : NaN }
  const now = minutes(hhmm), from = minutes(start), to = minutes(end)
  if (![now, from, to].every(Number.isFinite)) return 'upcoming'
  const wraps = to < from
  if (wraps ? now >= from || now < to : now >= from && now < to) return 'current'
  return !wraps && now >= to ? 'past' : 'upcoming'
}

interface Props {
  animal: Animal; deviceId: string; nickname: string; inventory: Record<string,number>
  canRelease: boolean; onRelease:(animal:Animal)=>void
  onClose:()=>void; onGraph:(id:number)=>void; onAnimal:(id:number)=>void
  onChanged:()=>Promise<void>|void; notify:(message:string)=>void
}
export default function AnimalPanel({ animal, deviceId, nickname, inventory, onClose, onGraph, onAnimal, onChanged, notify: _notify, canRelease, onRelease }:Props) {
  const [tab,setTab]=useState<'profile'|'backpack'>('profile')
  const [data,setData]=useState<any>(null), [error,setError]=useState(''), [busy,setBusy]=useState('')
  const [localAnimal,setLocalAnimal]=useState(animal), [open,setOpen]=useState<string[]>([]), [feedback,setFeedback]=useState(''), [showAll,setShowAll]=useState(false), [localInventory,setLocalInventory]=useState(inventory)
  function notify(message:string) { setFeedback(message); window.dispatchEvent(new CustomEvent('zoo-toast', { detail: message })) }
  useEffect(()=>setLocalInventory(inventory),[inventory])
  const loadEpoch=useRef(0),greeted=useRef(false)
  async function load(){const version=loadEpoch.current;try{const result:any=await api.panel(animal.id,deviceId);if(version!==loadEpoch.current)return;setData(result);window.dispatchEvent(new Event('zoo-affinity-refresh'));if(result.affinity?.points>=30&&!greeted.current){greeted.current=true;window.dispatchEvent(new CustomEvent('zoo-greeting',{detail:{animalId:animal.id,text:result.greeting||result.affinity.greeting||`${nickname}，你来啦！`}}))}setError('')}catch(e){if(version===loadEpoch.current)setError(e instanceof Error?e.message:'面板加载失败')}}
  useEffect(()=>{loadEpoch.current++;greeted.current=false;setLocalAnimal(animal);setData(null);setFeedback('');setShowAll(false);void load();const auth=()=>{loadEpoch.current++;greeted.current=false;setData(null);setFeedback('');void load()};window.addEventListener('zoo-auth-change',auth);return()=>{loadEpoch.current++;window.removeEventListener('zoo-auth-change',auth)}},[animal.id,deviceId])
  useEffect(()=>{const es=new EventSource('/api/world/stream');es.onmessage=e=>{try{const x=JSON.parse(e.data);if(x.actor_id===animal.id||x.animalId===animal.id||x.target_id===animal.id||x.type==='animal_farewell'||x.type==='animal_removed')void load()}catch{}};return()=>es.close()},[animal.id,deviceId])
  const relationships=useMemo(()=>[...(data?.relationships||[])].sort((a,b)=>n(b.affinity)-n(a.affinity)),[data])
  const state=data?.currentState?.state||{}, mains=dietFor(localAnimal.species,localAnimal.customFoods), mainNames=mains.map(f=>FOOD_MAP[f]?.label||f).join('、')||'合适的主食'
  async function feed(foodId:string){
    setBusy(`feed-${foodId}`)
    try {
      const result:any=await api.interact(localAnimal.id,'feed',deviceId,nickname,foodId)
      const food=FOOD_MAP[foodId], effect=result.feedEffect, before=n(state.satiety ?? localAnimal.satiety), after=result.state?.satiety ?? result.animal?.satiety
      if(result.inventory)setLocalInventory(result.inventory)
      if(result.animal)setLocalAnimal(result.animal)
      if(result.state)setData((old:any)=>({...old,currentState:{...(old?.currentState||{}),state:result.state}}))
      const gainText = after == null ? '正在更新饱食状态' : `饱食 +${Math.max(0,n(after)-n(before))}`
      if(effect==='full' || (before >= 100 && after != null && n(after) >= 100))notify('它已经吃饱啦，饱食 +0，稍后再来喂食吧')
      else if(effect==='main')notify(`${result.affinityFeedback||feedGreeting(result.affinity?.points??data?.affinity?.points??0)}！${gainText}`)
      else if(effect==='supplement')notify(`还行，它更爱吃${mainNames}，${gainText}（已消耗 1 个${food?.label||foodId}）`)
      else notify(`它不爱吃${food?.label||foodId}，主食是${mainNames}，${gainText}（已消耗 1 个）`)
      await onChanged(); await load()
    } catch(e){notify(e instanceof Error?e.message:'喂食失败')} finally{setBusy('')}
  }
  async function action(kind:'pet'|'soothe'|'call'){
    setBusy(kind);try{await api.event(localAnimal.id,kind,deviceId,nickname);notify(kind==='pet'?`轻轻抚摸了 ${localAnimal.name}`:kind==='soothe'?`已安抚 ${localAnimal.name}`:`${localAnimal.name} 听见你的呼唤了`);await onChanged();await load()}catch(e){notify(e instanceof Error?e.message:'互动失败')}finally{setBusy('')}
  }
  async function rate(stars:number){setBusy('rate');try{await api.rate(localAnimal.id,stars,deviceId,nickname);setLocalAnimal(a=>({...a,myStars:stars}));setData((d:any)=>({...d,animal:{...d.animal,myStars:stars}}));notify(`给 ${localAnimal.name} 打了 ${stars} 星`);await onChanged();await load()}catch(e){notify(e instanceof Error?e.message:'打分失败')}finally{setBusy('')}}
  const section=(id:string,title:string,body:React.ReactNode)=><section className="panel-block collapsible"><button className="section-toggle" onClick={()=>setOpen(ids=>ids.includes(id)?ids.filter(x=>x!==id):[...ids,id])}><b>{title}</b><span>{open.includes(id)?'⌃':'⌄'}</span></button>{open.includes(id)&&<div className="section-body">{body}</div>}</section>
  if(!data)return <div className="modal" onClick={onClose}><div className="card animal-panel" onClick={e=>e.stopPropagation()}><button className="panel-close" onClick={onClose}>×</button><p>{error||'正在打开动物档案…'}</p></div></div>
  const plan=data.todayPlan?.plan||[], memories=data.recentMemories||[], actionName=data.currentState?.action||'rest'
  return <div className="modal" onClick={onClose}><div className="card animal-panel" onClick={e=>e.stopPropagation()}>
    <button className="panel-close" aria-label="关闭" onClick={onClose}>×</button>
    <div className="panel-head"><img src={data.animal.mediumUrl || data.animal.imageUrl} alt={data.animal.name}/><div><h2>{data.animal.name}</h2><p>{data.animal.speciesLabel} · {habitatName(data.animal.habitat)}</p><span className="access-tag">{data.access==='owner'?'主人：我':'公开档案 · 可互动'}</span></div></div>
    <div className="panel-tabs" role="tablist" aria-label="动物档案页签"><button id="animal-profile-tab" role="tab" aria-selected={tab==='profile'} aria-controls="animal-profile" onClick={()=>setTab('profile')}>档案与互动</button><button id="animal-backpack-tab" role="tab" aria-selected={tab==='backpack'} aria-controls="animal-backpack" onClick={()=>setTab('backpack')}>背包</button></div>
    {tab==='backpack'&&<div id="animal-backpack" role="tabpanel" aria-labelledby="animal-backpack-tab"><AnimalBackpack key={animal.id} animalId={animal.id} deviceId={deviceId} onChanged={()=>{void load();void onChanged()}}/></div>}
    <div id="animal-profile" role="tabpanel" aria-labelledby="animal-profile-tab" hidden={tab!=='profile'}>
    <GrowthCard growth={data.growth} affinity={data.affinity}/>
    {data.affinity?.points>=30&&<p className="affinity-greeting" role="status">{data.greeting||data.affinity.greeting||`${nickname}，你来啦！`}</p>}
    <div className="status-strip"><div className={n(state.satiety)<35?'status-warning':''}><span>饱食</span><meter low={35} optimum={100} min="0" max="100" value={n(state.satiety)}/><b>{n(state.satiety)}</b></div><div className={n(state.energy ?? 70)<35?'status-warning':''}><span>体力</span><meter low={35} optimum={100} min="0" max="100" value={n(state.energy ?? 70)}/><b>{n(state.energy ?? 70)}</b></div><div className={n(state.mood ?? 70)<35?'status-warning':''}><span>心情</span><meter low={35} optimum={100} min="0" max="100" value={n(state.mood ?? 70)}/><b>{n(state.mood ?? 70)}</b></div></div>
    <section className="panel-block interaction-block"><h3>一起互动 <small>正在{ACTIONS[actionName]||actionName}</small></h3>
      <div className="inventory-feed">{FOODS.filter(f=>(localInventory[f.id]||0)>0).map(f=><button disabled={!!busy} key={f.id} onClick={()=>feed(f.id)}>{f.emoji}<b>{f.label}</b><span>×{localInventory[f.id]}</span>{mains.includes(f.id)&&<em>主食</em>}</button>)}</div>
      {!Object.values(localInventory).some(Boolean)&&<p className="empty-note">背包是空的，去地图上点采集点拿食物。</p>}
      <div className="interaction-actions"><button className="btn" disabled={!!busy} onClick={()=>action('pet')}>🤲 抚摸</button><button className="btn" disabled={!!busy} onClick={()=>action('soothe')}>💗 安抚</button><button className="btn" disabled={!!busy} onClick={()=>action('call')}>📣 呼唤</button></div>
      <div className="rating-row"><span>给它打分</span><small>平均 {data.animal.ratingAvg ?? localAnimal.ratingAvg ?? '暂无'} 星</small>{(data.isMine ?? data.animal.isMine ?? (data.access==='owner' || localAnimal.isMine))?<small>自己的动物不能打分</small>:[1,2,3,4,5].map(s=><button disabled={!!busy||!!(data.myStars || data.animal.myStars || localAnimal.myStars)} className={(data.myStars || data.animal.myStars || localAnimal.myStars)>=s?'star on':'star'} key={s} onClick={()=>rate(s)}>★</button>)}</div>
      {feedback && <p className="interaction-feedback" role="status">{feedback}</p>}
    </section>
    {section('plan','今日安排',<>{data.gameTime && <p className="plan-clock">游戏第 {data.gameTime.day} 天 · {data.gameTime.hhmm} · {data.gameTime.phase}</p>}{plan.length?<div className="daily-plan">{plan.map((x:any,i:number)=>{const status=scheduleStatus(x.start,x.end,data.gameTime?.hhmm);return <div key={i} className={`plan-${status}`} aria-current={status==='current'?'step':undefined}><time>{x.start}–{x.end}</time><b>{x.label||ACTIONS[x.activity]||x.activity}</b>{status==='current'&&<small>正在进行</small>}{status==='past'&&<small>已结束</small>}</div>})}</div>:<p>今日安排正在准备。</p>}</>)}
    {section('thought','它最近在想什么',<><time>{data.reflection?.reflection_date ? dateText(data.reflection.reflection_date) : ''}</time><blockquote>{data.reflection?.thought||'今天还没有新的想法。'}</blockquote></>)}
    {section('memory','最近记忆',memories.length?memories.map((m:any)=><div className="memory-row" key={m.id}><span>💭</span><b>{m.content}</b><time>{dateText(m.ts)}</time></div>):<p>最近还没有留下显著记忆。</p>)}
    <FriendsPanel key={animal.id} id={animal.id} onAnimal={onAnimal}/>
    {section('relations','关系',relationships.length?<>{Object.entries((showAll?relationships:relationships.slice(0,8)).reduce((groups:Record<string,any[]>,r:any)=>{const key=relationName(r.kind);(groups[key] ||= []).push(r);return groups},{} as Record<string,any[]>)).map(([kind,items])=><div key={kind}><h4>{kind}</h4>{(items as any[]).map((r:any)=><button className="relation-row" key={`${r.a_id}-${r.b_id}`} onClick={()=>onAnimal(r.other_id||r.otherId||(r.a_id===animal.id?r.b_id:r.a_id))}><b>{r.other_name}</b>{r.trust != null && <TrustTooltip trust={r.trust}/>}<small>{r.summary}</small><i>打开档案 →</i></button>)}</div>)}{relationships.length>8&&<button className="btn small" onClick={()=>setShowAll(!showAll)}>{showAll?'收起':`展开全部 ${relationships.length} 条关系`}</button>}</>:<p>还没有关系记录。</p>)}
    {error&&<p className="err">{error}</p>}<button className="btn graph-link" onClick={()=>onGraph(animal.id)}>查看全园关系图谱</button>
    {canRelease && <div className="panel-release"><ReleaseButton animal={animal} onRelease={onRelease} disabled={!!busy}/></div>}
    </div>
  </div></div>
}
