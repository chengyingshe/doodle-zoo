// GET /api/listAnimals?deviceId=...
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, publicAnimal, weekKey } from './_lib.js'

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'GET') return res.status(405).json({ error: 'Method not allowed' })
  const db = await readDb()
  const deviceId = typeof req.query.deviceId === 'string' ? req.query.deviceId : undefined
  const animals = db.animals.map((a) => publicAnimal(a, deviceId))
  const customSpecies = db.customSpecies || []
  const recentArtists = [...new Set(db.animals.slice(0, 20).map((a) => a.artistName))].slice(0, 8)
  const week = weekKey()
  const keeperBoard = db.keeperBoard
    .filter((k) => k.week === week)
    .sort((a, b) => b.points - a.points)
    .slice(0, 10)
    .map(({ nickname, points }) => ({ nickname, points }))
  const popular = animals
    .filter((a) => a.ratingCount >= 3 && a.ratingAvg !== null)
    .sort((a, b) => (b.ratingAvg || 0) - (a.ratingAvg || 0))
    .slice(0, 10)
  return res.status(200).json({ animals, customSpecies, recentArtists, keeperBoard, popular })
}
