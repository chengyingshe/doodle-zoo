// Real deployed containers over loopback; no public-network/TLS latency.
// Run: node scripts/test-loading.mjs [output-prefix]
import { chromium } from 'playwright-core'
import { execFileSync } from 'node:child_process'
import http from 'node:http'
import fs from 'node:fs'
const prefix=process.argv[2]||'/home/ubuntu/zoo-loading'
const ip=service=>JSON.parse(execFileSync('docker',['inspect',`zoo-prod-${service}-1`]))[0].NetworkSettings.Networks['zoo-prod-net'].IPAddress
const hosts={frontend:ip('frontend'),backend:ip('backend'),minio:ip('minio')}
const server=http.createServer((req,res)=>{
 const service=req.url.startsWith('/api/')?'backend':req.url.startsWith('/img/')?'minio':'frontend'
 const upstream=http.request({hostname:hosts[service],port:service==='backend'?8000:service==='minio'?9000:80,path:service==='minio'?req.url.slice(4):req.url,method:req.method,headers:req.headers},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res)})
 upstream.on('error',e=>{res.writeHead(502);res.end(String(e))});req.pipe(upstream);res.on('close',()=>upstream.destroy())
})
await new Promise(r=>server.listen(18765,'127.0.0.1',r))
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME||'/home/ubuntu/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome',args:['--no-sandbox']})
const results=[]
try {
 for(const width of [390,1440]){
  const context=await browser.newContext({viewport:{width,height:width===390?844:1000},deviceScaleFactor:1})
  const page=await context.newPage(),errors=[]
  page.on('pageerror',e=>errors.push(String(e)))
  const cdp=await context.newCDPSession(page);await cdp.send('Network.enable');await cdp.send('Network.clearBrowserCache')
  for(const mode of ['cold','warm']){
   const network=[];const byId=new Map()
   const response=e=>{const item={url:e.response.url,status:e.response.status,cache:!!(e.response.fromDiskCache||e.response.fromPrefetchCache),bytes:0};byId.set(e.requestId,item);network.push(item)}
   const finish=e=>{if(byId.has(e.requestId))byId.get(e.requestId).bytes=e.encodedDataLength}
   cdp.on('Network.responseReceived',response);cdp.on('Network.loadingFinished',finish)
   await page.goto('http://127.0.0.1:18765/',{waitUntil:'domcontentloaded'})
   await page.waitForFunction(()=>performance.getEntriesByName('zoo:all-chunks').length>0,null,{timeout:90000})
   await page.waitForTimeout(200)
   const evidence=await page.evaluate(()=>({marks:performance.getEntriesByType('mark').filter(e=>e.name.startsWith('zoo:')).map(e=>({name:e.name,ms:e.startTime})),resources:performance.getEntriesByType('resource').map(e=>({url:new URL(e.name).pathname,start:e.startTime,end:e.responseEnd,transfer:e.transferSize,encoded:e.encodedBodySize})),metrics:window.__zooStreaming,overflow:document.documentElement.scrollWidth>innerWidth}))
   await page.screenshot({path:`${prefix}-${width}-${mode}.png`})
   results.push({width,mode,...evidence,network,errors:[...errors]})
   cdp.off('Network.responseReceived',response);cdp.off('Network.loadingFinished',finish)
  }
  await context.close()
 }
 fs.writeFileSync(`${prefix}-timings.json`,JSON.stringify(results,null,2))
 // Slow chunk delivery makes preemption of idle work observable.
 const panContext=await browser.newContext({viewport:{width:1440,height:1000}})
 const panPage=await panContext.newPage()
 await panPage.route('**/chunk-*.json',async route=>{await new Promise(r=>setTimeout(r,180));try{await route.continue()}catch{}})
 await panPage.goto('http://127.0.0.1:18765/')
 await panPage.waitForFunction(()=>performance.getEntriesByName('zoo:viewport-textured').length>0)
 const panBefore=await panPage.evaluate(()=>JSON.parse(JSON.stringify(window.__zooStreaming)))
 await panPage.locator('canvas[aria-label="世界小地图"]').click({position:{x:165,y:105}})
 await panPage.waitForTimeout(1500)
 const panAfter=await panPage.evaluate(()=>JSON.parse(JSON.stringify(window.__zooStreaming)))
 const demanded=panAfter.requests.slice(panBefore.requests.length).filter(r=>r.priority==='visible'&&!panBefore.loadedIds.includes(r.id))
 fs.writeFileSync(`${prefix}-pan.json`,JSON.stringify({before:panBefore,after:panAfter,demanded,passed:demanded.length>0},null,2))
 await panContext.close()
 // Independent interaction / debug / fallback run (not part of timing samples).
 const context=await browser.newContext({viewport:{width:390,height:844}})
 const page=await context.newPage(),regression={errors:[],fallback:[],collect:null,panel:null}
 page.on('pageerror',e=>regression.errors.push(String(e)))
 await page.route('**/*.webp',route=>route.abort())
 page.on('response',r=>{if(/atlas.*\.png|\/(ground|objects?)\.png/.test(r.url()))regression.fallback.push({url:r.url(),status:r.status()})})
 await page.goto('http://127.0.0.1:18765/?debug=map')
 await page.waitForFunction(()=>performance.getEntriesByName('zoo:all-chunks').length>0,null,{timeout:90000})
 await page.locator('.map-controls button').last().click()
 const mini=page.locator('canvas[aria-label="世界小地图"]');await mini.click({position:{x:140,y:80}})
 await page.getByRole('button',{name:'＋',exact:true}).click()
 const before=await page.locator('.tile-world').getAttribute('style')
 await mini.click({position:{x:30,y:30}})
 regression.minimapChanged=before!==await page.locator('.tile-world').getAttribute('style')
 await page.locator('.map-controls button').last().click()
 const collected=page.waitForResponse(r=>r.url().includes('/api/collectFood'))
 await page.locator('.tile-source-badge').first().click({force:true})
 regression.collect=(await collected).status()
 const panel=page.waitForResponse(r=>/\/api\/animals\/\d+\/panel/.test(r.url()))
 // Animals move between pointer-down/up; dispatch to the actual button to avoid
 // a coordinate race with the continually repositioned overlay.
 await page.locator('.tile-animal-overlay button').first().dispatchEvent('click')
 regression.panel=(await panel).status()
 await page.screenshot({path:`${prefix}-regression.png`})
 await context.close()
 regression.fallback=regression.fallback.filter(r=>r.status===200)
 // Observe a failed chunk, real incomplete progress, then the user retry path.
 const retryContext=await browser.newContext({viewport:{width:390,height:844}})
 const retryPage=await retryContext.newPage();let fail=true
 await retryPage.route('**/chunk-0-0.json',route=>fail?route.fulfill({status:503,body:'test temporary failure'}):route.continue())
 await retryPage.goto('http://127.0.0.1:18765/')
 await retryPage.getByRole('button',{name:'重试',exact:true}).waitFor()
 const failureText=await retryPage.locator('.map-stream-progress').textContent().catch(()=>retryPage.locator('.map-tile-loading').textContent())
 fail=false;await retryPage.getByRole('button',{name:'重试',exact:true}).click()
 await retryPage.waitForFunction(()=>performance.getEntriesByName('zoo:viewport-textured').length>0,null,{timeout:30000})
 regression.retry={passed:true,failureText}
 await retryContext.close()
 fs.writeFileSync(`${prefix}-regression.json`,JSON.stringify(regression,null,2))
 fs.writeFileSync(`${prefix}-timings.json`,JSON.stringify(results,null,2))
 const failures=[]
 for(const result of results){
  const mark=name=>result.marks.find(m=>m.name===name)?.ms??Infinity
  if(mark('zoo:palette')>=1000)failures.push(`${result.width}/${result.mode}: palette >=1s`)
  if(mark('zoo:viewport-textured')>=3000)failures.push(`${result.width}/${result.mode}: textures >=3s`)
  if(result.overflow||result.errors.length)failures.push(`${result.width}/${result.mode}: layout/JS error`)
  if(result.network.some(r=>/\/tiles\/|\/api\/world\/map/.test(r.url)))failures.push('legacy tile/map request')
  const atlas=result.network.filter(r=>/\/atlases-v2\/.*\.webp/.test(r.url))
  if(atlas.length!==2)failures.push(`expected 2 WebP sheets, got ${atlas.length}`)
 }
 if(regression.fallback.length!==2)failures.push(`expected 2 PNG fallback sheets, got ${regression.fallback.length}`)
 if(results.some(r=>r.metrics.cacheSize>12)||panAfter.cacheSize>12)failures.push('LRU canvas limit exceeded')
 if(!demanded.length)failures.push('pan did not prioritize missing visible chunks')
 if(regression.collect!==200||regression.panel!==200||!regression.minimapChanged||regression.errors.length)failures.push('interaction regression failed')
 fs.writeFileSync(`${prefix}-checks.json`,JSON.stringify({passed:!failures.length,failures},null,2))
 if(failures.length)process.exitCode=1
 console.log(JSON.stringify(results.map(({width,mode,marks,overflow,errors,network})=>({width,mode,marks,overflow,errors,requests:network.length,bytes:network.reduce((s,r)=>s+r.bytes,0),tileRequests:network.filter(r=>/\/tiles\//.test(r.url)).length})),null,2))
} finally {await browser.close();server.close()}
