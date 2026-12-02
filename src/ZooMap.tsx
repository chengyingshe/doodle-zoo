import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Animal, FoodSourceDef } from './data'
import { api } from './api'

export type DayPhase = 'dawn' | 'day' | 'dusk' | 'night'
export interface SourceState { stock: number; updated_at?: number }
interface WorldObject { type:string; sprite:string; tiles:number[][]; sourceId?:string|null; name:string; interactTiles:number[][] }
interface WorldMap { width:number; height:number; tileSize:number; layers:{terrain:string[][];collision:number[][];sector:string[][];arena:string[][];object:string[][]}; objects:Record<string,WorldObject>; addressTiles:Record<string,number[][]>; sectorRects:Record<string,number[]> }

const SECTOR_LABEL:Record<string,string>={grassland:'草原',bamboo:'竹林',pond:'水池',snow:'雪地',forest:'林地',rainforest:'雨林',plaza:'中央广场'}
const PHASE_NAMES:Record<DayPhase,string>={dawn:'清晨',day:'白天',dusk:'黄昏',night:'夜晚'}
export function shanghaiTime(now=new Date()){
  const parts=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(now)
  const hour=Number(parts.find(p=>p.type==='hour')?.value||0), minute=Number(parts.find(p=>p.type==='minute')?.value||0), value=hour+minute/60
  const phase:DayPhase=value>=5&&value<8?'dawn':value>=8&&value<17?'day':value>=17&&value<19.5?'dusk':'night'
  return {phase,time:`${String(hour).padStart(2,'0')}:${String(minute).padStart(2,'0')}`}
}

interface Props {
  animals:Animal[]; sources:Record<string,SourceState>; mapSources:Record<string,FoodSourceDef[]>; sourcePositions:Record<string,{x:number;y:number}>
  positions:React.MutableRefObject<Record<number,{x:number;y:number;dir:number;scaredUntil:number;jumping:boolean}>>
  phase:DayPhase; time:string; flashHabitat:string; flash:number; birthId:number|null; controlled:number|null
  speech:Record<number,string>; intents:Record<number,{icon:string;label:string;interaction?:string}>; frameFor:(animal:Animal)=>string
  onAnimal:(animal:Animal)=>void; onCollect:(source:FoodSourceDef)=>void; feedStation:ReactNode; habitatRef:(habitat:string,node:HTMLElement|null)=>void
}

const loadImage=(src:string)=>new Promise<HTMLImageElement>((resolve,reject)=>{const i=new Image();i.onload=()=>resolve(i);i.onerror=reject;i.src=src})

