// POST /api/admitAnimal { imageData, species, name, artistName, review, deviceId?, specialApproval?,
//   custom?: { label, description, kind: "animal"|"plant", habitat, foods, friendlyWith } }
// species can be a built-in id, an existing custom species id ("custom-N"),
// or "custom" together with `custom` to define a brand-new custom species.
// Custom species are stored server-side in db.customSpecies so everyone sees them.
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, storeImage, publicAnimal, levelFor, FOODS } from './_lib.js'

const LABELS: Record<string, string> = {
  cat: '猫', dog: '狗', rabbit: '兔子', panda: '熊猫', elephant: '大象', giraffe: '长颈鹿',
  lion: '狮子', penguin: '企鹅', bird: '鸟', turtle: '乌龟', fox: '狐狸', monkey: '猴子',
  tiger: '老虎', zebra: '斑马', hippo: '河马', kangaroo: '袋鼠', peacock: '孔雀',
  deer: '鹿', squirrel: '松鼠', raccoon: '浣熊',
}
const HABITATS: Record<string, string> = {
  panda: '竹林', penguin: '雪地', bird: '雨林', turtle: '水池', hippo: '水池',
  fox: '林地', peacock: '林地', deer: '林地', squirrel: '林地', raccoon: '林地',
  cat: '林地', dog: '林地', rabbit: '林地',
  tiger: '草原', zebra: '草原', kangaroo: '草原', elephant: '草原', giraffe: '草原', lion: '草原',
  monkey: '雨林',
}
const VALID_HABITATS = ['草原', '竹林', '水池', '雪地', '林地', '雨林']
const VALID_FOODS = new Set(FOODS.map((f) => f.id))

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { imageData, species, name, artistName, review, deviceId, specialApproval, custom } = (req.body || {}) as Record<string, unknown>
  if (!imageData || typeof imageData !== 'string' || !species || !name) {
    return res.status(400).json({ error: '缺少 imageData、species 或 name' })
  }
  const db = await readDb()
  let speciesId = String(species)
  let speciesLabel = LABELS[speciesId] || speciesId
  let habitat = HABITATS[speciesId] || '草原'
  let isCustom = false
  let customKind: 'animal' | 'plant' | undefined
  let customDescription: string | undefined
  let customFoods: string[] | undefined
  let customSpeciesId: string | undefined

  const customDef = (custom || {}) as Record<string, unknown>
  if (speciesId === 'custom') {
    // Define a brand-new custom species.
    const label = String(customDef.label || '').trim().slice(0, 12)
    const description = String(customDef.description || '').trim().slice(0, 120)
    const kind = customDef.kind === 'plant' ? 'plant' : 'animal'
    const hab = String(customDef.habitat || '林地')
    const foods = Array.isArray(customDef.foods)
      ? (customDef.foods as unknown[]).map(String).filter((f) => VALID_FOODS.has(f)).slice(0, 4)
      : []
    const friendlyWith = Array.isArray(customDef.friendlyWith)
      ? (customDef.friendlyWith as unknown[]).map(String).filter((f) => LABELS[f]).slice(0, 3)
      : []
    if (!label || !description || !foods.length || !VALID_HABITATS.includes(hab)) {
      return res.status(400).json({ error: '自创种类需要名字、描述、栖息地和至少一种食物' })
    }
    // Reuse an identical custom species if the same user-defined one already exists.
    const existing = db.customSpecies.find((c) => c.label === label && c.description === description && c.kind === kind)
    if (existing) {
      customSpeciesId = existing.id
    } else {
      customSpeciesId = `custom-${db.nextCustomId++}`
      db.customSpecies.push({
        id: customSpeciesId, label, description, kind, habitat: hab, foods,
        friendlyWith: kind === 'plant' ? [] : friendlyWith,
        createdBy: String(artistName || '访客').slice(0, 20),
        createdAt: new Date().toISOString(),
      })
    }
    speciesId = customSpeciesId
    speciesLabel = label
    habitat = hab
    isCustom = true
    customKind = kind
    customDescription = description
    customFoods = foods
  } else {
    const existing = db.customSpecies.find((c) => c.id === speciesId)
    if (existing) {
      speciesLabel = existing.label
      habitat = existing.habitat
      isCustom = true
      customKind = existing.kind
      customDescription = existing.description
      customFoods = existing.foods
      customSpeciesId = existing.id
    }
  }

  const id = db.nextId++
  const now = new Date().toISOString()
  const png = Buffer.from(imageData.replace(/^data:image\/\w+;base64,/, ''), 'base64')
  const imageUrl = await storeImage(png, `${id}-${Date.now()}.png`)
  const r = (review || {}) as { score?: number; verdict?: string; comment?: string; suggestion?: string }
  const animal = {
    id, name: String(name).slice(0, 20), species: speciesId,
    speciesLabel,
    habitat,
    imageUrl, artistName: String(artistName || '访客').slice(0, 20) || '访客',
    deviceId: typeof deviceId === 'string' ? deviceId : undefined,
    score: Number(r.score) || 0, verdict: String(r.verdict || ''), comment: String(r.comment || ''),
    suggestion: String(r.suggestion || ''), specialApproval: !!specialApproval,
    createdAt: now, lastFedAt: now, affection: 10, level: 1, feedCount: 0, playCount: 0,
    ratingAvg: null, ratingCount: 0, ratings: {},
    isCustom, customKind, customDescription, customFoods, customSpeciesId,
  }
  animal.level = levelFor(animal.affection)
  db.animals.unshift(animal)
  await writeDb(db)
  return res.status(200).json({ animal: publicAnimal(animal, typeof deviceId === 'string' ? deviceId : undefined) })
}
