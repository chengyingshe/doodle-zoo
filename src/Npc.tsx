import { useEffect, useRef, useState, type ReactNode } from 'react'
import { theaterRead, type Interaction } from './Theater'
import './Npc.css'

export type Role = 'director'|'keeper'|'vet'
export type NpcMarker = { id:number; role:Role; name:string; icon:string; tile:[number,number] }
type Message = { role:'user'|'assistant'; content:string; feed?:boolean }
const KEY = 'zoo-director-chat-v1'
const FALLBACK = '园长去巡园啦，晚点再聊。先去看看园中动态吧。'
function load():Message[] {
  try {
    const data:unknown = JSON.parse(localStorage.getItem(KEY)||'[]')
    if(Array.isArray(data)) return data.filter(m=>m&&(m.role==='user'||m.role==='assistant')&&typeof m.content==='string').slice(-12)
  } catch { /* storage unavailable */ }
  return []
}
// A deliberately small Markdown subset. No raw HTML, images, or remote links.
function inline(text:string):ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part,i)=>part.startsWith('**')&&part.endsWith('**')&&part.length>4 ? <strong key={i}>{part.slice(2,-2)}</strong> : part.startsWith('`')&&part.endsWith('`')&&part.length>2 ? <code key={i}>{part.slice(1,-1)}</code> : part)
}
function Markdown({text}:{text:string}) {
  const nodes:ReactNode[]=[]
  const lines=text.split('\n')
  for(let i=0;i<lines.length;i++){
    const line=lines[i]
    if(/^\s*[-*] /.test(line)){
      const items:ReactNode[]=[]
      const start=i
      do { items.push(<li key={i}>{inline(lines[i++].replace(/^\s*[-*] /,''))}</li>) } while(i<lines.length&&/^\s*[-*] /.test(lines[i]))
      nodes.push(<ul key={start}>{items}</ul>); i--
    } else if(line.trim()) nodes.push(<p key={i}>{inline(line.replace(/^#{1,6} /,''))}</p>)
  }
  return <>{nodes}</>
}

export function NpcPanel({npc,onClose,onFeed}:{npc:NpcMarker;onClose:()=>void;onFeed:()=>void}) {
  const dialog=useRef<HTMLDialogElement>(null), request=useRef<AbortController|null>(null)
  const [records,setRecords]=useState<Interaction[]>([]),[history,setHistory]=useState(load),[draft,setDraft]=useState(''),[partial,setPartial]=useState(''),[busy,setBusy]=useState(false),[loaded,setLoaded]=useState(false)
  const scroller=useRef<HTMLDivElement>(null)
  useEffect(()=>{dialog.current?.showModal();return ()=>request.current?.abort()},[])
  useEffect(()=>{
    const controller=new AbortController()
    const refresh=()=>void theaterRead<{events:Interaction[]}>(`world/npcs/${npc.role}`,controller.signal).then(d=>{setRecords(d.events);setLoaded(true)}).catch(()=>{})
    const event=(e:Event)=>{const item=JSON.parse((e as MessageEvent).data);if(item.actor_type==='npc'&&item.actor_id===npc.id)refresh()}
    refresh();window.addEventListener('zoo-theater-event',event)
    return ()=>{controller.abort();window.removeEventListener('zoo-theater-event',event)}
  },[npc.role,npc.id])
  useEffect(()=>{try{localStorage.setItem(KEY,JSON.stringify(history.slice(-12)))}catch{/* optional */}},[history])
  useEffect(()=>{if(scroller.current)scroller.current.scrollTop=scroller.current.scrollHeight},[history,partial])
  function reset(){request.current?.abort();request.current=null;setHistory([]);setPartial('');setDraft('');setBusy(false)}
  async function send(){
    if(request.current||!draft.trim())return
    const controller=new AbortController();request.current=controller
    const next:Message[]=[...history.slice(-10),{role:'user',content:draft.trim()}]
    setHistory(next);setDraft('');setBusy(true)
    let reply='',feed=false,done=false
    try{
      const res=await fetch('/api/world/npcs/director/chat',{method:'POST',headers:{'Content-Type':'application/json'},signal:controller.signal,
        body:JSON.stringify({messages:next.map(({role,content})=>({role,content:content.slice(0,2000)}))})})
      if((!res.ok&&res.status!==429)||!res.body)throw Error()
      const reader=res.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer=''
      while(!done){
        const chunk=await reader.read();if(chunk.done)break
        buffer+=chunk.value
        let end:number
        while((end=buffer.indexOf('\n\n'))>=0){
          const frame=buffer.slice(0,end);buffer=buffer.slice(end+2)
          if(!frame.startsWith('data: '))continue
          const data=frame.slice(6)
          if(data==='[DONE]'){done=true;break}
          const d=JSON.parse(data);reply=d.replace?d.content:reply+d.content;feed=!!d.feed;setPartial(reply)
        }
      }
      if(!done||!reply.trim())throw Error()
    }catch{reply=FALLBACK;feed=true}
    finally{if(request.current===controller){request.current=null;setHistory([...next,{role:'assistant',content:reply,feed}]);setPartial('');setBusy(false)}}
  }
  const director=npc.role==='director'
  return <dialog ref={dialog} className="npc-dialog" aria-labelledby="npc-heading" onCancel={onClose}>
    <header><h2 id="npc-heading">{npc.icon} {npc.name}</h2><button className="btn" onClick={onClose} aria-label="关闭管理员面板">关闭</button></header>
    <section className="npc-records"><h3>{director?'今日简报':'今日工作记录'}</h3>
      {records.filter(e=>!director||e.event_type==='director_briefing').map(e=><p key={e.id}><time>{e.game_hhmm}</time> {e.text}</p>)}
      {!records.some(e=>!director||e.event_type==='director_briefing')&&<p>{loaded?'今天还没有记录。':'正在翻开园务本…'}</p>}
    </section>
    {director&&<><div className="npc-chat-title"><h3>和园长聊聊</h3><button className="btn" onClick={reset}>新对话</button></div>
      <div ref={scroller} className="npc-chat-log" role="log" aria-label="和园长的对话">
        {!history.length&&<p>你好呀！想了解哪位动物伙伴？</p>}
        {history.map((m,i)=><div className={`npc-message ${m.role}`} key={i}><b>{m.role==='user'?'你':'园长'}</b>{m.role==='assistant'?<Markdown text={m.content}/>:<p>{m.content}</p>}{m.feed&&<button className="btn" onClick={onFeed}>去看园中动态</button>}</div>)}
        {busy&&<div className="npc-message assistant"><b>园长</b>{partial?<Markdown text={partial}/>:<p>正在回复…</p>}</div>}
      </div>
      <form className="npc-compose" onSubmit={e=>{e.preventDefault();void send()}}><textarea aria-label="给园长留言" placeholder="问问园长…" maxLength={2000} rows={2} value={draft} onChange={e=>setDraft(e.target.value)}/><button className="btn" disabled={busy||!draft.trim()}>发送</button></form>
    </>}
  </dialog>
}
