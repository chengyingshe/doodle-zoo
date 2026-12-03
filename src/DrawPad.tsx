import { useEffect, useRef, useState } from 'react'

const COLORS = ['#f8fafc', '#222222', '#e11d48', '#f97316', '#eab308', '#16a34a', '#0ea5e9', '#7c3aed', '#ec4899']
export interface DrawDraft { image: ImageData; history: ImageData[]; redo: ImageData[]; color: string; brushSize: number; eraserSize: number; erasing: boolean }
export default function DrawPad({ onDone, onNotice, draft, onDraftChange }: { onDone: (dataUrl: string) => void; onNotice?: (message: string) => void; draft?: DrawDraft | null; onDraftChange?: (draft: DrawDraft) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [color, setColor] = useState(draft?.color || '#f8fafc')
  const [brushSize, setBrushSize] = useState(draft?.brushSize || 8), [eraserSize, setEraserSize] = useState(draft?.eraserSize || 24)
  const [erasing, setErasing] = useState(draft?.erasing || false)
  const drawing = useRef<number | null>(null), history = useRef<ImageData[]>(draft?.history || []), redo = useRef<ImageData[]>(draft?.redo || [])
  const [revision, setRevision] = useState(0), [hasContent, setHasContent] = useState(false)
  const size = erasing ? eraserSize : brushSize
  const ctx = () => canvasRef.current!.getContext('2d')!
  const snapshot = () => ctx().getImageData(0, 0, 640, 640)
  function changed() { const image = snapshot(); setHasContent(image.data.some((v, i) => i % 4 === 3 && v > 0)); setRevision(v => v + 1) }
  useEffect(() => { if (draft?.image) ctx().putImageData(draft.image, 0, 0); changed() }, [])
  useEffect(() => { onDraftChange?.({ image: snapshot(), history: [...history.current], redo: [...redo.current], color, brushSize, eraserSize, erasing }) }, [revision, color, brushSize, eraserSize, erasing])
  function pos(e: React.PointerEvent) { const r = canvasRef.current!.getBoundingClientRect(); return { x: (e.clientX - r.left) * 640 / r.width, y: (e.clientY - r.top) * 640 / r.height } }
  function pushHistory() { history.current.push(snapshot()); if (history.current.length > 30) history.current.shift(); redo.current = [] }
  function start(e: React.PointerEvent) {
    if (drawing.current !== null || e.button !== 0) return
    pushHistory(); drawing.current = e.pointerId
    const c = ctx(), p = pos(e); c.lineCap = 'round'; c.lineJoin = 'round'
    c.globalCompositeOperation = erasing ? 'destination-out' : 'source-over'; c.strokeStyle = color; c.lineWidth = size
    c.beginPath(); c.moveTo(p.x, p.y); c.lineTo(p.x + .1, p.y + .1); c.stroke(); e.currentTarget.setPointerCapture(e.pointerId)
  }
  function move(e: React.PointerEvent) { if (drawing.current !== e.pointerId) return; const p = pos(e); ctx().lineTo(p.x, p.y); ctx().stroke() }
  function finish(e: React.PointerEvent) { if (drawing.current !== e.pointerId) return; drawing.current = null; changed() }
  function restore(from: ImageData[], to: ImageData[]) { const image = from.pop(); if (!image) return; to.push(snapshot()); ctx().putImageData(image, 0, 0); changed() }
  function clear() { if (!window.confirm('确定清空画布吗？清空后仍可撤销。')) return; pushHistory(); ctx().clearRect(0, 0, 640, 640); changed() }
  function done() { if (!hasContent) { onNotice?.('画布还没有内容，画一笔就可以继续'); return } onDone(canvasRef.current!.toDataURL('image/png')) }
  return <div className="draw-workspace">
    <div className="drawing-tip"><b>画法小提示</b><span>画全身、正面、留一点边距，园长看得更准</span><small>背景会自动变透明；画一笔有内容就可以进入下一步</small></div>
    <div className="drawpad"><canvas ref={canvasRef} width={640} height={640} style={{ touchAction: 'none' }} onPointerDown={start} onPointerMove={move} onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish} aria-label="动物画布"/>
      <div className="tools"><div className="brush-preview" title={`当前${erasing ? '橡皮' : '画笔'} ${size} 像素`}><i style={{ background: erasing ? '#fff' : color, width: Math.max(8, size), height: Math.max(8, size) }}/><span>{erasing ? '橡皮 ' : ''}{size}px</span></div>
        <div className="swatches">{COLORS.map(c => <button type="button" key={c} className={color === c && !erasing ? 'sw active' : 'sw'} style={{ background: c }} onClick={() => { setColor(c); setErasing(false) }} aria-label={`画笔颜色 ${c}`}/>)}</div>
        <label>{erasing ? '橡皮' : '画笔'}粗细 <input type="range" min={3} max={erasing ? 90 : 30} value={size} onChange={e => (erasing ? setEraserSize : setBrushSize)(Number(e.target.value))}/></label>
        <button type="button" className={erasing ? 'btn active' : 'btn'} onClick={() => setErasing(!erasing)}>{erasing ? '切回画笔' : '橡皮'}</button>
        <button type="button" className="btn" onClick={() => restore(history.current, redo.current)} disabled={!history.current.length}>撤销</button>
        <button type="button" className="btn" onClick={() => restore(redo.current, history.current)} disabled={!redo.current.length}>重做</button>
        <button type="button" className="btn" onClick={clear} disabled={!hasContent}>清空</button>
        <small role="status">{hasContent ? '画作已有内容，可以继续' : '画一笔有内容即可继续'}</small><button type="button" className="btn primary draw-next" onClick={done} disabled={!hasContent}>下一步：起名选种 →</button>
      </div></div></div>
}
