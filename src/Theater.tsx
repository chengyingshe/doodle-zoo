import { useEffect, useRef, useState } from 'react'
import './Theater.css'

export type Participant = { id:number; name:string; species:string; habitat:string }
export type Interaction = { id:number; actor_type?:string; actor_id:number; target_id:number|null; actor:Participant; target:Participant|null; text:string; event_type:string; game_hhmm:string; game_day:string }
export const interactionIcons:Record<string,string> = {director_briefing:'📌',director_comment:'🧑‍🌾',keeper_feed:'🧺',vet_comfort:'🤍',visit:'👋',play:'❤️',groom:'🐾',confront:'💢',steal_crop:'🥕',help_gather:'🧺',craft_done:'✦',harvest_gift:'🎁'}
type Page = { briefing?:Interaction|null; events:Interaction[]; next_before_id:number|null }
export async function theaterRead<T>(path:string, signal?:AbortSignal):Promise<T> {
  const response = await fetch(`/api/${path}`, {signal})
  if (!response.ok) throw new Error('园中动态暂未连接')
  return response.json()
}
export function useTheater() {
  const [events,setEvents] = useState<Interaction[]>([]), [live,setLive] = useState<number[]>([])
  const [briefing,setBriefing]=useState<Interaction|null>(null)
  const newest = useRef(0)
  useEffect(()=>{
    const controller = new AbortController()
    const merge = (items:Interaction[])=>{
      if (!items.length || controller.signal.aborted) return
      setEvents(old=>[...new Map([...old,...items].map(e=>[e.id,e])).values()].sort((a,b)=>b.id-a.id).slice(0,2000))
    }
    let generation = 0
    const catchUp = async()=>{
      const current = ++generation, floor = newest.current
      let before:number|null = null
      const items:Interaction[] = []
      do {
        const page:Page = await theaterRead(`world/interactions?limit=${floor?100:50}${before?'&before_id='+before:''}`,controller.signal)
        if(!before&&current===generation)setBriefing(page.briefing??null)
        items.push(...page.events.filter(e=>e.id>floor))
        before = floor && page.events.every(e=>e.id>floor) ? page.next_before_id : null
      } while(before && current===generation)
      if(current===generation) {
        newest.current = Math.max(floor,...items.map(e=>e.id))
        merge(items)
      }
    }
    const retry = ()=>void catchUp().catch(()=>{})
    const timers = new Set<number>()
    const receive = (event:Event)=>{
      try {
        const item:Interaction = JSON.parse((event as MessageEvent).data)
        if(item.event_type==='director_briefing')setBriefing(item)
        merge([item]);setLive(ids=>[...new Set([item.id,...ids])])
        const timer=window.setTimeout(()=>{timers.delete(timer);setLive(ids=>ids.filter(i=>i!==item.id))},6500)
        timers.add(timer)
      } catch { /* ignore malformed messages */ }
    }
    window.addEventListener('zoo-theater-open',retry)
    window.addEventListener('zoo-theater-event',receive)
    retry()
    const interval=window.setInterval(retry,30000)
    return ()=>{controller.abort();clearInterval(interval);timers.forEach(clearTimeout);window.removeEventListener('zoo-theater-open',retry);window.removeEventListener('zoo-theater-event',receive)}
  },[])
  return {events,live,briefing}
}

