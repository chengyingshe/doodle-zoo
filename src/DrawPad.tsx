import { useRef, useState, useEffect } from 'react'

const COLORS = ['#222222', '#e11d48', '#f97316', '#eab308', '#16a34a', '#0ea5e9', '#7c3aed', '#ec4899', '#ffffff']

export default function DrawPad({ onDone }: { onDone: (dataUrl: string) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [color, setColor] = useState('#222222')
  const [size, setSize] = useState(8)
  const [erasing, setErasing] = useState(false)
  const [drawing, setDrawing] = useState(false)
  const [canUndo, setCanUndo] = useState(false)
  const history = useRef<string[]>([])

  useEffect(() => {
    const c = canvasRef.current!
    const ctx = c.getContext('2d')!
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, c.width, c.height)
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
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
    pushHistory()
    setDrawing(true)
    const ctx = canvasRef.current!.getContext('2d')!
    const p = pos(e)
    ctx.beginPath()
    ctx.moveTo(p.x, p.y)
    ctx.strokeStyle = erasing ? '#ffffff' : color
    ctx.lineWidth = erasing ? size * 3 : size
    ctx.lineTo(p.x + 0.1, p.y + 0.1)
    ctx.stroke()
    ;(e.target as HTMLElement).setPointerCapture(e.pointerId)
  }
  function move(e: React.PointerEvent) {
    if (!drawing) return
    const ctx = canvasRef.current!.getContext('2d')!
    const p = pos(e)
    ctx.lineTo(p.x, p.y)
    ctx.stroke()
  }
  function undo() {
    const prev = history.current.pop()
    if (!prev) { setCanUndo(false); return }
    const img = new Image()
    img.onload = () => {
      const ctx = canvasRef.current!.getContext('2d')!
      ctx.clearRect(0, 0, 640, 640)
      ctx.drawImage(img, 0, 0)
    }
    img.src = prev
    setCanUndo(history.current.length > 0)
  }
  function clear() {
    pushHistory()
    const ctx = canvasRef.current!.getContext('2d')!
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, 640, 640)
  }

  return (
    <div className="drawpad">
      <canvas
        ref={canvasRef} width={640} height={640}
        onPointerDown={start} onPointerMove={move}
        onPointerUp={() => setDrawing(false)} onPointerLeave={() => setDrawing(false)}
      />
      <div className="tools">
        <div className="swatches">
          {COLORS.map((c) => (
            <button key={c} className={color === c && !erasing ? 'sw active' : 'sw'}
              style={{ background: c }} onClick={() => { setColor(c); setErasing(false) }} aria-label={c} />
          ))}
        </div>
        <label>笔刷 <input type="range" min={3} max={30} value={size} onChange={(e) => setSize(Number(e.target.value))} /></label>
        <button className={erasing ? 'btn active' : 'btn'} onClick={() => setErasing(!erasing)}>橡皮</button>
        <button className="btn" onClick={undo} disabled={!canUndo}>撤销</button>
        <button className="btn" onClick={clear}>清空</button>
        <button className="btn primary" onClick={() => onDone(canvasRef.current!.toDataURL('image/png'))}>画好啦，下一步</button>
      </div>
    </div>
  )
}
