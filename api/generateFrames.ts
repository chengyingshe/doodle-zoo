// POST /api/generateFrames { animalId, deviceId, poses? }
// Generates AI action frames for one animal from its own hand-drawn doodle:
// walk1/walk2 (two steps of a walk cycle), eat, sleep. Only the animal's
// owner (matching deviceId) can trigger it; plants are rejected. Each pose
// is one gpt-image-2 /images/edits call with the doodle as reference
// ("keep this exact character and style, only change the pose"), run in
// parallel; frames are stored on Blob as animals/<id>-<pose>.png and saved
// to the animal row's frames column. Poses already present are skipped, so
// a retry only generates what is missing. Key comes from env SUB2API_KEY.
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, storeImage, type AnimalFrames } from './_lib.js'

const BASE = 'https://sub2api.chengying-she.top/v1'
type Pose = 'walk1' | 'walk2' | 'eat' | 'sleep'
const ALL_POSES: Pose[] = ['walk1', 'walk2', 'eat', 'sleep']
const PROMPTS: Record<Pose, string> = {
  walk1: 'Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is walking, mid-stride with its left front leg forward and right back leg back.',
  walk2: 'Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is walking, mid-stride with its right front leg forward and left back leg back (the other step of the walk cycle).',
  eat: 'Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is eating, head lowered toward the ground, mouth open as if munching food.',
  sleep: 'Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is sleeping, lying down curled up with its eyes closed, a small "Z" floating above its head.',
}

async function editPose(key: string, imageBuf: Buffer, pose: Pose): Promise<Buffer> {
  const form = new FormData()
  form.append('model', 'gpt-image-2')
  form.append('prompt', PROMPTS[pose])
  form.append('size', '1024x1024')
  // Copy into a plain ArrayBuffer: TS's BlobPart rejects Buffer<ArrayBufferLike>.
  const ab = new ArrayBuffer(imageBuf.byteLength)
  new Uint8Array(ab).set(imageBuf)
  form.append('image[]', new Blob([ab], { type: 'image/png' }), 'doodle.png')
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), 55000)
  try {
    const res = await fetch(`${BASE}/images/edits`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${key}` },
      body: form,
      signal: ctrl.signal,
    })
    if (!res.ok) throw new Error(`生图服务返回 ${res.status}`)
    const data = (await res.json()) as { data?: { b64_json?: string; url?: string }[] }
    const first = data.data?.[0]
    if (first?.b64_json) return Buffer.from(first.b64_json, 'base64')
    if (first?.url) {
      const img = await fetch(first.url)
      if (!img.ok) throw new Error('取回生成图失败')
      return Buffer.from(await img.arrayBuffer())
    }
    throw new Error('生图服务没有返回图片')
  } finally {
    clearTimeout(timer)
  }
}

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { animalId, deviceId, poses } = (req.body || {}) as {
    animalId?: unknown; deviceId?: unknown; poses?: unknown
  }
  const id = Number(animalId)
  if (!id || typeof deviceId !== 'string' || !deviceId) {
    return res.status(400).json({ error: '缺少 animalId 或 deviceId' })
  }
  const key = process.env.SUB2API_KEY
  if (!key) return res.status(500).json({ error: '未配置生图服务' })
  const db = await readDb()
  const animal = db.animals.find((a) => a.id === id)
  if (!animal) return res.status(404).json({ error: '找不到这只动物' })
  if (animal.customKind === 'plant') {
    return res.status(400).json({ error: '植物不需要动作帧' })
  }
  if (animal.deviceId !== deviceId) {
    return res.status(403).json({ error: '只有这只动物的主人可以生成它的动作' })
  }
  const wanted = (Array.isArray(poses) ? (poses as unknown[]) : ALL_POSES)
    .map(String)
    .filter((p): p is Pose => (ALL_POSES as string[]).includes(p))
  const missing = wanted.filter((p) => !animal.frames?.[p])
  if (!missing.length) {
    return res.status(200).json({ frames: animal.frames || {}, generated: [], failed: [] })
  }
  const imgRes = await fetch(animal.imageUrl)
  if (!imgRes.ok) return res.status(502).json({ error: '取回原画失败' })
  const imageBuf = Buffer.from(await imgRes.arrayBuffer())
  const results = await Promise.allSettled(
    missing.map(async (pose) => {
      const png = await editPose(key, imageBuf, pose)
      const url = await storeImage(png, `${animal.id}-${pose}.png`)
      return [pose, url] as const
    }),
  )
  const frames: AnimalFrames = { ...(animal.frames || {}) }
  const generated: string[] = []
  const failed: string[] = []
  results.forEach((r, i) => {
    if (r.status === 'fulfilled') {
      frames[r.value[0]] = r.value[1]
      generated.push(r.value[0])
    } else {
      failed.push(missing[i])
    }
  })
  if (generated.length) {
    animal.frames = frames
    await writeDb(db)
  }
  return res.status(200).json({ frames, generated, failed })
}
