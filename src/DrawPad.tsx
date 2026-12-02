import { useEffect, useRef, useState } from 'react'

const COLORS = ['#222222', '#e11d48', '#f97316', '#eab308', '#16a34a', '#0ea5e9', '#7c3aed', '#ec4899']

export default function DrawPad({ onDone, onNotice }: { onDone: (dataUrl: string) => void; onNotice?: (message: string) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [color, setColor] = useState('#222222')
  const [size, setSize] = useState(8)
  const [erasing, setErasing] = useState(false)
  const [drawing, setDrawing] = useState(false)
  const [canUndo, setCanUndo] = useState(false)
  const strokes = useRef(0)
  const history = useRef<string[]>([])

  useEffect(() => {
    const ctx = canvasRef.current!.getContext('2d')!
    ctx.clearRect(0, 0, 640, 640)
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'
  }, [])

  function pos(e: React.PointerEvent) {
    const r = canvasRef.current!.getBoundingClientRect()
    return { x: (e.clientX - r.left) * (640 / r.width), y: (e.clientY - r.top) * (640 / r.height) }
  }
  function pushHistory() {
    history.current.push(canvasRef.current!.toDataURL('image/png'))
    if (history.current.length > 30) history.current.shift()
    setCanUndo(true)
  }
  function start(e: React.PointerEvent) {
    pushHistory(); setDrawing(true); strokes.current += 1
    const ctx = canvasRef.current!.getContext('2d')!, p = pos(e)
    ctx.beginPath(); ctx.moveTo(p.x, p.y)
    ctx.globalCompositeOperation = erasing ? 'destination-out' : 'source-over'
    ctx.strokeStyle = color; ctx.lineWidth = erasing ? size * 3 : size
    ctx.lineTo(p.x + .1, p.y + .1); ctx.stroke()
    ;(e.target as HTMLElement).setPointerCapture(e.pointerId)
  }
  function move(e: React.PointerEvent) {
    if (!drawing) return
    const ctx = canvasRef.current!.getContext('2d')!, p = pos(e)
    ctx.lineTo(p.x, p.y); ctx.stroke()
  }
  function undo() {
    const prev = history.current.pop(); if (!prev) { setCanUndo(false); return }
    const img = new Image()
    img.onload = () => { const ctx = canvasRef.current!.getContext('2d')!; ctx.clearRect(0, 0, 640, 640); ctx.drawImage(img, 0, 0) }
    img.src = prev; strokes.current = Math.max(0, strokes.current - 1); setCanUndo(history.current.length > 0)
  }
  function clear() { pushHistory(); canvasRef.current!.getContext('2d')!.clearRect(0, 0, 640, 640); strokes.current = 0 }
  function done() {
    if (strokes.current < 2) { onNotice?.('先画几笔吧'); return }
    onDone(canvasRef.current!.toDataURL('image/png'))
  }

  return <div className="draw-workspace">
    <div className="drawing-tip"><b>画法小提示</b><span>画全身、正面、留一点边距，园长看得更准</span><small>背景会自动变透明，放心画</small></div>
    <div className="drawpad">
      <canvas ref={canvasRef} width={640} height={640} onPointerDown={start} onPointerMove={move}
        onPointerUp={() => setDrawing(false)} onPointerLeave={() => setDrawing(false)} aria-label="动物画布" />
      <div className="tools">
        <div className="brush-preview" title={`当前画笔 ${size} 像素`}><i style={{ background: erasing ? '#fff' : color, width: Math.max(8, size), height: Math.max(8, size) }}/><span>{erasing ? '橡皮' : `${size}px`}</span></div>
        <div className="swatches">{COLORS.map(c => <button type="button" key={c} className={color === c && !erasing ? 'sw active' : 'sw'} style={{ background: c }} onClick={() => { setColor(c); setErasing(false) }} aria-label={`画笔颜色 ${c}`} />)}</div>
        <label>粗细 <input type="range" min={3} max={30} value={size} onChange={e => setSize(Number(e.target.value))}/></label>
        <button type="button" className={erasing ? 'btn active' : 'btn'} onClick={() => setErasing(!erasing)}>🧽 橡皮</button>
        <button type="button" className="btn" onClick={undo} disabled={!canUndo}>↩️ 撤销</button>
        <button type="button" className="btn" onClick={clear}>🗑️ 清空</button>
        <button type="button" className="btn primary draw-next" onClick={done}>下一步：起名选种 →</button>
      </div>
    </div>
  </div>
}
