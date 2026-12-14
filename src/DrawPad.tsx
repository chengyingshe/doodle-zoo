import { useEffect, useRef, useState } from 'react'

const COLORS = ['#f8fafc', '#222222', '#e11d48', '#f97316', '#eab308', '#16a34a', '#0ea5e9', '#7c3aed', '#ec4899']
const MAX_UPLOAD_BYTES = 12 * 1024 * 1024
export interface DrawDraft { image: ImageData; history: ImageData[]; redo: ImageData[]; color: string; brushSize: number; eraserSize: number; erasing: boolean }
export default function DrawPad({ onDone, onNotice, draft, onDraftChange }: { onDone: (dataUrl: string) => void; onNotice?: (message: string) => void; draft?: DrawDraft | null; onDraftChange?: (draft: DrawDraft) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [color, setColor] = useState(draft?.color || '#f8fafc')
  const [brushSize, setBrushSize] = useState(draft?.brushSize || 8), [eraserSize, setEraserSize] = useState(draft?.eraserSize || 24)
  const [erasing, setErasing] = useState(draft?.erasing || false)
  const drawing = useRef<number | null>(null), history = useRef<ImageData[]>(draft?.history || []), redo = useRef<ImageData[]>(draft?.redo || [])
  const [revision, setRevision] = useState(0), [hasContent, setHasContent] = useState(false)
  const [dragOver, setDragOver] = useState(false), [loadingImage, setLoadingImage] = useState(false), [uploadedName, setUploadedName] = useState('')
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
  function clear() { if (!window.confirm('确定清空画布吗？清空后仍可撤销。')) return; pushHistory(); ctx().clearRect(0, 0, 640, 640); setUploadedName(''); changed() }
  function done() { if (!hasContent) { onNotice?.('画布还没有内容，画一笔或上传一张图片就可以继续'); return } onDone(canvasRef.current!.toDataURL('image/png')) }
  async function decodeImage(file: File): Promise<ImageBitmap | HTMLImageElement> {
    try { return await createImageBitmap(file, { imageOrientation: 'from-image' }) } catch { /* fall through to <img> decoding */ }
    const url = URL.createObjectURL(file)
    try {
      return await new Promise<HTMLImageElement>((resolve, reject) => {
        const img = new Image()
        img.onload = () => resolve(img)
        img.onerror = () => reject(new Error('decode failed'))
        img.src = url
      })
    } finally { setTimeout(() => URL.revokeObjectURL(url), 1000) }
  }
  async function loadFile(file: File | undefined | null) {
    if (!file || loadingImage) return
    if (!file.type.startsWith('image/')) { onNotice?.('请选择图片文件（PNG、JPG 或 WebP）'); return }
    if (file.size > MAX_UPLOAD_BYTES) { onNotice?.('图片超过 12MB，换一张小一点的吧'); return }
    if (hasContent && !window.confirm('上传图片会替换当前画布内容（之后仍可撤销），继续吗？')) return
    setLoadingImage(true)
    try {
      const image = await decodeImage(file)
      const width = 'naturalWidth' in image ? image.naturalWidth : image.width
      const height = 'naturalHeight' in image ? image.naturalHeight : image.height
      if (!width || !height) throw new Error('empty image')
      pushHistory()
      const c = ctx(), box = 640 - 48, scale = Math.min(box / width, box / height)
      const w = Math.max(1, Math.round(width * scale)), h = Math.max(1, Math.round(height * scale))
      c.globalCompositeOperation = 'source-over'
      c.clearRect(0, 0, 640, 640)
      c.imageSmoothingEnabled = true; c.imageSmoothingQuality = 'high'
      c.drawImage(image, (640 - w) / 2, (640 - h) / 2, w, h)
      if ('close' in image) image.close()
      setErasing(false); setUploadedName(file.name || '已粘贴的图片'); changed()
      onNotice?.('图片已载入画布，可以继续补画，或用橡皮修掉多余背景')
    } catch {
      onNotice?.('这张图片没能打开，换一张 PNG、JPG 或 WebP 试试')
    } finally { setLoadingImage(false) }
  }
  useEffect(() => {
    function onPaste(e: ClipboardEvent) {
      const file = Array.from(e.clipboardData?.files || []).find(f => f.type.startsWith('image/'))
      if (file) { e.preventDefault(); void loadFile(file) }
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  })
  return <div className="draw-workspace">
    <div className="drawing-tip"><b>两种入园方式</b><span>现场画一只，或者上传一张现成的图片</span><small>画全身、正面、留一点边距，园长看得更准。上传建议用透明 PNG 或纯色背景，系统会自动处理边缘背景；复杂背景载入后可用橡皮修边。</small>
      <button type="button" className="btn primary upload-btn" onClick={() => fileRef.current?.click()} disabled={loadingImage}>{loadingImage ? '正在载入…' : '上传图片入园'}</button>
      <small>也可以把图片拖到画布上，或直接粘贴（Ctrl/⌘+V）。支持 PNG、JPG、WebP，最大 12MB。</small></div>
    <div className={`drawpad${dragOver ? ' drag-over' : ''}`}
      onDragOver={e => { e.preventDefault(); setDragOver(true) }}
      onDragLeave={() => setDragOver(false)}
      onDrop={e => { e.preventDefault(); setDragOver(false); void loadFile(e.dataTransfer.files?.[0]) }}>
      <canvas ref={canvasRef} width={640} height={640} style={{ touchAction: 'none' }} onPointerDown={start} onPointerMove={move} onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish} aria-label="动物画布，可现场绘画，也可拖放图片到这里"/>
      <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden aria-label="上传动物图片"
        onChange={e => { void loadFile(e.target.files?.[0]); e.target.value = '' }}/>
      <div className="tools"><div className="brush-preview" title={`当前${erasing ? '橡皮' : '画笔'} ${size} 像素`}><i style={{ background: erasing ? '#fff' : color, width: Math.max(8, size), height: Math.max(8, size) }}/><span>{erasing ? '橡皮 ' : ''}{size}px</span></div>
        <div className="swatches">{COLORS.map(c => <button type="button" key={c} className={color === c && !erasing ? 'sw active' : 'sw'} style={{ background: c }} onClick={() => { setColor(c); setErasing(false) }} aria-label={`画笔颜色 ${c}`}/>)}</div>
        <label>{erasing ? '橡皮' : '画笔'}粗细 <input type="range" min={3} max={erasing ? 90 : 30} value={size} onChange={e => (erasing ? setEraserSize : setBrushSize)(Number(e.target.value))}/></label>
        <button type="button" className="btn" onClick={() => fileRef.current?.click()} disabled={loadingImage}>{loadingImage ? '载入中…' : '上传图片'}</button>
        <button type="button" className={erasing ? 'btn active' : 'btn'} onClick={() => setErasing(!erasing)}>{erasing ? '切回画笔' : '橡皮'}</button>
        <button type="button" className="btn" onClick={() => restore(history.current, redo.current)} disabled={!history.current.length}>撤销</button>
        <button type="button" className="btn" onClick={() => restore(redo.current, history.current)} disabled={!redo.current.length}>重做</button>
        <button type="button" className="btn" onClick={clear} disabled={!hasContent}>清空</button>
        <small role="status">{uploadedName ? `已载入：${uploadedName}，可补画或直接继续` : hasContent ? '画作已有内容，可以继续' : '画一笔，或上传一张图片即可继续'}</small><button type="button" className="btn primary draw-next" onClick={done} disabled={!hasContent || loadingImage}>下一步：起名选种 →</button>
      </div></div></div>
}
