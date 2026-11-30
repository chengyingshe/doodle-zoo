// POST /api/interactAnimal { animalId, action: "feed"|"play"|"soothe", deviceId?, nickname?, foodId? }
// feed: costs 1 unit of the named food from the device's inventory.
//   main food -> satiety 100, +10 affection, +5 keeper points
//   supplement (apple/honey for a few species) -> +25 satiety, +5 affection, +3 points
//   wrong food -> +5 satiety, +2 affection, +2 points (the animal barely touches it)
// Plants: same numbers, the client just calls it 浇水/晒太阳 and shows 水分/阳光.
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, getDevice, publicAnimal, levelFor, weekKey, foodEffect, FOOD_LABEL, satietyOf } from './_lib.js'

const POINTS: Record<string, number> = { feed: 5, play: 0, soothe: 4 }
const AFFECTION: Record<string, number> = { feed: 10, play: 8, soothe: 6 }

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { animalId, action, deviceId, nickname, foodId } = (req.body || {}) as Record<string, unknown>
  if (!animalId || !['feed', 'play', 'soothe'].includes(String(action))) {
    return res.status(400).json({ error: 'action 须为 feed / play / soothe' })
  }
  const db = await readDb()
  const animal = db.animals.find((a) => a.id === Number(animalId))
  if (!animal) return res.status(404).json({ error: '找不到这只动物' })
  const dev = deviceId ? getDevice(db, String(deviceId)) : null
  let feedEffect: 'main' | 'supplement' | 'wrong' | null = null
  let feedFood = ''
  if (action === 'feed') {
    if (!dev) return res.status(400).json({ error: '喂食需要 deviceId' })
    const food = String(foodId || 'apple')
    if (!FOOD_LABEL[food]) return res.status(400).json({ error: '未知的食物' })
    if ((dev.inventory[food] || 0) < 1) return res.status(409).json({ error: `${FOOD_LABEL[food]}不够啦，先去采集` })
    dev.inventory[food] -= 1
    dev.feedCount += 1
    animal.feedCount += 1
    feedEffect = foodEffect(animal, food)
    feedFood = food
    const now = new Date()
    const current = satietyOf(animal)
    if (feedEffect === 'main') {
      animal.satiety = 100
    } else if (feedEffect === 'supplement') {
      animal.satiety = Math.min(100, current + 25)
    } else {
      animal.satiety = Math.min(100, current + 5)
    }
    animal.satietyUpdatedAt = now.toISOString()
    animal.lastFedAt = now.toISOString()
    // Daily "feed" task only counts feeding the right main food.
    if (feedEffect === 'main') dev.tasks.feed += 1
  } else if (action === 'play') {
    if (dev) { dev.playCount += 1; dev.tasks.play += 1 }
    animal.playCount += 1
  } else if (action === 'soothe' && dev) {
    dev.sootheCount += 1
  }
  const before = animal.level
  let affectionGain = AFFECTION[String(action)]
  let pts = POINTS[String(action)]
  if (action === 'feed' && feedEffect === 'supplement') { affectionGain = 5; pts = 3 }
  if (action === 'feed' && feedEffect === 'wrong') { affectionGain = 2; pts = 2 }
  animal.affection += affectionGain
  animal.level = levelFor(animal.affection)
  const leveledUp = animal.level > before
  if (dev && pts > 0) {
    dev.keeperPoints += pts
    if (typeof nickname === 'string' && nickname) {
      const week = weekKey()
      const row = db.keeperBoard.find((k) => k.nickname === nickname && k.week === week)
      if (row) row.points += pts
      else db.keeperBoard.push({ nickname, points: pts, week })
    }
  }
  await writeDb(db)
  return res.status(200).json({
    animal: publicAnimal(animal, deviceId ? String(deviceId) : undefined),
    inventory: dev ? dev.inventory : undefined,
    apples: dev ? dev.inventory.apple || 0 : undefined,
    leveledUp,
    feedEffect,
    feedFood,
  })
}
