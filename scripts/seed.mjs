// Seed script: uploads the 3 original animals into Blob (or local fallback data/).
// Usage: BLOB_READ_WRITE_TOKEN=... npx tsx scripts/seed.mjs   (or: npm run seed)
// Without a token it writes to data/zoo.json + data/images/ for local dev.
// Run once; re-running replaces the 3 seed animals (matched by id) instead of duplicating.
import { readFile } from 'fs/promises'
import path from 'path'
import { fileURLToPath } from 'url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(__dirname, '..')
const seedPath = path.join(root, 'seed-animals', 'seed.json')

const useBlob = !!process.env.BLOB_READ_WRITE_TOKEN
let put = null
let list = null
if (useBlob) {
  const blob = await import('@vercel/blob')
  put = blob.put
  list = blob.list
}

async function readDb() {
  if (useBlob && list) {
    const { blobs } = await list({ prefix: 'db/zoo.json' })
    const hit = blobs.find((b) => b.pathname === 'db/zoo.json')
    if (hit) {
      const res = await fetch(hit.url, { cache: 'no-store' })
      if (res.ok) return await res.json()
    }
    return { animals: [], nextId: 1, keeperBoard: [], devices: {}, trees: {} }
  }
  try {
    return JSON.parse(await readFile(path.join(root, 'data', 'zoo.json'), 'utf-8'))
  } catch {
    return { animals: [], nextId: 1, keeperBoard: [], devices: {}, trees: {} }
  }
}

async function writeDb(db) {
  if (useBlob && put) {
    await put('db/zoo.json', JSON.stringify(db), { access: 'public', addRandomSuffix: false, contentType: 'application/json' })
    return
  }
  const { mkdir, writeFile } = await import('fs/promises')
  await mkdir(path.join(root, 'data'), { recursive: true })
  await writeFile(path.join(root, 'data', 'zoo.json'), JSON.stringify(db, null, 2))
}

async function storeImage(buf, filename) {
  if (useBlob && put) {
    const b = await put(`animals/${filename}`, buf, { access: 'public', addRandomSuffix: false, contentType: 'image/png' })
    return b.url
  }
  const { mkdir, writeFile } = await import('fs/promises')
  await mkdir(path.join(root, 'data', 'images'), { recursive: true })
  await writeFile(path.join(root, 'data', 'images', filename), buf)
  return `/api/image/${filename}`
}

const seed = JSON.parse(await readFile(seedPath, 'utf-8'))
const db = await readDb()
if (!db.trees || Object.keys(db.trees).length === 0) {
  const now = Date.now()
  db.trees = {
    forest: { apples: 5, updatedAt: now },
    grassland: { apples: 5, updatedAt: now },
    rainforest: { apples: 5, updatedAt: now },
  }
}
for (const a of seed.animals) {
  const buf = await readFile(path.join(root, 'seed-animals', a.imageFile))
  const imageUrl = await storeImage(buf, `seed-${a.id}-${a.imageFile}`)
  // Bird's recorded habitat was 林地; current assignment puts birds in 雨林.
  const habitat = a.species === 'bird' ? '雨林' : a.habitat
  const record = {
    id: a.id, name: a.name, species: a.species, speciesLabel: a.speciesLabel,
    habitat, imageUrl, artistName: a.artistName, deviceId: undefined,
    score: a.score, verdict: a.verdict, comment: a.comment, suggestion: a.suggestion,
    specialApproval: !!a.specialApproval, createdAt: a.createdAt, lastFedAt: a.createdAt,
    affection: a.affection, level: a.level, feedCount: a.feedCount, playCount: a.playCount,
    ratingAvg: a.ratingAvg, ratingCount: a.ratingCount, ratings: {},
  }
  const idx = db.animals.findIndex((x) => x.id === a.id)
  if (idx >= 0) db.animals[idx] = record
  else db.animals.push(record)
  console.log(`seeded #${a.id} ${a.name} (${a.speciesLabel} -> ${habitat}) score=${a.score} -> ${imageUrl}`)
}
db.animals.sort((x, y) => (x.createdAt < y.createdAt ? 1 : -1))
db.nextId = Math.max(db.nextId || 1, ...db.animals.map((a) => a.id + 1))
await writeDb(db)
console.log(`done. total animals=${db.animals.length}, nextId=${db.nextId}, storage=${useBlob ? 'blob' : 'local data/'}`)
