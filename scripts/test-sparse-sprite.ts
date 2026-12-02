import assert from 'node:assert/strict'
import { fillSparseSprite, prepareSparseSprite } from '../src/sparseSprite'
const w = 11, pixels = new Uint8ClampedArray(w * w * 4)
for (let y = 2; y <= 8; y++) for (let x = 2; x <= 8; x++) {
  if (x === 2 || x === 8 || y === 2 || y === 8) pixels.set([12, 20, 16, 255], (y * w + x) * 4)
}
const at = (data: Uint8ClampedArray, x: number, y: number) => [...data.slice((y * w + x) * 4, (y * w + x) * 4 + 4)]
const result = fillSparseSprite(pixels, w, w)
assert.deepEqual(at(result, 5, 5), [255, 246, 221, 235], 'closed interior cream')
assert.deepEqual(at(result, 0, 0), [0, 0, 0, 0], 'exterior transparent')
assert.deepEqual(at(result, 1, 5), [12, 20, 16, 255], 'one-pixel stroke dilation')
assert.deepEqual(at(result, 0, 5), [0, 0, 0, 0], 'no two-pixel dilation')
for (let i = 0; i < pixels.length; i += 4) if (pixels[i + 3]) assert.deepEqual([...result.slice(i, i + 4)], [...pixels.slice(i, i + 4)], 'original strokes preserved')
assert.deepEqual(at(pixels, 5, 5), [0, 0, 0, 0], 'source not mutated')
pixels.fill(0, (2 * w + 5) * 4, (2 * w + 5) * 4 + 4)
assert.deepEqual(at(fillSparseSprite(pixels, w, w), 5, 5), [0, 0, 0, 0], 'open contour remains unfilled')
assert.deepEqual(fillSparseSprite(new Uint8ClampedArray(4), 1, 1), new Uint8ClampedArray(4))
assert.throws(() => fillSparseSprite(pixels, 0, 0))
// Without a DOM, preparation must fail safely and cache that fallback.
const image = {} as HTMLImageElement
assert.equal(prepareSparseSprite(image), null)
assert.equal(prepareSparseSprite(image), null)
console.log('Sparse sprite tests passed')
