import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Animal, FoodSourceDef } from './data'

export type DayPhase = 'dawn' | 'day' | 'dusk' | 'night'
export interface SourceState { stock: number; updated_at?: number }
interface ZoneRect { x: number; y: number; w: number; h: number; labelX: number; labelY: number }

export const ZONE_RECTS: Record<string, ZoneRect> = {
  草原: { x: 2, y: 3, w: 30, h: 43, labelX: 4, labelY: 5 },
  竹林: { x: 35, y: 3, w: 29, h: 43, labelX: 37, labelY: 5 },
  水池: { x: 67, y: 3, w: 31, h: 43, labelX: 69, labelY: 5 },
  雪地: { x: 2, y: 53, w: 30, h: 44, labelX: 4, labelY: 55 },
  林地: { x: 35, y: 53, w: 29, h: 44, labelX: 37, labelY: 55 },
  雨林: { x: 67, y: 53, w: 31, h: 44, labelX: 69, labelY: 55 },
}

const PHASE_NAMES: Record<DayPhase, string> = { dawn: '清晨', day: '白天', dusk: '黄昏', night: '夜晚' }
export function shanghaiTime(now = new Date()): { phase: DayPhase; time: string } {
  const parts = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(now)
  const hour = Number(parts.find(p => p.type === 'hour')?.value || 0)
  const minute = Number(parts.find(p => p.type === 'minute')?.value || 0)
  const value = hour + minute / 60
  const phase: DayPhase = value >= 5 && value < 8 ? 'dawn' : value >= 8 && value < 17 ? 'day' : value >= 17 && value < 19.5 ? 'dusk' : 'night'
  return { phase, time: `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}` }
}

interface Props {
  animals: Animal[]
  sources: Record<string, SourceState>
  mapSources: Record<string, FoodSourceDef[]>
  sourcePositions: Record<string, { x: number; y: number }>
  positions: React.MutableRefObject<Record<number, { x: number; y: number; dir: number; scaredUntil: number; jumping: boolean }>>
  phase: DayPhase
  time: string
  flashHabitat: string
  flash: number
  birthId: number | null
  controlled: number | null
  speech: Record<number, string>
  intents: Record<number, { icon: string; label: string; interaction?: string }>
  frameFor: (animal: Animal) => string
  onAnimal: (animal: Animal) => void
  onCollect: (source: FoodSourceDef) => void
  feedStation: ReactNode
  habitatRef: (habitat: string, node: HTMLElement | null) => void
}

