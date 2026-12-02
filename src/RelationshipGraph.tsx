import { useEffect, useMemo, useState } from 'react'
import { api } from './api'

const EDGE_COLORS:Record<string,string>={好友:'#16a34a',亲密:'#ec4899',熟悉:'#0ea5e9',紧张:'#f97316',陌生:'#94a3b8'}
const LABEL_HEIGHT=20,LABEL_GAP=10

type Point={x:number;y:number}
type EdgeLabel={edge:any;text:string;x:number;y:number;width:number;height:number}

function layoutEdgeLabels(edges:any[],positions:Map<number,Point>):EdgeLabel[]{
  const placed:EdgeLabel[]=[]
  edges.forEach(edge=>{
    const a=positions.get(edge.a_id),b=positions.get(edge.b_id)
    if(!a||!b)return
    const text=`${edge.kind} · ${Number(edge.affinity).toFixed(2)}`
    const labelWidth=Math.max(54,text.length*7+14)
    const dx=b.x-a.x,dy=b.y-a.y,length=Math.hypot(dx,dy)||1
    const shortEdge=length<labelWidth*1.5
    const offset=shortEdge?LABEL_GAP+LABEL_HEIGHT:LABEL_GAP
    const nx=-dy/length,ny=dx/length
    const x=a.x+dx*.6+nx*offset
    let y=a.y+dy*.6+ny*offset
    const overlaps=(candidateY:number)=>placed.some(label=>
      Math.abs(x-label.x)<(labelWidth+label.width)/2+4&&
      Math.abs(candidateY-label.y)<(LABEL_HEIGHT+label.height)/2+3
    )
    while(overlaps(y))y+=LABEL_HEIGHT+4
    placed.push({edge,text,x,y,width:labelWidth,height:LABEL_HEIGHT})
  })
  return placed
}

export default function RelationshipGraph({ focusId, onAnimal }: { focusId?:number|null; onAnimal:(id:number)=>void }) {
  const [data,setData]=useState<any>(null),[selectedEdge,setSelectedEdge]=useState<any>(null),[selectedNode,setSelectedNode]=useState<number|null>(focusId||null),[error,setError]=useState('')
  useEffect(()=>{const load=()=>api.graph().then(d=>{setData(d);setError('')}).catch(()=>setError('图谱暂时加载失败'));load();const es=new EventSource('/api/world/stream');es.onmessage=e=>{try{if(String(JSON.parse(e.data).action||'').startsWith('encounter_'))load()}catch{}};return()=>es.close()},[])
  useEffect(()=>{if(focusId)setSelectedNode(focusId)},[focusId])
  const nodes=data?.nodes||[], allEdges=data?.edges||[], nodeMap=useMemo(()=>new Map<number,any>(nodes.map((x:any)=>[x.id,x])),[nodes])
  const edges=selectedNode?allEdges.filter((e:any)=>e.a_id===selectedNode||e.b_id===selectedNode):allEdges
  const width=760,height=520
  const positions=useMemo(()=>{const m=new Map<number,{x:number;y:number}>(),count=Math.max(nodes.length,1);nodes.forEach((x:any,i:number)=>{const ring=Math.floor(i/14),inRing=i%14,ringCount=Math.min(14,count-ring*14),angle=(inRing/ringCount)*Math.PI*2-Math.PI/2,radius=ring===0?Math.min(185,70+ringCount*8):225;m.set(x.id,{x:width/2+Math.cos(angle)*radius,y:height/2+Math.sin(angle)*radius})});return m},[nodes])
  const edgeLabels=useMemo(()=>selectedNode?layoutEdgeLabels(edges,positions):[],[edges,positions,selectedNode])
  if(!data)return <section className="panel graph-page"><h2>全园关系图谱</h2><div className="loading-skeleton"><span/>正在展开动物关系…</div>{error&&<p className="err">{error}</p>}</section>
  return <section className="panel graph-page"><div className="row"><h2>全园关系图谱</h2>{selectedNode&&<button className="btn small" onClick={()=>setSelectedNode(null)}>显示全部</button>}</div>
    <div className="graph-legend"><b>图例</b><span>🟢 好友/亲密</span><span>🔵 熟悉</span><span>🟠 紧张</span><span>箭头表示关系方向</span><span>亲近度 −1～1（点连线查看）</span></div>
    {nodes.length===0?<div className="empty-state"><h3>园里还没有动物</h3><p>第一只动物入园后，关系会在这里出现。</p></div>:<div className="graph-scroll"><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="动物关系图谱"><defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="context-stroke"/></marker></defs>
      {edges.map((e:any)=>{const a=positions.get(e.a_id),b=positions.get(e.b_id);if(!a||!b)return null;const color=EDGE_COLORS[e.kind]||'#64748b';return <g key={`${e.a_id}-${e.b_id}`} className="graph-edge" onClick={()=>setSelectedEdge(e)}><line style={{stroke:color}} markerEnd="url(#arrow)" x1={a.x} y1={a.y} x2={b.x} y2={b.y}/></g>})}
      {nodes.map((x:any)=>{const p=positions.get(x.id)!;return <g key={x.id} className="graph-node" transform={`translate(${p.x},${p.y})`} onClick={()=>{setSelectedNode(x.id);onAnimal(x.id)}}><circle r="34"/><image href={x.image_url} x="-27" y="-27" width="54" height="54"/><text y="49">{x.name}</text></g>})}
      {edgeLabels.map(label=><g key={`label-${label.edge.a_id}-${label.edge.b_id}`} className="graph-edge-label" transform={`translate(${label.x},${label.y})`} onClick={()=>setSelectedEdge(label.edge)}><rect x={-label.width/2} y={-label.height/2} width={label.width} height={label.height} rx="6"/><text y="4">{label.text}</text></g>)}
    </svg></div>}
    {selectedEdge&&<div className="graph-detail"><button className="panel-close" onClick={()=>setSelectedEdge(null)}>×</button><h3>{nodeMap.get(selectedEdge.a_id)?.name} → {nodeMap.get(selectedEdge.b_id)?.name}</h3><p><b>{selectedEdge.kind}</b> · 亲近度 {Number(selectedEdge.affinity).toFixed(2)} · 信任度 {Number(selectedEdge.trust).toFixed(2)}</p><p>{selectedEdge.summary}</p></div>}
  </section>
}