export default function ZooMap(props:Props){
  const viewport=useRef<HTMLDivElement>(null), canvas=useRef<HTMLCanvasElement>(null), terrainCanvas=useRef<HTMLCanvasElement>()
  const [world,setWorld]=useState<WorldMap|null>(null), [ready,setReady]=useState(false), [terrainReady,setTerrainReady]=useState(false), [view,setView]=useState({scale:1,x:0,y:0})
  const viewRef=useRef(view), images=useRef<Record<string,HTMLImageElement>>({}), pointers=useRef(new Map<number,{x:number;y:number}>())
  const gesture=useRef({startX:0,startY:0,baseX:0,baseY:0,distance:0,scale:1,moved:false})
  const [dragging,setDragging]=useState(false), debug=new URLSearchParams(location.search).get('debug')==='map'
  useEffect(()=>{viewRef.current=view},[view])
  useEffect(()=>{api.worldMap().then(setWorld).catch(()=>{})},[])

  useEffect(()=>{
    if(!world)return
    const sprites=new Set<string>()
    world.layers.terrain.forEach(row=>row.forEach(v=>sprites.add(`/tiles/ground/${v}.png`)))
    Object.values(world.objects).forEach(o=>sprites.add(`/tiles/objects/${o.sprite}.png`))
    Promise.all([...sprites].map(async src=>{try{images.current[src]=await loadImage(src)}catch{/* keep rendering */}})).then(()=>setReady(true))
    props.animals.forEach(a=>{const src=props.frameFor(a);if(!images.current[src])loadImage(src).then(img=>{images.current[src]=img}).catch(()=>{})})
  },[world])

  useEffect(()=>{
    if(!world||!ready)return
    const tile=world.tileSize, off=document.createElement('canvas');off.width=world.width*tile;off.height=world.height*tile
    const ctx=off.getContext('2d')!;ctx.imageSmoothingEnabled=false
    for(let y=0;y<world.height;y++)for(let x=0;x<world.width;x++){
      const id=world.layers.terrain[y][x],img=images.current[`/tiles/ground/${id}.png`]
      if(img)ctx.drawImage(img,x*tile,y*tile,tile,tile)
    }
    terrainCanvas.current=off;setTerrainReady(true)
  },[world,ready])

  const foodDefs=useMemo(()=>Object.values(props.mapSources).flat(),[props.mapSources])
  const sourceDef=(id:string)=>foodDefs.find(s=>s.id===id)
  const project=(x:number,y:number)=>({left:`${x/(world?.width||120)*100}%`,top:`${y/(world?.height||80)*100}%`})
  const labelLift=(animal:Animal)=>{const p=props.positions.current[animal.id];if(!p)return 0;return props.animals.filter(other=>{const q=props.positions.current[other.id];return other.id<animal.id&&q&&Math.hypot(q.x-p.x,q.y-p.y)<2.5}).length%3}

  useEffect(()=>{
    if(!world||!ready||!terrainCanvas.current)return
    let frame=0
    const draw=()=>{
      const c=canvas.current;if(!c)return
      const dpr=Math.min(2,devicePixelRatio||1),box=c.getBoundingClientRect(),w=Math.max(1,Math.round(box.width*dpr)),h=Math.max(1,Math.round(box.height*dpr))
      if(c.width!==w||c.height!==h){c.width=w;c.height=h}
      const ctx=c.getContext('2d')!;ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,box.width,box.height);ctx.imageSmoothingEnabled=false
      const sx=box.width/world.width,sy=box.height/world.height
      const terrain=terrainCanvas.current;if(!terrain)return
      ctx.drawImage(terrain,0,0,box.width,box.height)
      const items:{y:number;kind:'object'|'animal';id:string;obj?:WorldObject;animal?:Animal}[]=[]
      Object.entries(world.objects).forEach(([id,obj])=>items.push({y:Math.max(...obj.tiles.map(t=>t[1]))+1,kind:'object',id,obj}))
      props.animals.forEach(animal=>{const p=props.positions.current[animal.id];if(p)items.push({y:p.y+1,kind:'animal',id:String(animal.id),animal})})
      items.sort((a,b)=>a.y-b.y)
      for(const item of items){
        if(item.obj){const o=item.obj,x=Math.min(...o.tiles.map(t=>t[0])),bottom=Math.max(...o.tiles.map(t=>t[1]))+1,tw=Math.max(...o.tiles.map(t=>t[0]))-x+1,th=Math.max(...o.tiles.map(t=>t[1]))-Math.min(...o.tiles.map(t=>t[1]))+1,img=images.current[`/tiles/objects/${o.sprite}.png`];if(img){const dh=Math.max((th+1.15)*sy,24),dw=Math.max((tw+.4)*sx,20);ctx.drawImage(img,(x+tw/2)*sx-dw/2,bottom*sy-dh,dw,dh)}}
        else if(item.animal){const a=item.animal,p=props.positions.current[a.id],img=images.current[props.frameFor(a)];if(!p||!img)continue;const size=Math.max(1.5*sy,28);ctx.save();ctx.translate((p.x+.5)*sx,(p.y+1)*sy);ctx.fillStyle='rgba(20,24,18,.3)';ctx.filter='blur(2px)';ctx.beginPath();ctx.ellipse(0,0,size*.34,size*.1,0,0,Math.PI*2);ctx.fill();ctx.filter='none';ctx.scale(p.dir<0?-1:1,1);ctx.shadowColor='rgba(255,250,225,.9)';ctx.shadowBlur=1;for(const [dx,dy] of [[-1,0],[1,0],[0,-1],[0,1]])ctx.drawImage(img,-size/2+dx,-size+dy,size,size);ctx.shadowBlur=0;ctx.drawImage(img,-size/2,-size,size,size);ctx.restore()}
      }
      if(props.phase!=='day'){ctx.fillStyle=props.phase==='night'?'rgba(9,18,48,.42)':props.phase==='dusk'?'rgba(91,34,16,.18)':'rgba(37,66,91,.14)';ctx.fillRect(0,0,box.width,box.height)}
      if(debug){
        for(let y=0;y<world.height;y++)for(let x=0;x<world.width;x++){
          const a=world.layers.arena[y][x];if(a){ctx.fillStyle={rest:'rgba(59,130,246,.2)',activity:'rgba(34,197,94,.18)',forage:'rgba(234,179,8,.22)',drink:'rgba(6,182,212,.23)',path:'rgba(255,255,255,.12)',plaza:'rgba(168,85,247,.17)'}[a]||'transparent';ctx.fillRect(x*sx,y*sy,sx,sy)}
          if(world.layers.collision[y][x]){ctx.fillStyle='rgba(255,0,0,.62)';ctx.fillRect(x*sx,y*sy,sx,sy)}
        }
      }
      frame=requestAnimationFrame(draw)
    };frame=requestAnimationFrame(draw);return()=>cancelAnimationFrame(frame)
  },[world,ready,terrainReady,debug,props.animals,props.phase,props.intents])

  const clampView=(scale:number,x:number,y:number)=>{const b=viewport.current?.getBoundingClientRect();return b?{scale,x:Math.min(0,Math.max(b.width*(1-scale),x)),y:Math.min(0,Math.max(b.height*(1-scale),y))}:{scale,x,y}}
  const applyView=(v:{scale:number;x:number;y:number})=>{viewRef.current=v;setView(v)}
  const zoomAt=(next:number,cx?:number,cy?:number)=>{const b=viewport.current?.getBoundingClientRect();if(!b)return;const old=viewRef.current,scale=Math.max(1,Math.min(4,next)),px=cx??b.width/2,py=cy??b.height/2;applyView(clampView(scale,px-(px-old.x)*scale/old.scale,py-(py-old.y)*scale/old.scale))}
  const reset=()=>{pointers.current.clear();gesture.current.moved=false;setDragging(false);applyView({scale:1,x:0,y:0})}
  const pointerDown=(e:React.PointerEvent)=>{pointers.current.set(e.pointerId,{x:e.clientX,y:e.clientY});const ps=[...pointers.current.values()],g=gesture.current;g.moved=false;g.baseX=viewRef.current.x;g.baseY=viewRef.current.y;g.scale=viewRef.current.scale;if(ps.length===1){g.startX=ps[0].x;g.startY=ps[0].y}else g.distance=Math.hypot(ps[1].x-ps[0].x,ps[1].y-ps[0].y)}
  const pointerMove=(e:React.PointerEvent<HTMLDivElement>)=>{if(!pointers.current.has(e.pointerId))return;pointers.current.set(e.pointerId,{x:e.clientX,y:e.clientY});const ps=[...pointers.current.values()],g=gesture.current;if(ps.length===1){const dx=ps[0].x-g.startX,dy=ps[0].y-g.startY;if(!g.moved&&Math.hypot(dx,dy)<=5)return;g.moved=true;setDragging(true);applyView(clampView(g.scale,g.baseX+dx,g.baseY+dy))}else{const dist=Math.hypot(ps[1].x-ps[0].x,ps[1].y-ps[0].y);g.moved=true;setDragging(true);const b=viewport.current!.getBoundingClientRect(),cx=(ps[0].x+ps[1].x)/2-b.left,cy=(ps[0].y+ps[1].y)/2-b.top,scale=Math.max(1,Math.min(4,g.scale*dist/Math.max(1,g.distance)));applyView(clampView(scale,cx-(cx-g.baseX)*scale/g.scale,cy-(cy-g.baseY)*scale/g.scale))}}
  const pointerUp=(e:React.PointerEvent)=>{pointers.current.delete(e.pointerId);if(!pointers.current.size)setDragging(false)}
  const clickMap=(e:React.MouseEvent)=>{if(!world||gesture.current.moved){gesture.current.moved=false;return}const b=viewport.current!.getBoundingClientRect(),v=viewRef.current,x=(e.clientX-b.left-v.x)/v.scale/b.width*world.width,y=(e.clientY-b.top-v.y)/v.scale/b.height*world.height;let bestA:Animal|undefined,best=1.2;for(const a of props.animals){const p=props.positions.current[a.id];if(p){const d=Math.hypot(x-p.x,y-p.y);if(d<=best){best=d;bestA=a}}}if(bestA){props.onAnimal(bestA);return}const tx=Math.floor(x),ty=Math.floor(y),oid=world.layers.object[ty]?.[tx];if(oid){const src=world.objects[oid]?.sourceId,def=src&&sourceDef(src);if(def)props.onCollect(def)}}

  if(!world)return <div className="map-shell"><div className="map-loading">正在加载瓦片世界…</div></div>
  return <div className="map-shell">
    <div ref={viewport} className={`zoo-map-viewport ${dragging?'dragging':''}`} onWheel={e=>{e.preventDefault();const b=e.currentTarget.getBoundingClientRect();zoomAt(viewRef.current.scale*(e.deltaY<0?1.15:1/1.15),e.clientX-b.left,e.clientY-b.top)}} onDoubleClick={e=>{const b=e.currentTarget.getBoundingClientRect();viewRef.current.scale>1?reset():zoomAt(2,e.clientX-b.left,e.clientY-b.top)}} onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={pointerUp} onClick={clickMap}>
      <div className="tile-world" style={{transform:`translate3d(${view.x}px,${view.y}px,0) scale(${view.scale})`}}>
        <canvas ref={canvas} className="tile-canvas" aria-label="瓦片动物园地图"/>
        {Object.entries(world.sectorRects).map(([sector,[x,y,w,h]])=>sector==='plaza'?null:<section key={sector} ref={n=>props.habitatRef(SECTOR_LABEL[sector],n)} className="tile-zone-label" style={{left:`${(x+w/2)/world.width*100}%`,top:`${(y+1)/world.height*100}%`}}><b>{SECTOR_LABEL[sector]}</b><small>{props.animals.filter(a=>a.habitat===SECTOR_LABEL[sector]).length} 位居民</small></section>)}
        {Object.entries(world.objects).filter(([,o])=>o.sourceId).map(([id,o])=>{const x=Math.max(...o.tiles.map(t=>t[0]))+1,y=Math.min(...o.tiles.map(t=>t[1])),def=sourceDef(o.sourceId!);if(!def)return null;const state=props.sources[o.sourceId!]||{stock:0};return <button key={id} className="tile-source-badge" style={project(x,y)} onClick={e=>{e.stopPropagation();props.onCollect(def)}} title={o.name} aria-label={`${o.name}，库存${state.stock}`}><b>×{state.stock}</b></button>})}
        {props.animals.map(a=>{const p=props.positions.current[a.id];if(!p)return null;const intent=props.intents[a.id],label=intent?.interaction||(/觅食|吃饭|吃饱|睡|相遇/.test(intent?.label||'')?intent?.label:'');return <div key={a.id} className="tile-animal-overlay" style={{...project(p.x+.5,p.y+1),['--label-lift' as string]:labelLift(a)}}><button onClick={e=>{e.stopPropagation();props.onAnimal(a)}} aria-label={`打开${a.name}的档案`}/><span className="aname">{a.name}</span>{label&&<span className="intent-bubble">{label}</span>}{props.speech[a.id]&&<span className="speech">{props.speech[a.id]}</span>}</div>})}
        {props.phase==='night'&&<div className="map-night-effects" aria-hidden><span className="map-stars"/>{[18,31,46,59,73,86].map((left,i)=><i key={left} style={{left:`${left}%`,top:`${20+(i%3)*22}%`,animationDelay:`${i*.42}s`}}/>)}</div>}
        <div className="map-clock"><span>{props.phase==='night'?'🌙':props.phase==='dusk'?'🌇':props.phase==='dawn'?'🌅':'☀️'}</span><b>{PHASE_NAMES[props.phase]}</b><time>{props.time}</time></div>
      </div>
    </div>
    <div className="map-controls"><button onClick={()=>zoomAt(viewRef.current.scale+.35)}>＋</button><button onClick={()=>zoomAt(viewRef.current.scale-.35)}>－</button><button onClick={reset}>⌂</button></div>
  </div>
}
