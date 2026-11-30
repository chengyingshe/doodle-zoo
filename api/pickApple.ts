// POST /api/pickApple { deviceId, treeId: "forest"|"grassland"|"rainforest" }
// Legacy wrapper: the apple tree is now one food source among many.
// Kept so old clients keep working; new clients should use /api/collectFood.
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, getDevice, refreshSources } from './_lib.js'

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { deviceId, treeId } = (req.body || {}) as Record<string, unknown>
  if (!deviceId || !['forest', 'grassland', 'rainforest'].includes(String(treeId))) {
    return res.status(400).json({ error: '需要 deviceId 和合法的 treeId' })
  }
  const db = await readDb()
  refreshSources(db)
  const stock = db.sources['apple-tree']
  if (!stock || stock.stock < 1) return res.status(409).json({ error: '这棵树上的苹果摘完啦，等一会儿再长出来' })
  stock.stock -= 1
  stock.updatedAt = Date.now()
  const dev = getDevice(db, String(deviceId))
  dev.inventory.apple = (dev.inventory.apple || 0) + 1
  dev.pickCount += 1
  await writeDb(db)
  return res.status(200).json({ apples: dev.inventory.apple, inventory: dev.inventory, treeApples: stock.stock, trees: db.trees, sources: db.sources })
}
