import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { cpSync, createReadStream, existsSync, statSync } from 'node:fs'
import { resolve } from 'node:path'

// Keep the existing public/ animals and tiles; mount generated assets alongside it.
function generatedWorldAssets(): Plugin {
  let outDir = ''
  const root = resolve('frontend/public')
  return {
    name: 'generated-world-assets',
    configResolved(config) { outDir = resolve(config.root, config.build.outDir) },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = (req.url || '').split('?')[0]
        if (!/^\/((?:world|atlases)-v[23](?:-expansion)?)\/[a-zA-Z0-9.-]+$/.test(path)) return next()
        const file = resolve(root, '.' + path)
        if (!existsSync(file) || !statSync(file).isFile()) { res.statusCode = 404; res.end(); return }
        res.setHeader('Content-Type', file.endsWith('.json') ? 'application/json' : file.endsWith('.webp') ? 'image/webp' : 'image/png')
        res.setHeader('Cache-Control', 'no-cache')
        createReadStream(file).pipe(res)
      })
    },
    closeBundle() {
      for (const directory of ['world-v2', 'atlases-v2', 'world-v3', 'atlases-v3', 'world-v3-expansion', 'atlases-v3-expansion']) {
        cpSync(resolve(root, directory), resolve(outDir, directory), { recursive: true })
      }
    },
  }
}

export default defineConfig({
  plugins: [react(), generatedWorldAssets()],
  server: { proxy: { '/api': 'http://localhost:3001' } },
})
