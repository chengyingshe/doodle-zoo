import { useEffect, useMemo, useState } from 'react'
import { api } from './api'

const LABELS: Record<string, string> = {
  satiety: '饱食', energy: '体力', mood: '心情', vigilance: '警觉',
  boldness: '勇敢', curiosity: '好奇', sociability: '合群', playfulness: '爱玩', independence: '独立', patience: '耐心',
  ferocity: '凶猛', speed: '速度', size: '体型', defense: '防御', adaptability: '适应',
}
const ACTIONS: Record<string, string> = { move: '散步', rest: '休息', sleep: '睡觉', play: '玩耍', interact: '互动', eat: '觅食', self_forage: '自主觅食', drink: '饮水', encounter_play: '和伙伴玩耍', encounter_yield: '相遇后退让', encounter_confront: '短暂对峙' }
const n = (v: unknown) => typeof v === 'number' ? Math.round(v * 10) / 10 : Number(v || 0)
const dateText = (v: unknown) => v ? new Date(String(v)).toLocaleString() : '还没有互动'

export default function AnimalPanel({ animalId, deviceId, onClose, onGraph }: { animalId: number; deviceId: string; onClose: () => void; onGraph: (id: number) => void }) {
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  const [openReason, setOpenReason] = useState('')
  async function load() {
    try { setData(await api.panel(animalId, deviceId)); setError('') }
    catch (e) { setError(e instanceof Error ? e.message : '面板加载失败') }
  }
  useEffect(() => { load() }, [animalId, deviceId])
  useEffect(() => {
    const es = new EventSource('/api/world/stream')
    es.onmessage = (e) => { try { const x = JSON.parse(e.data); if (x.actor_id === animalId || x.target_id === animalId) load() } catch { /* reconnect handled by EventSource */ } }
    return () => es.close()
  }, [animalId, deviceId])
  const relationships = useMemo(() => [...(data?.relationships || [])].sort((a, b) => n(b.affinity) - n(a.affinity)), [data])
  if (!data) return <div className="modal"><div className="card"><p>{error || '正在打开动物面板…'}</p><button className="btn" onClick={onClose}>关闭</button></div></div>
  const state = data.currentState?.state || {}
  const action = data.currentState?.action || 'rest'
  const events = data.recentEvents || []
  const memories = data.recentMemories || []
  const nowHm = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date())
  const plan = data.todayPlan?.plan || []
  return (
    <div className="modal" onClick={onClose}><div className="card animal-panel" onClick={(e) => e.stopPropagation()}>
      <div className="panel-head"><img src={data.animal.imageUrl} alt={data.animal.name} /><div><span className="access-tag">{data.access === 'owner' ? '我的动物 · 完整面板' : '公开档案'}</span><h2>{data.animal.name}</h2><p>{data.animal.speciesLabel}{data.animal.isCustom && <em className="custom-species-tag">自创物种</em>} · {data.animal.habitat}</p></div></div>
      {data.access === 'owner' && <>
        <section className="panel-block"><h3>实时状态</h3><p className="doing">正在{ACTIONS[action] || action}</p><div className="meter-grid">{['satiety','energy','mood','vigilance'].map(k => <div key={k}><span>{LABELS[k]}</span><meter min="0" max="100" value={n(state[k])}/><b>{n(state[k])}</b></div>)}</div></section>
        <section className="panel-block"><h3>属性档案 <small>浅色为出生基线，实色为当前值</small></h3>{['traits','attrs'].map(group => <div key={group} className="attribute-list">{Object.keys(data.attributes?.[group]?.base || {}).map(k => { const baseRaw=data.attributes[group].base[k]; const base=n(typeof baseRaw==='object'?baseRaw.value:baseRaw); const now=n(data.attributes[group].now[k]); const reason=typeof baseRaw==='object'?baseRaw.reason:'出生分析'; return <button key={k} className="attribute" onClick={()=>setOpenReason(openReason===`${group}.${k}`?'':`${group}.${k}`)}><span>{LABELS[k]||k}</span><span className="compare"><i style={{width:`${base*10}%`}}/><em style={{width:`${now*10}%`}}/></span><b>{now} / {base}</b>{openReason===`${group}.${k}`&&<small>{reason}；当前相对基线 {now===base?'没有变化':`${now>base?'增加':'降低'} ${Math.abs(now-base).toFixed(1)}`}</small>}</button>})}</div>)}</section>
      </>}
      <section className="panel-block"><h3>今日安排 <small>{data.todayPlan?.source==='llm'?'结合性格与记忆生成':'规则作息'}</small></h3>{plan.length===0?<p>今日安排正在准备。</p>:<div className="daily-plan">{plan.map((item:any,i:number)=>{const active=String(item.start)<=nowHm&&nowHm<=String(item.end);return <div className={active?'active':''} key={`${item.start}-${i}`}><time>{item.start}–{item.end}</time><b>{item.label||ACTIONS[item.activity]||item.activity}</b>{active&&<span>现在</span>}</div>})}</div>}</section>
      <section className="panel-block reflection"><h3>它最近在想什么</h3><blockquote>{data.reflection?.thought||'今天还没有形成新的反思。'}</blockquote>{data.reflection?.impression&&<small>对伙伴的新印象：{data.reflection.impression}</small>}</section>
      <section className="panel-block"><h3>最近记忆</h3>{memories.length===0?<p>最近还没有留下显著记忆。</p>:memories.map((m:any)=><div className="memory-row" key={m.id}><span>{m.importance>=7?'✨':m.importance>=4?'💭':'·'}</span><b>{m.content}</b><time>{dateText(m.ts)}</time></div>)}</section>
      <section className="panel-block"><h3>关系列表</h3>{relationships.length===0?<p>还没有关系记录。</p>:relationships.map((r:any)=><button className="relation-row" key={`${r.a_id}-${r.b_id}`} onClick={()=>onGraph(animalId)}><b>{r.other_name}</b><span>{r.kind}</span><span>亲密 {n(r.affinity)} · 信任 {n(r.trust)}</span><small>{r.summary}<br/>最近互动：{dateText(r.last_interaction_at)}</small></button>)}</section>
      {data.access==='owner'&&<section className="panel-block"><h3>近期动态</h3>{events.length===0?<p>最近很安静。</p>:events.slice(0,8).map((e:any)=><div className="event-row" key={e.id}><b>{ACTIONS[e.action]||e.action}</b><span>{e.speech||e.delta?.reason||''}</span><time>{dateText(e.ts)}</time></div>)}</section>}
      {error && <p className="err">{error}</p>}<div className="row"><button className="btn primary" onClick={()=>onGraph(animalId)}>查看全园关系图谱</button><button className="btn" onClick={onClose}>关闭</button></div>
    </div></div>
  )
}
