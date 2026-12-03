import { useEffect, useMemo, useState } from 'react'
import { ReleaseButton } from './ReleaseAnimal'
import { api } from './api'
import { FOOD_MAP, FOODS, dietFor, type Animal } from './data'

const ACTIONS: Record<string,string> = { move:'散步', rest:'休息', sleep:'睡觉', play:'玩耍', eat:'觅食', self_forage:'自主觅食', drink:'饮水' }
const n = (v:unknown) => typeof v === 'number' ? Math.round(v) : Number(v || 0)
const dateText = (v:unknown) => v ? new Date(String(v)).toLocaleString() : '还没有互动'

interface Props {
  animal: Animal; deviceId: string; nickname: string; inventory: Record<string,number>
  canRelease: boolean; onRelease:(animal:Animal)=>void
  onClose:()=>void; onGraph:(id:number)=>void; onAnimal:(id:number)=>void
  onChanged:()=>Promise<void>|void; notify:(message:string)=>void
}
export default function AnimalPanel({ animal, deviceId, nickname, inventory, onClose, onGraph, onAnimal, onChanged, notify, canRelease, onRelease }:Props) {
  const [data,setData]=useState<any>(null), [error,setError]=useState(''), [busy,setBusy]=useState('')
  const [localAnimal,setLocalAnimal]=useState(animal), [open,setOpen]=useState('interaction')
  async function load(){try{setData(await api.panel(animal.id,deviceId));setError('')}catch(e){setError(e instanceof Error?e.message:'面板加载失败')}}
  useEffect(()=>{setLocalAnimal(animal);load()},[animal.id,deviceId])
  useEffect(()=>{const es=new EventSource('/api/world/stream');es.onmessage=e=>{try{const x=JSON.parse(e.data);if(x.actor_id===animal.id||x.target_id===animal.id||x.type==='animal_farewell'||x.type==='animal_removed')load()}catch{}};return()=>es.close()},[animal.id,deviceId])
  const relationships=useMemo(()=>[...(data?.relationships||[])].sort((a,b)=>n(b.affinity)-n(a.affinity)),[data])
  const state=data?.currentState?.state||{}, mains=dietFor(localAnimal.species,localAnimal.customFoods), mainNames=mains.map(f=>FOOD_MAP[f]?.label||f).join('、')||'合适的主食'
  async function feed(foodId:string){
    setBusy(`feed-${foodId}`)
    try {
      const result:any=await api.interact(localAnimal.id,'feed',deviceId,nickname,foodId)
      const food=FOOD_MAP[foodId], effect=result.feedEffect, before=n(state.satiety ?? localAnimal.satiety), after=result.state?.satiety ?? result.animal?.satiety
      if(result.animal)setLocalAnimal(result.animal)
      if(result.state)setData((old:any)=>({...old,currentState:{...(old?.currentState||{}),state:result.state}}))
      if(effect==='main')notify(`吃得很香！饱食 +${Math.max(0,n(after)-n(before))||30}`)
      else if(effect==='supplement')notify(`还行，它更爱吃${mainNames}（已消耗 1 个${food?.label||foodId}）`)
      else notify(`它不爱吃${food?.label||foodId}，主食是${mainNames}（已消耗 1 个）`)
      await onChanged(); await load()
    } catch(e){notify(e instanceof Error?e.message:'喂食失败')} finally{setBusy('')}
  }
  async function action(kind:'pet'|'soothe'|'call'){
    setBusy(kind);try{await api.event(localAnimal.id,kind,deviceId,nickname);notify(kind==='pet'?`轻轻抚摸了 ${localAnimal.name}`:kind==='soothe'?`已安抚 ${localAnimal.name}`:`${localAnimal.name} 听见你的呼唤了`);await onChanged();await load()}catch(e){notify(e instanceof Error?e.message:'互动失败')}finally{setBusy('')}
  }
  async function rate(stars:number){setBusy('rate');try{await api.rate(localAnimal.id,stars,deviceId,nickname);notify(`给 ${localAnimal.name} 打了 ${stars} 星`);await onChanged()}catch(e){notify(e instanceof Error?e.message:'打分失败')}finally{setBusy('')}}
  const section=(id:string,title:string,body:React.ReactNode)=><section className="panel-block collapsible"><button className="section-toggle" onClick={()=>setOpen(open===id?'':id)}><b>{title}</b><span>{open===id?'⌃':'⌄'}</span></button>{open===id&&<div className="section-body">{body}</div>}</section>
  if(!data)return <div className="modal" onClick={onClose}><div className="card animal-panel" onClick={e=>e.stopPropagation()}><button className="panel-close" onClick={onClose}>×</button><p>{error||'正在打开动物档案…'}</p></div></div>
  const plan=data.todayPlan?.plan||[], memories=data.recentMemories||[], actionName=data.currentState?.action||'rest'
  return <div className="modal" onClick={onClose}><div className="card animal-panel" onClick={e=>e.stopPropagation()}>
    <button className="panel-close" aria-label="关闭" onClick={onClose}>×</button>
    <div className="panel-head"><img src={data.animal.mediumUrl || data.animal.imageUrl} alt={data.animal.name}/><div><h2>{data.animal.name}</h2><p>{data.animal.speciesLabel} · {data.animal.habitat}</p><span className="access-tag">{data.access==='owner'?'主人：我':'公开档案 · 可互动'}</span></div></div>
    <div className="status-strip"><div><span>饱食</span><meter min="0" max="100" value={n(state.satiety)}/><b>{n(state.satiety)}</b></div><div><span>体力</span><meter min="0" max="100" value={n(state.energy||70)}/><b>{n(state.energy||70)}</b></div><div><span>心情</span><meter min="0" max="100" value={n(state.mood||70)}/><b>{n(state.mood||70)}</b></div></div>
    <section className="panel-block interaction-block"><h3>一起互动 <small>正在{ACTIONS[actionName]||actionName}</small></h3>
      <div className="inventory-feed">{FOODS.filter(f=>(inventory[f.id]||0)>0).map(f=><button disabled={!!busy} key={f.id} onClick={()=>feed(f.id)}>{f.emoji}<b>{f.label}</b><span>×{inventory[f.id]}</span>{mains.includes(f.id)&&<em>主食</em>}</button>)}</div>
      {!Object.values(inventory).some(Boolean)&&<p className="empty-note">背包是空的，去地图上点采集点拿食物。</p>}
      <div className="interaction-actions"><button className="btn" disabled={!!busy} onClick={()=>action('pet')}>🤲 抚摸</button><button className="btn" disabled={!!busy} onClick={()=>action('soothe')}>💗 安抚</button><button className="btn" disabled={!!busy} onClick={()=>action('call')}>📣 呼唤</button></div>
      <div className="rating-row"><span>给它打分</span>{localAnimal.isMine?<small>自己的动物不能打分</small>:[1,2,3,4,5].map(s=><button disabled={!!busy||!!localAnimal.myStars} className={localAnimal.myStars>=s?'star on':'star'} key={s} onClick={()=>rate(s)}>★</button>)}</div>
    </section>
    {section('plan','今日安排',plan.length?<div className="daily-plan">{plan.map((x:any,i:number)=><div key={i}><time>{x.start}–{x.end}</time><b>{x.label||ACTIONS[x.activity]||x.activity}</b></div>)}</div>:<p>今日安排正在准备。</p>)}
    {section('thought','它最近在想什么',<blockquote>{data.reflection?.thought||'今天还没有新的想法。'}</blockquote>)}
    {section('memory','最近记忆',memories.length?memories.map((m:any)=><div className="memory-row" key={m.id}><span>💭</span><b>{m.content}</b><time>{dateText(m.ts)}</time></div>):<p>最近还没有留下显著记忆。</p>)}
    {section('relations','关系',relationships.length?relationships.map((r:any)=><button className="relation-row" key={`${r.a_id}-${r.b_id}`} onClick={()=>onAnimal(r.other_id||r.otherId||(r.a_id===animal.id?r.b_id:r.a_id))}><b>{r.other_name}</b><span>{r.kind}</span><small>{r.summary}</small><i>打开档案 →</i></button>):<p>还没有关系记录。</p>)}
    {error&&<p className="err">{error}</p>}<button className="btn graph-link" onClick={()=>onGraph(animal.id)}>查看全园关系图谱</button>
    {canRelease && <div className="panel-release"><ReleaseButton animal={animal} onRelease={onRelease} disabled={!!busy}/></div>}
  </div></div>
}
