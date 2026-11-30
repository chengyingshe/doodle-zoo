// Local dev API server: serves api/*.ts handlers on :3001 (vite proxies /api here).
// Run: npm run dev:api   (in another terminal: npm run dev)
import http from 'http'
import { readFile } from 'fs/promises'

const routes: Record<string, string> = {
  '/api/collectFood': '../api/collectFood.ts',
  '/api/reviewDrawing': '../api/reviewDrawing.ts',
  '/api/admitAnimal': '../api/admitAnimal.ts',
  '/api/listAnimals': '../api/listAnimals.ts',
  '/api/rateAnimal': '../api/rateAnimal.ts',
  '/api/interactAnimal': '../api/interactAnimal.ts',
  '/api/addKeeperPoints': '../api/addKeeperPoints.ts',
  '/api/state': '../api/state.ts',
  '/api/pickApple': '../api/pickApple.ts',
}

const handlers = new Map<string, (req: any, res: any) => Promise<void>>()
async function getHandler(pathname: string) {
  if (handlers.has(pathname)) return handlers.get(pathname)!
  const mod = await import(routes[pathname])
  handlers.set(pathname, mod.default)
  return mod.default
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || '/', 'http://localhost:3001')
  try {
    if (url.pathname.startsWith('/api/image/')) {
      const name = url.pathname.replace('/api/image/', '')
      const mod = await import('../api/image/[name].ts')
      const chunks: Buffer[] = []
      for await (const c of req) chunks.push(c as Buffer)
      const mockReq: any = { query: { name }, method: req.method, body: {} }
      const mockRes: any = {
        status(c: number) { res.statusCode = c; return mockRes },
        json(o: unknown) { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(o)) },
        send(b: Buffer) { res.end(b) },
        setHeader: (k: string, v: string) => res.setHeader(k, v),
      }
      await mod.default(mockReq, mockRes)
      return
    }
    const handler = routes[url.pathname] ? await getHandler(url.pathname) : null
    if (!handler) { res.statusCode = 404; res.end(JSON.stringify({ error: 'not found' })); return }
    const chunks: Buffer[] = []
    for await (const c of req) chunks.push(c as Buffer)
    let body: unknown = {}
    if (chunks.length) { try { body = JSON.parse(Buffer.concat(chunks).toString()) } catch { body = {} } }
    const mockReq: any = {
      method: req.method,
      query: Object.fromEntries(url.searchParams.entries()),
      body,
    }
    const mockRes: any = {
      status(c: number) { res.statusCode = c; return mockRes },
      json(o: unknown) { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(o)) },
      send(b: Buffer | string) { res.end(b) },
      setHeader: (k: string, v: string) => res.setHeader(k, v),
    }
    await handler(mockReq, mockRes)
  } catch (e) {
    console.error(e)
    res.statusCode = 500
    res.setHeader('Content-Type', 'application/json')
    res.end(JSON.stringify({ error: String(e) }))
  }
})

server.listen(3001, () => console.log('local api on http://localhost:3001'))
void readFile
