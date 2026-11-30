// POST /api/collectFood { deviceId, sourceId } -> collect 1 unit of the source's food.
// Generic replacement for pickApple: every food source (apple tree, carrot patch,
// fish pond, feed station, ...) goes through here. Stock regrows +1/min, cap 5.
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, getDevice, refreshSources, FOOD_SOURCES, FOOD_LABEL } from './_lib.js'

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { deviceId, sourceId } = (req.body || {}) as Record<string, unknown>
  const src = FOOD_SOURCES.find((s) => s.id === String(sourceId))
  if (!deviceId || !src) {
    return res.status(400).json({ error: '需要 deviceId 和合法的 sourceId' })
  }
  const db = await readDb()
  refreshSources(db)
  const stock = db.sources[src.id]
  if (!stock || stock.stock < 1) return res.status(409).json({ error: `这里的${FOOD_LABEL[src.food]}采完啦，等一会儿再长出来` })
  stock.stock -= 1
  stock.updatedAt = Date.now()
  const dev = getDevice(db, String(deviceId))
  dev.inventory[src.food] = (dev.inventory[src.food] || 0) + 1
  dev.pickCount += 1
  await writeDb(db)
  return res.status(200).json({ inventory: dev.inventory, food: src.food, foodLabel: FOOD_LABEL[src.food], stock: stock.stock, sources: db.sources })
}