export function TheaterFeed({events,live,briefing,onFocus}:{events:Interaction[];live:number[];briefing:Interaction|null;onFocus:(e:Interaction)=>void}) {
  const [open,setOpen]=useState(()=>!matchMedia('(max-width: 600px)').matches)
  useEffect(()=>{const show=()=>setOpen(true);window.addEventListener('zoo-show-theater',show);return()=>window.removeEventListener('zoo-show-theater',show)},[])
  const [hold,setHold]=useState(false),[paused,setPaused]=useState(false),[visible,setVisible]=useState(events)
  useEffect(()=>{if(!hold&&!paused)setVisible(events)},[events,hold,paused])
  return <section className="theater-feed" aria-label="园中动态">
    <div className="theater-title"><button type="button" aria-expanded={open} onClick={()=>setOpen(!open)}>🎭 园中动态 {open?'▾':'▴'}</button>{open&&<button type="button" aria-pressed={paused} onClick={()=>setPaused(!paused)}>{paused?'继续':'暂停'}</button>}</div>
    {open&&<div className="theater-list" onPointerEnter={e=>{if(e.pointerType==='mouse')setHold(true)}} onPointerLeave={()=>setHold(false)} onPointerDown={()=>setHold(true)} onPointerUp={e=>{if(e.pointerType!=='mouse')setHold(false)}} onPointerCancel={()=>setHold(false)}>
      {briefing&&<button className="theater-pinned" onClick={()=>onFocus(briefing)}><span aria-hidden="true">📌</span><span><b>今日园长简报</b><br/>{briefing.text}<small>园中 {briefing.game_hhmm}</small></span></button>}
      {!briefing&&!visible.length&&<p>园里正安静着，下一段小故事也许就快来了。</p>}
      {visible.filter(e=>e.id!==briefing?.id).slice(0,100).map(e=><button key={e.id} type="button" className={live.includes(e.id)?'theater-new':''} onClick={()=>{onFocus(e);if(matchMedia('(max-width: 600px)').matches)setOpen(false)}}><span aria-hidden="true">{interactionIcons[e.event_type]||'🐾'}</span><span>{e.text}<small>园中 {e.game_hhmm}</small></span></button>)}
    </div>}
  </section>
}

export function FriendsPanel({id,onAnimal}:{id:number;onAnimal:(id:number)=>void}) {
  type Friends = {friends:(Participant & {affinity:number;trust:number;last_interaction_at:string|null})[];memories:{id:number;content:string;other_id:number;other_name:string}[]}
  const [data,setData]=useState<{events:Interaction[];people:Friends}|null>(null),[error,setError]=useState(false)
  useEffect(()=>{
    const controller=new AbortController()
    const load=()=>void Promise.all([theaterRead<Page>(`animals/${id}/interactions?limit=5`,controller.signal),theaterRead<Friends>(`animals/${id}/friends`,controller.signal)]).then(([page,people])=>{if(!controller.signal.aborted){setData({events:page.events,people});setError(false)}}).catch(()=>{if(!controller.signal.aborted)setError(true)})
    setData(null);setError(false);load()
    const update=(e:Event)=>{const item:Interaction=JSON.parse((e as MessageEvent).data);if((item.actor_type!=='npc'&&item.actor_id===id)||item.target_id===id)load()}
    window.addEventListener('zoo-theater-event',update)
    return ()=>{controller.abort();window.removeEventListener('zoo-theater-event',update)}
  },[id])
  return <section className="theater-friends"><h3>它和朋友们</h3>{error?<p>暂时没能打开这页故事。</p>:!data?<p>正在翻开故事本…</p>:<>
    <h4>最近互动</h4>{data.events.length?<ul>{data.events.map(e=><li key={e.id}>{e.text} <small>{e.game_hhmm}</small></li>)}</ul>:<p>还没有记下互动。</p>}
    <h4>关系最好的伙伴</h4>{data.people.friends.length?<ul>{data.people.friends.slice(0,4).map(f=><li key={f.id}><button type="button" onClick={()=>onAnimal(f.id)}>{f.name}</button><label>亲密度 {f.affinity.toFixed(2)} <meter min={-1} max={1} value={f.affinity}/></label><label>信任度 {f.trust.toFixed(2)} <meter min={0} max={1} value={f.trust}/></label><small>{f.last_interaction_at?new Date(f.last_interaction_at).toLocaleString('zh-CN'):'还没有互动'}</small></li>)}</ul>:<p>还没有伙伴记录。</p>}
    <h4>与伙伴有关的记忆</h4>{data.people.memories.length?<ul>{data.people.memories.map(m=><li key={m.id}>{m.content} <button type="button" onClick={()=>onAnimal(m.other_id)}>{m.other_name}</button></li>)}</ul>:<p>还没有和伙伴一起留下的记忆。</p>}
  </>}</section>
}