export default function ZooMap(props: Props) {
  const viewport = useRef<HTMLDivElement>(null)
  const [view, setView] = useState({ scale: 1, x: 0, y: 0 })
  const viewRef = useRef(view)
  const pointers = useRef(new Map<number, { x: number; y: number }>())
  const gesture = useRef({ startX: 0, startY: 0, baseX: 0, baseY: 0, distance: 0, scale: 1, moved: false })
  const [dragging, setDragging] = useState(false)
  useEffect(() => { viewRef.current = view }, [view])

  const clamp = (scale: number, x: number, y: number) => {
    const box = viewport.current?.getBoundingClientRect()
    if (!box) return { scale, x, y }
    return { scale, x: Math.min(0, Math.max(box.width * (1 - scale), x)), y: Math.min(0, Math.max(box.height * (1 - scale), y)) }
  }
  const applyView = (next: { scale: number; x: number; y: number }) => {
    viewRef.current = next
    setView(next)
  }
  const zoomAt = (nextScale: number, cx?: number, cy?: number) => {
    const box = viewport.current?.getBoundingClientRect(); if (!box) return
    const old = viewRef.current
    const scale = Math.max(1, Math.min(3, nextScale))
    const px = cx ?? box.width / 2, py = cy ?? box.height / 2
    applyView(clamp(scale, px - (px - old.x) * scale / old.scale, py - (py - old.y) * scale / old.scale))
  }
  const reset = () => {
    // Update the ref synchronously as well as React state. A wheel/pointer event
    // already queued in this frame must not calculate from the old zoom and
    // overwrite the reset before the effect above runs.
    const fullView = { scale: 1, x: 0, y: 0 }
    viewRef.current = fullView
    pointers.current.clear()
    const g = gesture.current
    g.startX = 0; g.startY = 0; g.baseX = 0; g.baseY = 0; g.distance = 0; g.scale = 1; g.moved = false
    setDragging(false)
    setView(fullView)
  }
  const beginDrag = (node: HTMLDivElement) => {
    const g = gesture.current
    if (g.moved) return
    g.moved = true
    setDragging(true)
    for (const id of pointers.current.keys()) {
      try { node.setPointerCapture(id) } catch { /* pointer may already have ended */ }
    }
  }
  const onPointerDown = (e: React.PointerEvent) => {
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const pts = [...pointers.current.values()]
    const g = gesture.current
    g.moved = false; g.baseX = viewRef.current.x; g.baseY = viewRef.current.y; g.scale = viewRef.current.scale
    if (pts.length === 1) { g.startX = pts[0].x; g.startY = pts[0].y }
    else { g.distance = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) }
  }
  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!pointers.current.has(e.pointerId)) return
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const pts = [...pointers.current.values()], g = gesture.current
    if (pts.length === 1) {
      const dx = pts[0].x - g.startX, dy = pts[0].y - g.startY
      if (!g.moved && Math.hypot(dx, dy) <= 5) return
      beginDrag(e.currentTarget)
      applyView(clamp(g.scale, g.baseX + dx, g.baseY + dy))
    } else {
      const distance = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y)
      if (!g.moved && Math.abs(distance - g.distance) <= 5) return
      beginDrag(e.currentTarget)
      const box = viewport.current!.getBoundingClientRect(), cx = (pts[0].x + pts[1].x) / 2 - box.left, cy = (pts[0].y + pts[1].y) / 2 - box.top
      const scale = Math.max(1, Math.min(3, g.scale * distance / Math.max(1, g.distance)))
      applyView(clamp(scale, cx - (cx - g.baseX) * scale / g.scale, cy - (cy - g.baseY) * scale / g.scale))
    }
  }
  const onPointerUp = (e: React.PointerEvent) => {
    pointers.current.delete(e.pointerId)
    if (!pointers.current.size) setDragging(false)
  }
  const meaningfulIntent = (intent?: { label: string; interaction?: string }) => {
    if (!intent) return ''
    if (intent.interaction) return intent.interaction
    return /觅食|吃饭|吃饱|睡|相遇/.test(intent.label) ? intent.label : ''
  }
  const dietIcon = (animal: Animal) => {
    const meat = ['lion','tiger','wolf','snake','owl','cat','penguin']
    const herb = ['rabbit','deer','zebra','elephant','giraffe','kangaroo','hippo','panda','turtle','horse','sheep']
    return meat.includes(animal.species) ? '🍖' : herb.includes(animal.species) ? '🥬' : '🍎'
  }
  // Keep server positions authoritative while deriving a stable display-only layout.
  // This prevents coincident animals and their nameplates from covering each other.
  const displayPositions = new Map<number, { left: number; top: number }>()
  const canvasBox = viewport.current?.getBoundingClientRect()
  const canvasW = (canvasBox?.width || 900) * view.scale
  const canvasH = (canvasBox?.height || 600) * view.scale
  for (const habitat of Object.keys(ZONE_RECTS)) {
    const rect = ZONE_RECTS[habitat]
    const residents = props.animals.filter(a => a.habitat === habitat)
    residents.forEach(a => {
      const p = props.positions.current[a.id] || { x: 45, y: 48 }
      displayPositions.set(a.id, { left: rect.x + rect.w * p.x / 100, top: rect.y + rect.h * p.y / 100 })
    })
    for (let pass = 0; pass < 5; pass++) residents.forEach((a, i) => residents.slice(i + 1).forEach(b => {
      const ap = displayPositions.get(a.id)!, bp = displayPositions.get(b.id)!
      const dx = (bp.left - ap.left) * canvasW / 100, dy = (bp.top - ap.top) * canvasH / 100
      const distance = Math.hypot(dx, dy), minimum = 112
      if (distance >= minimum) return
      const angle = distance < .1 ? ((a.id * 37 + b.id * 17) % 360) * Math.PI / 180 : Math.atan2(dy, dx)
      const push = (minimum - distance) / 2
      const px = Math.cos(angle) * push * 100 / canvasW, py = Math.sin(angle) * push * 100 / canvasH
      ap.left = Math.max(rect.x + 2, Math.min(rect.x + rect.w - 2, ap.left - px)); ap.top = Math.max(rect.y + 3, Math.min(rect.y + rect.h - 3, ap.top - py))
      bp.left = Math.max(rect.x + 2, Math.min(rect.x + rect.w - 2, bp.left + px)); bp.top = Math.max(rect.y + 3, Math.min(rect.y + rect.h - 3, bp.top + py))
    }))
  }
  const ordered = [...props.animals].sort((a, b) => (displayPositions.get(a.id)?.top || 0) - (displayPositions.get(b.id)?.top || 0))
  const nearestAnimal = (event: React.MouseEvent, habitat: string) => {
    const box = viewport.current?.getBoundingClientRect()
    if (!box) return null
    let nearest: Animal | null = null, best = 72
    for (const animal of props.animals.filter(a => a.habitat === habitat)) {
      const p = displayPositions.get(animal.id); if (!p) continue
      const x = box.left + view.x + p.left * box.width * view.scale / 100
      const y = box.top + view.y + p.top * box.height * view.scale / 100
      const distance = Math.hypot(event.clientX - x, event.clientY - y)
      if (distance < best) { best = distance; nearest = animal }
    }
    return nearest
  }

  return <div className="map-shell">
    <div ref={viewport} className={`zoo-map-viewport ${dragging ? 'dragging' : ''}`} aria-label="可缩放的涂鸦动物园大地图"
      onWheel={e => { e.preventDefault(); const box = e.currentTarget.getBoundingClientRect(); zoomAt(viewRef.current.scale * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX - box.left, e.clientY - box.top) }}
      onDoubleClick={e => { if (gesture.current.moved) return; const box = e.currentTarget.getBoundingClientRect(); viewRef.current.scale > 1 ? reset() : zoomAt(2, e.clientX - box.left, e.clientY - box.top) }}
      onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}
      onClickCapture={e => { if (gesture.current.moved) { e.preventDefault(); e.stopPropagation(); gesture.current.moved = false } }}>
      <div className={`zoo-map-canvas phase-${props.phase}`} style={{ transform: `translate3d(${view.x}px,${view.y}px,0) scale(${view.scale})` }}>
        <img className="map-pixel-base" src="/img/zoo-images/scenes/zoo-map-pixel.png" alt="像素风动物园地图，包含草原、竹林、水池、雪地、林地和雨林" draggable={false}/>
        <div className="map-atmosphere" aria-hidden />
        {props.phase === 'night' && <div className="map-night-effects" aria-hidden><span className="map-stars"/>{[18,31,46,59,73,86].map((left,i)=><i key={left} style={{left:`${left}%`,top:`${20+(i%3)*22}%`,animationDelay:`${i*.42}s`}}/>)}</div>}
        {Object.entries(ZONE_RECTS).map(([name, rect]) => {
          const count = props.animals.filter(a => a.habitat === name).length
          return <section key={name} ref={node => props.habitatRef(name, node)} className={`map-zone ${props.flashHabitat === name && props.flash ? 'flash' : ''}`} style={{left:`${rect.x}%`,top:`${rect.y}%`,width:`${rect.w}%`,height:`${rect.h}%`}} aria-label={`${name}栖息地`}>
            <h3 className="habitat-label">{name}<small>{count} 位居民</small></h3>
            {props.mapSources[name]?.map(source => {
              const state = props.sources[source.id] || { stock: 0 }, pos = props.sourcePositions[source.id]
              return <button key={source.id} className={`map-source ${state.stock < 1 ? 'empty-source' : ''}`} style={{left:`${pos.x}%`,top:`${pos.y}%`}} onClick={()=>props.onCollect(source)} aria-label={`${source.label}，库存 ${state.stock}`} title={state.stock < 5 ? '每分钟恢复 1 份' : '库存已满'}>
                <span className="source-icon">{source.emoji}</span>
                <span className="source-label">{source.label}<b>×{state.stock}</b></span>
              </button>
            })}
          </section>
        })}
        {ordered.map(a => {
          const p = props.positions.current[a.id] || {x:45,y:48,dir:1,scaredUntil:0,jumping:false}, rect = ZONE_RECTS[a.habitat]
          if (!rect) return null
          const shown = displayPositions.get(a.id), left = shown?.left ?? rect.x + rect.w * p.x / 100, top = shown?.top ?? rect.y + rect.h * p.y / 100
          const intent = props.intents[a.id], status = meaningfulIntent(intent)
          const sleeping = intent?.label?.includes('睡') && a.customKind !== 'plant'
          const eating = /觅食|吃饭|吃饱/.test(intent?.label || '')
          return <button key={a.id} aria-label={`打开${a.name}的档案`} className={`animal map-animal ${p.jumping?'jump':''} ${a.customKind==='plant'?'plant':''} ${props.birthId===a.id&&props.flash?'newborn':''}`} style={{left:`${left}%`,top:`${top}%`,zIndex:20+Math.round(top)}} onClick={event=>props.onAnimal(nearestAnimal(event,a.habitat)||a)}>
            <span className="animal-shadow"/><img src={props.frameFor(a)} alt={a.name} style={{transform:`scaleX(${p.dir})`}} draggable={false}/><span className="aname">{a.name}{a.guestCreated&&!a.ownerUserId?' · 游客':''}</span>
            {status&&<span className={`intent-bubble ${intent?.interaction?'interaction':''}`} title={intent?.label}>{status}</span>}{sleeping&&<span className="sleep-zzz">Zzz</span>}{Date.now()<p.scaredUntil&&<span className="badge scared">！受惊了</span>}{a.satiety<35&&!eating&&<span className="badge hungry">{dietIcon(a)}饿了</span>}{props.speech[a.id]&&<span className="speech">{props.speech[a.id]}</span>}
          </button>
        })}
        {props.feedStation}
        <div className="map-clock" aria-label={`上海时间${PHASE_NAMES[props.phase]}${props.time}`}><span>{props.phase==='night'?'🌙':props.phase==='dusk'?'🌇':props.phase==='dawn'?'🌅':'☀️'}</span><b>{PHASE_NAMES[props.phase]}</b><time>{props.time}</time></div>
      </div>
    </div>
    <div className="map-controls" aria-label="地图缩放控制"><button onClick={()=>zoomAt(viewRef.current.scale+.35)} aria-label="放大">＋</button><button onClick={()=>zoomAt(viewRef.current.scale-.35)} aria-label="缩小">－</button><button onClick={reset} aria-label="复位">⌂</button></div>
  </div>
}
