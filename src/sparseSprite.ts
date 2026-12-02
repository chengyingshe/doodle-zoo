// Native-resolution processing: never edit the source image or its line pixels.
export function fillSparseSprite(source: Uint8ClampedArray, width: number, height: number) {
  const count = width * height
  if (width < 1 || height < 1 || source.length !== count * 4) throw new Error('Invalid sprite dimensions')
  const exterior = new Uint8Array(count), queue = new Uint32Array(count)
  let head = 0, tail = 0
  // Even faint antialiased line pixels form a barrier; only transparent pixels fill.
  const visit = (p: number) => {
    if (!exterior[p] && source[p * 4 + 3] === 0) {
      exterior[p] = 1
      queue[tail++] = p
    }
  }
  for (let x = 0; x < width; x++) { visit(x); visit((height - 1) * width + x) }
  for (let y = 0; y < height; y++) { visit(y * width); visit(y * width + width - 1) }
  while (head < tail) {
    const p = queue[head++], x = p % width, y = Math.floor(p / width)
    if (x > 0) visit(p - 1)
    if (x + 1 < width) visit(p + 1)
    if (y > 0) visit(p - width)
    if (y + 1 < height) visit(p + width)
  }
  const result = new Uint8ClampedArray(source)
  for (let p = 0; p < count; p++) {
    if (source[p * 4 + 3]) continue
    const i = p * 4
    if (!exterior[p]) result.set([255, 246, 221, 235], i)
    // Dilate the original strokes, NOT the cream-filled silhouette, by one pixel.
    const x = p % width, y = Math.floor(p / width)
    let nearest = -1, alpha = 0
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      if (x + dx < 0 || x + dx >= width || y + dy < 0 || y + dy >= height) continue
      const j = ((y + dy) * width + x + dx) * 4
      if (source[j + 3] > alpha) { nearest = j; alpha = source[j + 3] }
    }
    if (nearest < 0) continue
    const a = alpha / 255, background = result[i + 3] / 255, combined = a + background * (1 - a)
    for (let c = 0; c < 3; c++) result[i + c] = (source[nearest + c] * a + result[i + c] * background * (1 - a)) / combined
    result[i + 3] = combined * 255
  }
  return result
}

const cache = new WeakMap<HTMLImageElement, HTMLCanvasElement | null>()
export function prepareSparseSprite(img: HTMLImageElement): HTMLCanvasElement | null {
  if (cache.has(img)) return cache.get(img)!
  try {
    const canvas = document.createElement('canvas')
    canvas.width = img.naturalWidth; canvas.height = img.naturalHeight
    const ctx = canvas.getContext('2d')!
    ctx.drawImage(img, 0, 0)
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height)
    pixels.data.set(fillSparseSprite(pixels.data, canvas.width, canvas.height))
    ctx.putImageData(pixels, 0, 0)
    cache.set(img, canvas)
    return canvas
  } catch {
    // Cache failures too: no repeated readback/exception in the animation loop.
    cache.set(img, null)
    return null
  }
}
