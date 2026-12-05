import { useEffect, useMemo, useState } from 'react'
import './map-ux.css'
import './RelationshipGraph.css'
import { api } from './api'

const EDGE_COLORS:Record<string,string>={亲近:'#16a34a',较劲:'#f97316',好友:'#16a34a',亲密:'#16a34a',玩伴:'#0ea5e9',熟悉:'#0ea5e9',紧张:'#f97316',敬畏:'#f97316',捕食本能:'#dc2626',捕食:'#dc2626',淡漠:'#94a3b8',陌生:'#94a3b8'}
const relationName=(kind:string)=>({亲近:'好友',较劲:'紧张',熟悉:'玩伴',陌生:'淡漠',捕食:'捕食本能'}[kind]||kind)
const LABEL_HEIGHT=20,NODE_RADIUS=34,NAME_HEIGHT=16
const EDGE_POSITIONS=[.5,.42,.58,.35,.65,.28,.72]
const VERTICAL_OFFSETS=[0,14,-14,28,-28,42,-42]

type Point={x:number;y:number}
type Box={x:number;y:number;width:number;height:number}
type EdgeLabel={edge:any;text:string;x:number;y:number;width:number;height:number}

function boxOverlap(a:Box,b:Box){
  return Math.max(0,(a.width+b.width)/2-Math.abs(a.x-b.x))*Math.max(0,(a.height+b.height)/2-Math.abs(a.y-b.y))
}

function circleConflictArea(box:Box,center:Point){
  const halfDiagonal=Math.hypot(box.width,box.height)/2
  const penetration=NODE_RADIUS+halfDiagonal-Math.hypot(box.x-center.x,box.y-center.y)
  return penetration>0?penetration*Math.min(box.width,box.height):0
}

function layoutEdgeLabels(edges:any[],positions:Map<number,Point>,nodes:any[]):EdgeLabel[]{
  const placed:EdgeLabel[]=[]
  const circles=[...positions.values()]
  const names:Box[]=nodes.flatMap(node=>{
    const point=positions.get(node.id)
    if(!point)return []
    return [{x:point.x,y:point.y+44,width:Math.max(13,String(node.name||'').length*13),height:NAME_HEIGHT}]
  })
  edges.forEach(edge=>{
    const a=positions.get(edge.a_id),b=positions.get(edge.b_id)
    if(!a||!b)return
    const text=`${relationName(edge.kind)} · ${Number(edge.affinity).toFixed(2)}`
    const width=Math.max(54,text.length*7+14)
    const candidates=EDGE_POSITIONS.flatMap(t=>VERTICAL_OFFSETS.map(offset=>({
      x:a.x+(b.x-a.x)*t,
      y:a.y+(b.y-a.y)*t+offset,
      width,
      height:LABEL_HEIGHT,
    })))
    const score=(candidate:Box)=>{
      const protectedTextArea=
        names.reduce((sum,name)=>sum+boxOverlap(candidate,name),0)+
        placed.reduce((sum,label)=>sum+boxOverlap(candidate,label),0)
      return protectedTextArea*1000+circles.reduce((sum,circle)=>sum+circleConflictArea(candidate,circle),0)
    }
    const candidate=candidates.find(item=>score(item)===0)||candidates.reduce((best,item)=>score(item)<score(best)?item:best)
    placed.push({edge,text,...candidate})
  })
  return placed
}

