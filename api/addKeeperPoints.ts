// POST /api/addKeeperPoints { nickname, points }
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, weekKey } from './_lib.js'

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { nickname, points } = (req.body || {}) as Record<string, unknown>
  const n = Number(points)
  if (!nickname || !Number.isFinite(n) || n <= 0) {
    return res.status(400).json({ error: '需要 nickname 和正数 points' })
  }
  const db = await readDb()
  const week = weekKey()
  const name = String(nickname).slice(0, 20)
  const row = db.keeperBoard.find((k) => k.nickname === name && k.week === week)
  if (row) row.points += n
  else db.keeperBoard.push({ nickname: name, points: n, week })
  await writeDb(db)
  return res.status(200).json({ nickname: name, points: row ? row.points : n, week })
}
