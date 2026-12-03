// Deployed containers only. No build, deploy, birth, release, or asset mutation.
// node scripts/test-thumbs.mjs [/home/ubuntu/zoo-thumbs]
// CHROME=/path/to/chrome THUMBS_UPSTREAM=minio|backend|frontend (default minio)
// /api/* always goes to backend. THUMBS_UPSTREAM changes /img/.../thumbs/* only;
// use backend if production now serves that path via the backend image proxy.
import { chromium } from 'playwright-core'
import { execFileSync } from 'node:child_process'
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'

const prefix = path.resolve(process.argv[2] || '/home/ubuntu/zoo-thumbs')
const limit = 3_000_000
const expectedNodes = Number(process.env.EXPECTED_NODES || 21)
if (!Number.isInteger(expectedNodes) || expectedNodes < 1) throw new Error('EXPECTED_NODES must be a positive integer')
const thumbService = process.env.THUMBS_UPSTREAM || 'minio'
if (!['minio', 'backend', 'frontend'].includes(thumbService)) throw new Error('Invalid THUMBS_UPSTREAM')
const ip = service => {
  const info = JSON.parse(execFileSync('docker', ['inspect', `zoo-prod-${service}-1`]))[0]
  return info.NetworkSettings.Networks['zoo-prod-net'].IPAddress
}
const hosts = Object.fromEntries(['frontend', 'backend', 'minio'].map(s => [s, ip(s)]))
const isThumb = url => /\/thumbs\//.test(new URL(url).pathname)
const isOriginalFrame = url => {
  const p = decodeURIComponent(new URL(url).pathname)
  return /\/frames\/.*\.png$/i.test(p) && !/\/thumbs\//.test(p)
}
const report = { startedAt: new Date().toISOString(), limit, transport: { hosts, thumbService }, measurements: [], regression: {}, comparisons: [], checks: [], failures: [] }
fs.mkdirSync(path.dirname(prefix), { recursive: true })
const save = () => fs.writeFileSync(`${prefix}-results.json`, JSON.stringify(report, null, 2))
function check(name, passed, detail) {
  report.checks.push({ name, passed: !!passed, detail })
  if (!passed) report.failures.push(name)
}
const server = http.createServer((req, res) => {
  const service = req.url.startsWith('/api/') ? 'backend'
    : req.url.startsWith('/img/') ? (req.url.includes('/thumbs/') ? thumbService : 'minio') : 'frontend'
  const upstream = http.request({ hostname: hosts[service], port: service === 'backend' ? 8000 : service === 'minio' ? 9000 : 80,
    path: service === 'minio' ? req.url.slice(4) : req.url, method: req.method, headers: req.headers }, response => {
    res.writeHead(response.statusCode, response.headers)
    response.pipe(res)
  })
  upstream.on('error', error => { if (!res.headersSent) res.writeHead(502); res.end(String(error)) })
  req.pipe(upstream)
  res.on('close', () => upstream.destroy())
})
let browser
try {
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve) })
  const origin = `http://127.0.0.1:${server.address().port}`
  report.transport.origin = origin
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME || '/home/ubuntu/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome', args: ['--no-sandbox'] })
  const ready = async page => {
    await page.waitForFunction(() => performance.getEntriesByName('zoo:all-chunks').length > 0, null, { timeout: 90000 })
    // Keep the document visible and the animation loop running, including late poses.
    await page.evaluate(() => new Promise(resolve => {
      const start = performance.now()
      const tick = now => now - start >= 8000 ? resolve() : requestAnimationFrame(tick)
      requestAnimationFrame(tick)
    }))
  }
  for (const width of [390, 1440]) {
    // Each viewport gets an entirely new context. Warm is a real second navigation
    // in that same context; do not route requests (Playwright routing disables cache).
    const context = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 1000 }, deviceScaleFactor: 1, serviceWorkers: 'block' })
    await context.addInitScript(() => performance.setResourceTimingBufferSize(10000))
    const page = await context.newPage()
    const cdp = await context.newCDPSession(page)
    await cdp.send('Network.enable')
    await cdp.send('Network.clearBrowserCache')
    await cdp.send('Network.setCacheDisabled', { cacheDisabled: false })
    for (const mode of ['cold', 'warm']) {
      const requests = [], responses = [], errors = [], failed = []
      const onRequest = r => requests.push(r.url())
      const onResponse = r => responses.push({ url: r.url(), status: r.status(), cacheControl: r.headers()['cache-control'] || '', contentType: r.headers()['content-type'] || '' })
      const onError = e => errors.push(String(e))
      const onFailed = r => { if (!r.url().includes('/stream')) failed.push({ url: r.url(), error: r.failure()?.errorText }) }
      page.on('request', onRequest); page.on('response', onResponse); page.on('pageerror', onError); page.on('requestfailed', onFailed)
      await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded', timeout: 90000 })
      await ready(page)
      // Finish currently in-flight images, not SSE/polling; retain the entire 8s window.
      await page.waitForLoadState('load', { timeout: 30000 })
      const evidence = await page.evaluate(() => {
        const entries = [...performance.getEntriesByType('navigation'), ...performance.getEntriesByType('resource')]
        return {
          entries: entries.map(e => ({ url: e.name, type: e.entryType, initiatorType: e.initiatorType, transferSize: e.transferSize, encodedBodySize: e.encodedBodySize, decodedBodySize: e.decodedBodySize, startTime: e.startTime, responseEnd: e.responseEnd })),
          marks: performance.getEntriesByType('mark').filter(e => e.name.startsWith('zoo:')).map(e => ({ name: e.name, ms: e.startTime })),
          overflow: { viewport: innerWidth, document: document.documentElement.scrollWidth, body: document.body.scrollWidth },
          mapTransform: document.querySelector('.tile-world')?.style.transform,
        }
      })
      const total = evidence.entries.reduce((sum, e) => sum + e.transferSize, 0)
      const thumbs = evidence.entries.filter(e => isThumb(e.url))
      const result = { width, mode, totalTransferSize: total, top10: [...evidence.entries].sort((a, b) => b.transferSize - a.transferSize).slice(0, 10), ...evidence, thumbs, requests, responses, errors, failed }
      report.measurements.push(result)
      const label = `${width}/${mode}`
      check(`${label}: navigation + resources <= 3MB`, total <= limit, total)
      check(`${label}: navigation timing present`, evidence.entries.some(e => e.type === 'navigation'))
      check(`${label}: derived thumbnails observed`, thumbs.length > 0, thumbs.length)
      check(`${label}: no original frame PNG requests`, !requests.some(isOriginalFrame), requests.filter(isOriginalFrame))
      check(`${label}: no horizontal overflow`, evidence.overflow.document <= width && evidence.overflow.body <= width, evidence.overflow)
      check(`${label}: no JS/image/network errors`, !errors.length && !failed.length && !responses.some(r => r.status >= 400), { errors, failed, httpErrors: responses.filter(r => r.status >= 400) })
      check(`${label}: same-origin image timing`, !requests.some(url => new URL(url).origin !== origin), requests.filter(url => new URL(url).origin !== origin))
      if (mode === 'warm') check(`${label}: every requested derived thumbnail transferSize=0`, thumbs.length > 0 && thumbs.every(e => e.transferSize === 0), thumbs)
      const thumbResponses = responses.filter(r => isThumb(r.url))
      check(`${label}: immutable thumbnail cache headers`, thumbResponses.length > 0 && thumbResponses.every(r => /public/i.test(r.cacheControl) && /max-age=31536000/.test(r.cacheControl) && /immutable/i.test(r.cacheControl)), thumbResponses)
      await page.screenshot({ path: `${prefix}-${width}-${mode}.png`, fullPage: true })
      check(`${label}: actual map 3x`, /scale\(3\)/.test(evidence.mapTransform || ''), evidence.mapTransform)
      // Animated animals/layout can prevent locator stability; page clipping captures
      // the current real map without waiting for the animation to stop.
      await page.locator('.zoo-map-viewport').scrollIntoViewIfNeeded()
      const mapBox = await page.locator('.zoo-map-viewport').boundingBox()
      await page.screenshot({ path: `${prefix}-${width}-${mode}-map-3x.png`, clip: mapBox })
      page.off('request', onRequest); page.off('response', onResponse); page.off('pageerror', onError); page.off('requestfailed', onFailed)
      save()
      if (mode === 'cold') {
        // Pose selection is live: warm all frame variants outside the cold sample,
        // otherwise a newly selected pose is a first download, not a cache miss.
        result.warmup = await page.evaluate(async () => {
          const { animals } = await (await fetch('/api/listAnimals')).json()
          const urls = [...new Set(animals.flatMap(a => Object.values(a.frameThumbs || {})))]
          await Promise.all(urls.map(url => new Promise(resolve => {
            const image = new Image(); image.onload = image.onerror = resolve; image.src = url
          })))
          return { frameVariants: urls.length, excludedFromColdMeasurement: true }
        })
        save()
      }
    }
    await context.close()
  }

  // Independent regression context: interactions and original comparison images
  // must never contaminate the cold/warm transfer or original-frame request checks.
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 })
  const page = await context.newPage()
  const reg = report.regression
  reg.requests = []; reg.errors = []
  page.on('request', r => reg.requests.push(r.url()))
  page.on('pageerror', e => reg.errors.push(String(e)))
  await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded' })
  await ready(page)
  const deviceId = await page.evaluate(() => localStorage.getItem('doodle-zoo-device'))
  if (!deviceId) throw new Error('Frontend did not initialize device ID')
  const api = async (name, url, body) => {
    const response = body === undefined ? await context.request.get(`${origin}${url}`) : await context.request.post(`${origin}${url}`, { data: body })
    const text = await response.text()
    let data; try { data = JSON.parse(text) } catch { data = text }
    reg[name] = { status: response.status(), data }
    check(`${name}: HTTP 200`, response.status() === 200, response.status())
    save()
    if (response.status() !== 200) throw new Error(`${name}: HTTP ${response.status()}`)
    return data
  }
  const state = await api('state', `/api/state?deviceId=${encodeURIComponent(deviceId)}`)
  const graph = await api('graph', '/api/world/graph')
  check(`graph: ${expectedNodes} API nodes`, graph.nodes?.length === expectedNodes, graph.nodes?.length)
  const animals = (await api('listAnimals', `/api/listAnimals?deviceId=${encodeURIComponent(deviceId)}`)).animals
  const source = Object.entries(state.sources || {}).find(([, value]) => value.stock > 0)
  if (!source) throw new Error('No stocked source for real collect/feed regression')
  const collected = await api('collect', '/api/collectFood', { deviceId, sourceId: source[0] })
  // Match the real UI panel and feed endpoint; this consumes one collected food.
  const panelResponse = page.waitForResponse(r => /\/api\/animals\/\d+\/panel/.test(r.url()))
  await page.locator('.tile-animal-overlay button').first().dispatchEvent('click')
  const panel = await panelResponse
  reg.panel = { status: panel.status(), data: await panel.json() }
  check('panel: HTTP 200', panel.status() === 200)
  await page.locator('.animal-panel .inventory-feed').waitFor()
  await page.screenshot({ path: `${prefix}-panel-390.png`, fullPage: true })
  const animalId = reg.panel.data.animal.id
  await api('feed', '/api/interactAnimal', { animalId, action: 'feed', deviceId, nickname: '访客', foodId: collected.food })
  await page.goto(`${origin}/graph`, { waitUntil: 'domcontentloaded' })
  await page.waitForFunction(() => document.querySelectorAll('.graph-node').length > 0)
  reg.graphRenderedNodes = await page.locator('.graph-node').count()
  check(`graph: ${expectedNodes} rendered nodes`, reg.graphRenderedNodes === expectedNodes, reg.graphRenderedNodes)
  reg.graphOverflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  check('graph: no horizontal overflow at 390', !reg.graphOverflow)
  await page.screenshot({ path: `${prefix}-graph-390.png`, fullPage: true })
  check('regression: no original frame PNG requests', !reg.requests.some(isOriginalFrame), reg.requests.filter(isOriginalFrame))
  check('regression: no JS errors', !reg.errors.length, reg.errors)
  save()

  // Real API walk1 URLs, never invented filenames. Each pair uses identical CSS
  // boxes at 160px (map-sized) and 256px; original assets are GET-only.
  const samples = animals.filter(a => a.frames?.walk1 && a.frameThumbs?.walk1 && a.frames.walk1 !== a.frameThumbs.walk1).slice(0, 3)
  check('visual comparison: three real walk1 derivatives', samples.length === 3, samples.map(a => a.id))
  const comparison = await context.newPage()
  await comparison.setViewportSize({ width: 1000, height: 820 })
  for (const animal of samples) {
    const original = new URL(animal.frames.walk1, origin)
    const derived = new URL(animal.frameThumbs.walk1, origin)
    // Only local proxy requests, even if API exposes absolute public URLs.
    original.host = new URL(origin).host; original.protocol = 'http:'
    derived.host = new URL(origin).host; derived.protocol = 'http:'
    // Same-origin document avoids opaque-origin private-network image restrictions.
    await comparison.goto(`${origin}/index.html`, { waitUntil: 'domcontentloaded' })
    await comparison.evaluate(({ name, original, derived }) => {
      window.stop()
      document.body.replaceChildren()
      document.body.style.cssText = 'margin:0;padding:24px;background:#eef1e5;color:#111;font:18px sans-serif'
      const title = document.createElement('h2'); title.textContent = `${name} · walk1 · original PNG / 256 WebP`; document.body.append(title)
      for (const size of [160, 256]) {
        const row = document.createElement('div'); row.style.cssText = 'display:flex;gap:40px;margin:18px 0'
        for (const [label, url] of [['Original PNG', original], ['256 WebP', derived]]) {
          const box = document.createElement('div'), caption = document.createElement('p'), img = document.createElement('img')
          caption.textContent = `${label} — ${size}×${size} CSS px`
          img.src = url; img.style.cssText = `width:${size}px;height:${size}px;object-fit:contain;background:#cbd9be`
          box.append(caption, img); row.append(box)
        }
        document.body.append(row)
      }
    }, { name: animal.name, original: original.href, derived: derived.href })
    await comparison.waitForFunction(() => [...document.images].length === 4 && [...document.images].every(i => i.complete && i.naturalWidth > 0))
    const dimensions = await comparison.evaluate(() => [...document.images].map(i => ({ url: i.src, width: i.naturalWidth, height: i.naturalHeight, displayWidth: i.clientWidth, displayHeight: i.clientHeight })))
    check(`animal ${animal.id}: derivative <=256px`, dimensions.filter(d => d.url === derived.href).every(d => Math.max(d.width, d.height) <= 256), dimensions)
    const screenshot = `${prefix}-walk1-${animal.id}-comparison.png`
    await comparison.screenshot({ path: screenshot, fullPage: true })
    report.comparisons.push({ animalId: animal.id, name: animal.name, original: animal.frames.walk1, derived: animal.frameThumbs.walk1, dimensions, screenshot })
    save()
  }
  await context.close()
} catch (error) {
  report.error = error.stack || String(error)
  report.failures.push(String(error))
} finally {
  report.finishedAt = new Date().toISOString()
  report.passed = report.failures.length === 0
  save()
  if (browser) await browser.close()
  server.closeAllConnections()
  await new Promise(resolve => server.close(resolve))
}
console.log(JSON.stringify({ passed: report.passed, measurements: report.measurements.map(({ width, mode, totalTransferSize, top10 }) => ({ width, mode, totalTransferSize, top10 })), failures: report.failures, output: `${prefix}-results.json` }, null, 2))
if (!report.passed) process.exitCode = 1
