import { useEffect, useMemo, useState } from 'react'
import { api } from './api'

export default function RelationshipGraph({ focusId, onAnimal }: { focusId?: number | null; onAnimal: (id: number) => void }) {
  const [data, setData] = useState<any>({ nodes: [], edges: [] })
  const [selectedEdge, setSelectedEdge] = useState<any>(null)
  const [selectedNode, setSelectedNode] = useState<number | null>(focusId || null)
  useEffect(() => {
    const load=()=>api.graph().then(setData).catch(()=>{})
    load(); const es=new EventSource('/api/world/stream')
    es.onmessage=e=>{try{const event=JSON.parse(e.data);if(String(event.action||'').startsWith('encounter_'))load()}catch{/* reconnect automatically */}}
    return()=>es.close()
  }, [])
  useEffect(() => { if (focusId) setSelectedNode(focusId) }, [focusId])
  const nodeMap = useMemo(() => new Map<number, any>(data.nodes.map((x:any)=>[x.id,x])), [data])
  const edges = selectedNode ? data.edges.filter((e:any)=>e.a_id===selectedNode||e.b_id===selectedNode) : data.edges
  const width=760, height=Math.max(430, Math.ceil(Math.max(data.nodes.length,1)/8)*120+100)
  const positions = useMemo(() => { const m=new Map<number,{x:number;y:number}>(); data.nodes.forEach((x:any,i:number)=>{const cols=Math.min(8,Math.max(data.nodes.length,1));m.set(x.id,{x:70+(i%cols)*(620/Math.max(cols-1,1)),y:80+Math.floor(i/cols)*120})});return m }, [data,height])
  return <section className="panel graph-page"><div className="row"><h2>全园关系图谱</h2>{selectedNode&&<button className="btn small" onClick={()=>setSelectedNode(null)}>显示全部</button>}</div>
    {data.nodes.length===0?<p>园里还没有动物，画一只后关系会在这里出现。</p>:<div className="graph-scroll"><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="动物关系图谱">
      {edges.map((e:any)=>{const a=positions.get(e.a_id),b=positions.get(e.b_id);if(!a||!b)return null;return <g key={`${e.a_id}-${e.b_id}`} className="graph-edge" onClick={()=>setSelectedEdge(e)}><line x1={a.x} y1={a.y} x2={b.x} y2={b.y}/><text x={(a.x+b.x)/2} y={(a.y+b.y)/2-5}>{e.kind}</text></g>})}
      {data.nodes.map((x:any)=>{const p=positions.get(x.id)!;const dim=selectedNode&&selectedNode!==x.id&&!edges.some((e:any)=>(e.a_id===selectedNode&&e.b_id===x.id)||(e.b_id===selectedNode&&e.a_id===x.id));return <g key={x.id} className={`graph-node ${dim?'dim':''}`} transform={`translate(${p.x},${p.y})`} onClick={()=>setSelectedNode(x.id)}><circle r="34"/><image href={x.image_url} x="-27" y="-27" width="54" height="54"/><text y="49">{x.name}{x.guestCreated&&!x.guestReleased?' · 游客':''}</text></g>})}
    </svg></div>}
    {selectedNode&&nodeMap.get(selectedNode)&&<div className="graph-detail"><h3>{nodeMap.get(selectedNode).name} 的全部关系</h3>{edges.length===0?<p>暂时没有关系。</p>:edges.map((e:any)=><button key={`${e.a_id}-${e.b_id}`} className="relation-row" onClick={()=>setSelectedEdge(e)}><b>{nodeMap.get(e.a_id===selectedNode?e.b_id:e.a_id)?.name}</b><span>{e.kind}</span><span>亲密 {Number(e.affinity).toFixed(2)} · 信任 {Number(e.trust).toFixed(2)}</span></button>)}<button className="btn" onClick={()=>onAnimal(selectedNode)}>打开动物档案</button></div>}
    {selectedEdge&&<div className="graph-detail"><h3>{nodeMap.get(selectedEdge.a_id)?.name} ↔ {nodeMap.get(selectedEdge.b_id)?.name}</h3><p><b>{selectedEdge.kind}</b> · 亲密度 {Number(selectedEdge.affinity).toFixed(2)} · 信任度 {Number(selectedEdge.trust).toFixed(2)}</p><p>{selectedEdge.summary}</p><button className="btn small" onClick={()=>setSelectedEdge(null)}>收起</button></div>}
  </section>
}
