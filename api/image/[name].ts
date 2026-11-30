// GET /api/image/:name — serves locally stored animal PNGs (local-dev fallback only).
// On Vercel, images live in Blob and are served from Blob URLs directly.
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { promises as fs } from 'fs'
import path from 'path'

export default async function handler(req: VercelRequest, res: VercelResponse) {
  const name = String(req.query.name || '').replace(/[^a-zA-Z0-9._-]/g, '')
  if (!name) return res.status(400).json({ error: 'bad name' })
  try {
    const buf = await fs.readFile(path.join(process.cwd(), 'data', 'images', name))
    res.setHeader('Content-Type', 'image/png')
    return res.status(200).send(buf)
  } catch {
    return res.status(404).json({ error: 'not found' })
  }
}