type Anchor={x:number;y:number;height:number}
export function TheaterStage({events,live,focused,point,root}:{events:Interaction[];live:number[];focused:number[];point:(id:number)=>Anchor|null;root:React.RefObject<HTMLDivElement>}) {
  const [,paint]=useState(0)
  useEffect(()=>{if(!live.length&&!focused.length)return;const timer=setInterval(()=>paint(n=>n+1),100);return()=>clearInterval(timer)},[live,focused])
  const width=root.current?.clientWidth||0,height=root.current?.clientHeight||0
  if(!width||!height||(!live.length&&!focused.length))return null
  const clamp=(v:number,lo:number,hi:number)=>Math.min(Math.max(lo,v),hi)
  const pairs=events.filter(e=>e.actor_type!=='npc'&&live.includes(e.id)&&e.target).slice(0,3).flatMap(e=>{
    const a=point(e.actor_id),b=point(e.target_id!)
    if(!a||!b||[a,b].every(p=>p.x<0||p.x>width||p.y<0||p.y>height))return []
    return [{e,a,b}]
  })
  // Reserve visible workshop bubbles before placing the dialogue lanes. Their DOM
  // bounds include the workshop's own scale and fan-out offsets.
  const viewport = root.current!.getBoundingClientRect()
  const workshop = Array.from(root.current!.querySelectorAll('.craft-progress-bubble, .craft-done-bubble')).flatMap(el=>{
    const b=el.getBoundingClientRect(),x=b.left-viewport.left-root.current!.clientLeft,y=b.top-viewport.top-root.current!.clientTop
    return b.width&&b.height&&x<width&&y<height&&x+b.width>0&&y+b.height>0?[{x,y,w:b.width,h:b.height}]:[]
  })
  const floorY=22, laneGap=29, ceilingY=height-20-Math.max(0,pairs.length-1)*laneGap
  const desiredY=Math.min(...pairs.flatMap(({a,b})=>[a.y-a.height,b.y-b.height]))-(pairs.length>1?62:35)
  const centers=pairs.map(({a,b})=>clamp((a.x+b.x)/2,Math.min(99,(width-28)/2)+10,width-Math.min(99,(width-28)/2)-10))
  const w=Math.min(99,(width-28)/2), initialY=clamp(desiredY,floorY,ceilingY)
  let baseY=initialY
  if(workshop.length&&pairs.length){
    const clear=(base:number)=>centers.every((x,lane)=>{
      const y=base+lane*laneGap
      return workshop.every(b=>x+w+8<=b.x||x-w-8>=b.x+b.w||y+15<=b.y||y-15>=b.y+b.h)
    })
    // Try the closest free row first, preferring upwards at equal distance.
    for(let delta=0;delta<=height;delta+=4){
      const candidate=[initialY-delta,initialY+delta].find(y=>y>=floorY&&y<=ceilingY&&clear(y))
      if(candidate!==undefined){baseY=candidate;break}
    }
  }
  return <svg className="theater-staging" aria-hidden="true" viewBox={`0 0 ${width} ${height}`}>
    {focused.map(id=>{const p=point(id);return p&&<ellipse key={id} className="theater-halo" cx={p.x} cy={p.y-p.height/2} rx={Math.max(16,p.height*.65)} ry={Math.max(12,p.height*.6)}/>})}
    {pairs.map(({e,a,b},lane)=>{
      const center=centers[lane],y=baseY+lane*laneGap
      const speakers=a.x<=b.x?[[e.actor,a],[e.target!,b]] as const:[[e.target!,b],[e.actor,a]] as const
      return <g key={e.id} className="theater-pair">
        <line className="theater-stage-line" x1={a.x} y1={a.y-a.height/2} x2={b.x} y2={b.y-b.height/2}/>
        {speakers.map(([person,p],i)=>{const x=center+(i===0?-1:1)*(w/2+4);return <g key={person.id}><line className="theater-stage-line" x1={x} x2={p.x} y1={y} y2={p.y-p.height}/><rect className="theater-chip" x={x-w/2} y={y-11} width={w} height={22} rx={10}/><text x={x} y={y+1} className="theater-speaker">{interactionIcons[e.event_type]||'🐾'} {person.name.slice(0,6)}</text></g>})}
      </g>
    })}
  </svg>
}