export default function RelationshipGraph({ focusId, onAnimal, removedIds = [] }: { removedIds?: number[]; focusId?:number|null; onAnimal:(id:number)=>void }) {
  const [data,setData]=useState<any>(null),[selectedEdge,setSelectedEdge]=useState<any>(null),[selectedNode,setSelectedNode]=useState<number|null>(focusId||null),[error,setError]=useState('')
  useEffect(()=>{const load=()=>api.graph().then(d=>{setData(d);setError('')}).catch(()=>setError('图谱暂时加载失败'));load();let timer=0;const update=()=>{clearTimeout(timer);timer=window.setTimeout(load,350)};window.addEventListener('zoo-theater-event',update);window.addEventListener('zoo-theater-open',update);const refresh=window.setInterval(load,60000);return()=>{clearTimeout(timer);clearInterval(refresh);window.removeEventListener('zoo-theater-event',update);window.removeEventListener('zoo-theater-open',update)}},[])
  useEffect(()=>{setSelectedNode(focusId??null);setSelectedEdge(null)},[focusId])
  useEffect(()=>{setSelectedNode(old=>old && removedIds.includes(old)?null:old);setSelectedEdge((old:any)=>old&&(removedIds.includes(old.a_id)||removedIds.includes(old.b_id))?null:old)},[removedIds])
  const nodes=(data?.nodes||[]).filter((a:any)=>!removedIds.includes(a.id)), allEdges=(data?.edges||[]).filter((e:any)=>!removedIds.includes(e.a_id)&&!removedIds.includes(e.b_id)), nodeMap=useMemo(()=>new Map<number,any>(nodes.map((x:any)=>[x.id,x])),[nodes])
  const edges=selectedNode?allEdges.filter((e:any)=>e.a_id===selectedNode||e.b_id===selectedNode):allEdges
  const [compact,setCompact]=useState(()=>window.matchMedia('(max-width: 600px)').matches)
  useEffect(()=>{const media=window.matchMedia('(max-width: 600px)');const update=()=>setCompact(media.matches);update();media.addEventListener('change',update);return()=>media.removeEventListener('change',update)},[])
  const columns=compact?3:6
  const width=columns*120+40,height=Math.max(520,Math.ceil(nodes.length/columns)*118+80)
  const positions=useMemo(()=>{
    const points=nodes.map((node:any,i:number)=>({id:node.id,x:80+(i%columns)*120,y:70+Math.floor(i/columns)*118,r:Math.max(52,Math.min(8,String(node.name||'').length)*6.5+8)}))
    // Deterministic force relaxation with a collision envelope enclosing names too.
    for(let step=0;step<90;step++){
      for(const edge of allEdges){const a=points.find((p:any)=>p.id===edge.a_id),b=points.find((p:any)=>p.id===edge.b_id);if(!a||!b)continue;const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1,f=(d-150)*.008;a.x+=dx/d*f;a.y+=dy/d*f;b.x-=dx/d*f;b.y-=dy/d*f}
      for(let i=0;i<points.length;i++)for(let j=i+1;j<points.length;j++){const a=points[i],b=points[j],dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||.01,min=a.r+b.r+12;if(d<min){const push=(min-d)/2+.1,nx=d===.01?1:dx/d,ny=dy/d;a.x-=nx*push;a.y-=ny*push;b.x+=nx*push;b.y+=ny*push}}
      points.forEach((p:any)=>{p.x=Math.max(p.r+12,Math.min(width-p.r-12,p.x));p.y=Math.max(50,Math.min(height-65,p.y))})
    }
    // If a dense cluster cannot settle, a spaced grid guarantees readable labels.
    const overlap=points.some((a:any,i:number)=>points.slice(i+1).some((b:any)=>Math.hypot(a.x-b.x,a.y-b.y)<a.r+b.r+4))
    if(overlap)points.forEach((p:any,i:number)=>{p.x=80+(i%columns)*120;p.y=70+Math.floor(i/columns)*118})
    return new Map<number,Point>(points.map((p:any)=>[p.id,{x:p.x,y:p.y}]))
  },[data,removedIds.join(','),columns,width,height])
  const neighbors=new Set<number>(selectedNode?[selectedNode,...edges.flatMap((e:any)=>[e.a_id,e.b_id])]:nodes.map((n:any)=>n.id))
  const selectedAnimal=selectedNode?nodeMap.get(selectedNode):null
  const edgeLabels=useMemo(()=>selectedNode?layoutEdgeLabels(edges,positions,nodes):[],[edges,positions,nodes,selectedNode])
  if(!data)return <section className="panel graph-page"><h2>全园关系图谱</h2><div className="loading-skeleton"><span/>正在展开动物关系…</div>{error&&<p className="err">{error}</p>}</section>
  return <section className="panel graph-page"><div className="row"><h2>全园关系图谱</h2>{selectedNode&&<button className="btn small" onClick={()=>{setSelectedNode(null);setSelectedEdge(null)}}>显示全部</button>}</div>
    <div className="graph-legend"><b>图例</b><span style={{color:"#986512"}}>┈ 最近一个游戏日互动</span><span style={{color:EDGE_COLORS.好友}}>好友 / 亲密</span><span style={{color:EDGE_COLORS.玩伴}}>玩伴</span><span style={{color:EDGE_COLORS.敬畏}}>紧张 / 敬畏</span><span style={{color:EDGE_COLORS.捕食本能}}>捕食本能</span><span style={{color:EDGE_COLORS.淡漠}}>淡漠</span><span>箭头表示关系方向</span><span>亲近度 −1～1（点连线查看）</span></div>
    {(selectedEdge||selectedAnimal)&&<div className="graph-detail" aria-live="polite"><button className="panel-close" aria-label="关闭关系详情" onClick={()=>{setSelectedEdge(null);setSelectedNode(null)}}>×</button>{selectedEdge?<><h3>{nodeMap.get(selectedEdge.a_id)?.name} → {nodeMap.get(selectedEdge.b_id)?.name}</h3><p><b>{relationName(selectedEdge.kind)}</b> · 亲近度 {Number(selectedEdge.affinity).toFixed(2)} · <span title="信任度表示动物在相处中积累的安全感，越高越愿意亲近对方">信任度 {Number(selectedEdge.trust).toFixed(2)}</span></p><p>{selectedEdge.summary}</p><div className="row">{[selectedEdge.a_id,selectedEdge.b_id].map(id=><button key={id} className="btn small" onClick={()=>onAnimal(id)}>打开{nodeMap.get(id)?.name}面板</button>)}</div></>:<><h3>{selectedAnimal.name}</h3><p>已高亮它的关系，点击连线查看互动详情。</p><button className="btn small" onClick={()=>onAnimal(selectedAnimal.id)}>打开面板</button></>}</div>}

    {nodes.length===0?<div className="empty-state"><h3>园里还没有动物</h3><p>第一只动物入园后，关系会在这里出现。</p></div>:<div className="graph-scroll"><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="动物关系图谱"><defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="context-stroke"/></marker></defs>
      {edges.map((e:any)=>{const a=positions.get(e.a_id),b=positions.get(e.b_id);if(!a||!b)return null;const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1;const color=EDGE_COLORS[e.kind]||'#64748b';return <g key={`${e.a_id}-${e.b_id}`} className="graph-edge" onClick={()=>setSelectedEdge(e)}><line style={{stroke:color}} markerEnd="url(#arrow)" x1={a.x+dx/d*35} y1={a.y+dy/d*35} x2={b.x-dx/d*39} y2={b.y-dy/d*39}/>{e.recently_active&&<line className="graph-active-line" x1={a.x+dx/d*35} y1={a.y+dy/d*35} x2={b.x-dx/d*39} y2={b.y-dy/d*39}/>}</g>})}
      {nodes.map((x:any)=>{const p=positions.get(x.id)!;return <g key={x.id} className={`graph-node ${neighbors.has(x.id)?'':'dim'} ${selectedNode===x.id?'selected':''}`} role="button" tabIndex={0} aria-label={`聚焦${x.name}的关系`} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();setSelectedNode(x.id);setSelectedEdge(null)}}} transform={`translate(${p.x},${p.y})`} onClick={()=>{setSelectedNode(x.id);setSelectedEdge(null)}}><circle r="34"/><image href={x.thumbUrl || x.image_url} x="-27" y="-27" width="54" height="54"/><title>{x.name}</title><text y="49">{String(x.name).length>8?String(x.name).slice(0,7)+'…':x.name}</text></g>})}
      {edgeLabels.map(label=><g key={`label-${label.edge.a_id}-${label.edge.b_id}`} className="graph-edge-label" transform={`translate(${label.x},${label.y})`} onClick={()=>setSelectedEdge(label.edge)}><rect x={-label.width/2} y={-label.height/2} width={label.width} height={label.height} rx="6"/><text y="4">{label.text}</text></g>)}
    </svg></div>}

  </section>
}
