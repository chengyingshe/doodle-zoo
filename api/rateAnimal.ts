// POST /api/rateAnimal { animalId, stars, deviceId, nickname? }
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, getDevice, publicAnimal, levelFor, weekKey } from './_lib.js'

function addKeeper(db: ReturnType<typeof readDb> extends Promise<infer T> ? T : never, nickname: string, points: number) {
  const week = weekKey()
  const row = db.keeperBoard.find((k) => k.nickname === nickname && k.week === week)
  if (row) row.points += points
  else db.keeperBoard.push({ nickname, points, week })
}

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { animalId, stars, deviceId, nickname } = (req.body || {}) as Record<string, unknown>
  const n = Number(stars)
  if (!animalId || !deviceId || !Number.isInteger(n) || n < 1 || n > 5) {
    return res.status(400).json({ error: 'stars 须为 1-5 的整数，且需 deviceId' })
  }
  const db = await readDb()
  const animal = db.animals.find((a) => a.id === Number(animalId))
  if (!animal) return res.status(404).json({ error: '找不到这只动物' })
  if (animal.deviceId && animal.deviceId === deviceId) {
    return res.status(403).json({ error: '不能给自己的动物打分' })
  }
  if (animal.ratings[String(deviceId)]) {
    return res.status(409).json({ error: '每只动物每台设备只能打一次分' })
  }
  animal.ratings[String(deviceId)] = n
  const vals = Object.values(animal.ratings)
  animal.ratingCount = vals.length
  animal.ratingAvg = Math.round((vals.reduce((s, v) => s + v, 0) / vals.length) * 10) / 10
  animal.affection += 2
  animal.level = levelFor(animal.affection)
  const dev = getDevice(db, String(deviceId))
  dev.rateCount += 1
  if (n === 5) dev.fiveStarCount += 1
  dev.tasks.rate += 1
  dev.keeperPoints += 3
  if (typeof nickname === 'string' && nickname) addKeeper(db, nickname.slice(0, 20), 3)
  await writeDb(db)
  return res.status(200).json({ animal: publicAnimal(animal, String(deviceId)) })
}
