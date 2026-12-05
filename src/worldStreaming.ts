// Static world data is shared by App's snapshot bootstrap and the map renderer.
export interface WorldObject { type:string;sprite:string;tiles:number[][];sourceId?:string|null;name:string;interactTiles:number[][] }
export interface Region { id:string;name:string;kind:'habitat'|'scenic'|'town';rect:number[];center:number[];labelAnchor?:number[] }
export interface Decor { type:string;x:number;y:number;region:string }
export interface ChunkIndex { id:string;cx:number;cy:number;x:number;y:number;width:number;height:number;url:string }
export interface Manifest { foodSources?:import('./data').FoodSourceDef[]; version:number;width:number;height:number;tileSize:number;chunkSize:number;terrainTypes?:string[];sectorTypes?:string[];arenaTypes?:string[];chunks:ChunkIndex[];palette:Record<string,string>;overview:string[][];overviewStep:number;regions:Region[];lamps:number[][];atlasIndex:string }
export interface Chunk { x:number;y:number;width:number;height:number;layers:{terrain:string[][];collision:number[][];sector:string[][];arena:string[][];object:string[][]};objects:Record<string,WorldObject>;decor:Decor[] }
export interface StreamWorld extends Manifest { layers:Chunk['layers'];objects:Record<string,WorldObject> }
interface AtlasSheet { webp:string;png:string;tiles:Record<string,{x:number;y:number;w:number;h:number}> }
interface AtlasIndex { ground:AtlasSheet;objects:AtlasSheet }
export interface StreamProgress { loaded:number;total:number;allLoaded:number;allTotal:number;atlases:number;error:string;stage:string }
export const initialProgress:StreamProgress={loaded:0,total:0,allLoaded:0,allTotal:0,atlases:0,error:'',stage:'世界索引'}
export const metrics={loadedIds:[] as string[],visibleIds:[] as string[],ringIds:[] as string[],requests:[] as {id:string;time:number;priority:string}[],cacheSize:0,cacheLimit:12,cacheBuilds:0,atlasCount:0,activeRequests:0,marks:{} as Record<string,number>}
declare global { interface Window { __zooStreaming:typeof metrics } }
window.__zooStreaming=metrics
export function mark(name:string){if(metrics.marks[name]!==undefined)return;performance.mark(name);metrics.marks[name]=performance.now()}
const asset=(path:string)=>path.startsWith('/')?path:`/world-v3/${path}`
async function json<T>(url:string,signal?:AbortSignal):Promise<T>{const r=await fetch(asset(url),{signal:signal??AbortSignal.timeout(15000)});if(!r.ok)throw new Error(`${r.status} ${url}`);return r.json()}
let manifestPromise:Promise<Manifest>|undefined
export function loadManifest(){return manifestPromise??=json<Manifest & {terrainPalette:Record<string,string>;terrainTypes:string[];preview:{cellSize:number;terrain:number[][]};atlas:string}>('/world-v3-expansion/manifest.json').then(raw=>({...raw,palette:raw.terrainPalette,overview:raw.preview.terrain.map(row=>row.map(i=>raw.terrainTypes[i])),overviewStep:raw.preview.cellSize,atlasIndex:raw.atlas})).catch(e=>{manifestPromise=undefined;throw e})}
function image(url:string,signal:AbortSignal){return new Promise<HTMLImageElement>((resolve,reject)=>{const img=new Image();const clean=()=>{clearTimeout(timer);signal.removeEventListener('abort',abort);img.onload=null;img.onerror=null};const abort=()=>{clean();img.src='';reject(new DOMException('Aborted','AbortError'))};const timer=setTimeout(()=>{clean();img.src='';reject(new Error(`图集超时 ${url}`))},15000);signal.addEventListener('abort',abort,{once:true});img.onload=()=>{clean();resolve(img)};img.onerror=()=>{clean();reject(new Error(`图集加载失败 ${url}`))};if(signal.aborted)abort();else img.src=asset(url)})}
export class WorldStream {
 world:StreamWorld
 chunks=new Map<string,Chunk>()
 visible:ChunkIndex[]=[]
 ring:ChunkIndex[]=[]
 private cache=new Map<string,{canvas:HTMLCanvasElement;key:string}>()
 private active=new Map<string,AbortController>()
 private failed=new Set<string>()
 private abort=new AbortController()
 private sheets:Partial<Record<'ground'|'objects',HTMLImageElement>>={}
 private atlas?:AtlasIndex
 private atlasLoading=false
 private snapshotReady=false
 private stopped=false
 private idleReady=false
 private idleTimer=0
 private idleHandle=0
 private error=''
 private viewKey=''
 private season=''
 private weather=''
 setClimate(season:string,weather:string){if(season!==this.season||weather!==this.weather){this.season=season;this.weather=weather;this.clearCache()}}
 private tint(ctx:CanvasRenderingContext2D,w:number,h:number){ctx.fillStyle=this.weather==='snow'?'#ffffff30':this.weather==='rain'?'#12203628':this.season==='autumn'?'#ee8c2524':this.season==='winter'?'#9ac8ff28':this.season==='summer'?'#ffc65b0d':'#78d66b0d';ctx.fillRect(0,0,w,h)}
 constructor(public manifest:Manifest,private notify:(p:StreamProgress)=>void){
  const grid=<T,>(value:T)=>Array.from({length:manifest.height},()=>Array<T>(manifest.width).fill(value))
  this.world={...manifest,layers:{terrain:grid(''),collision:grid(0),sector:grid(''),arena:grid(''),object:grid('')},objects:{}}
 }
 start(snapshot:()=>Promise<unknown>){this.notifyProgress();void snapshot().then(()=>{if(this.stopped)return;this.snapshotReady=true;this.notifyProgress();this.pump()}).catch(e=>{if(!this.stopped){this.error=`动物快照加载失败：${String(e)}`;this.notifyProgress()}})}
 retry(snapshot:()=>Promise<unknown>){this.error='';this.failed.clear();if(!this.snapshotReady)this.start(snapshot);else this.pump();this.notifyProgress()}
 setViewport(minX:number,minY:number,maxX:number,maxY:number){
  const size=this.manifest.chunkSize,x0=Math.max(0,Math.floor(minX/size)),y0=Math.max(0,Math.floor(minY/size)),x1=Math.min(Math.ceil(this.world.width/size)-1,Math.floor((maxX-.001)/size)),y1=Math.min(Math.ceil(this.world.height/size)-1,Math.floor((maxY-.001)/size)),key=[x0,y0,x1,y1].join(',')
  if(key===this.viewKey)return;this.viewKey=key
  this.visible=this.manifest.chunks.filter(c=>c.cx>=x0&&c.cx<=x1&&c.cy>=y0&&c.cy<=y1)
  this.ring=this.manifest.chunks.filter(c=>c.cx>=x0-1&&c.cx<=x1+1&&c.cy>=y0-1&&c.cy<=y1+1)
  metrics.visibleIds=this.visible.map(c=>c.id);metrics.ringIds=this.ring.map(c=>c.id)
  // A pan preempts background transfers rather than waiting behind them.
  if(this.visible.some(c=>!this.chunks.has(c.id)))for(const [id,controller] of this.active)if(!metrics.visibleIds.includes(id))controller.abort()
  this.notifyProgress();this.pump()
 }
 private notifyProgress(){if(this.stopped)return;metrics.loadedIds=[...this.chunks.keys()];metrics.activeRequests=this.active.size;metrics.atlasCount=Object.keys(this.sheets).length;this.notify({loaded:this.ring.filter(c=>this.chunks.has(c.id)).length,total:this.ring.length,allLoaded:this.chunks.size,allTotal:this.manifest.chunks.length,atlases:metrics.atlasCount,error:this.error,stage:!this.snapshotReady?'动物快照':metrics.atlasCount<2?'视口与图集':'周边地形'})}
 private pump(){
  if(this.stopped||!this.snapshotReady||!this.visible.length)return
  if(this.chunks.size===this.manifest.chunks.length){mark('zoo:all-chunks');if(Object.keys(this.sheets).length===2)return}
  const missing=this.visible.filter(c=>!this.chunks.has(c.id))
  if(!missing.length&&!this.atlasLoading&&Object.keys(this.sheets).length<2&&!this.failed.has('atlas'))void this.loadAtlases()
  let queue=missing,priority='visible'
  if(!missing.length&&Object.keys(this.sheets).length===2){queue=this.ring.filter(c=>!this.chunks.has(c.id));priority='ring';if(!queue.length){priority='idle';if(!this.idleReady){if(!this.idleTimer)this.idleTimer=window.setTimeout(()=>{this.idleTimer=0;const resume=()=>{this.idleHandle=0;if(this.stopped)return;this.idleReady=true;this.pump()};if('requestIdleCallback' in window)this.idleHandle=window.requestIdleCallback(resume,{timeout:1000});else resume()},250);return}queue=this.manifest.chunks.filter(c=>!this.chunks.has(c.id))}}
  const limit=priority==='idle'?1:3
  for(const item of queue){if(this.active.size>=limit)break;if(this.active.has(item.id)||this.failed.has(item.id))continue;this.loadChunk(item,priority)}
  if(this.chunks.size===this.manifest.chunks.length)mark('zoo:all-chunks')
 }
 private loadChunk(item:ChunkIndex,priority:string){
  const controller=new AbortController();this.active.set(item.id,controller);metrics.requests.push({id:item.id,time:performance.now(),priority});this.notifyProgress()
  const timer=setTimeout(()=>controller.abort('timeout'),15000)
  void json<Chunk>(item.url,controller.signal).then(chunk=>{if(this.stopped)return;for(const layer of ['terrain','sector','arena'] as const){const types=this.manifest[`${layer}Types`];chunk.layers[layer]=chunk.layers[layer].map(row=>row.map(value=>typeof value==='number'?types?.[value]??'':value))}this.chunks.set(item.id,chunk);for(const layer of ['terrain','collision','sector','arena','object'] as const)for(let y=0;y<chunk.height;y++)for(let x=0;x<chunk.width;x++)(this.world.layers[layer][chunk.y+y] as (string|number)[])[chunk.x+x]=chunk.layers[layer][y][x];Object.assign(this.world.objects,chunk.objects)}).catch(e=>{if(this.stopped)return;if(!controller.signal.aborted||controller.signal.reason==='timeout'){this.failed.add(item.id);this.error=`地图分块加载失败：${item.id}（${String(e)}）`}}).finally(()=>{clearTimeout(timer);this.active.delete(item.id);if(priority==='idle')this.idleReady=false;if(!this.stopped){this.notifyProgress();this.pump()}})
 }
 private async loadAtlases(){this.atlasLoading=true;try{if(!this.atlas){const raw=await json<{atlases:Record<string,{webp:string;png:string}>;tiles:Record<string,Record<string,{x:number;y:number;width:number;height:number}>>}>(this.manifest.atlasIndex,this.abort.signal);const sheet=(kind:string):AtlasSheet=>({...raw.atlases[kind],tiles:Object.fromEntries(Object.entries(raw.tiles[kind]).map(([name,r])=>[name,{x:r.x,y:r.y,w:r.width,h:r.height}]))});this.atlas={ground:sheet('ground'),objects:sheet('objects')}};await Promise.all((['ground','objects'] as const).map(async kind=>{if(this.sheets[kind])return;const sheet=this.atlas![kind];try{this.sheets[kind]=await image(sheet.webp,this.abort.signal)}catch(e){if(this.abort.signal.aborted)throw e;this.sheets[kind]=await image(sheet.png,this.abort.signal)}this.clearCache();this.notifyProgress()}))}catch(e){if(!this.stopped){this.failed.add('atlas');this.error=`图集加载失败：${String(e)}`}}finally{this.atlasLoading=false;if(!this.stopped){this.notifyProgress();this.pump()}}}
 color(x:number,y:number){const t=this.world.layers.terrain[y]?.[x]||this.manifest.overview[Math.floor(y/this.manifest.overviewStep)]?.[Math.floor(x/this.manifest.overviewStep)];return this.manifest.palette[t]||'#568453'}
 drawSprite(c:CanvasRenderingContext2D,kind:'ground'|'objects',name:string,x:number,y:number,w:number,h:number){const sheet=this.sheets[kind],rect=this.atlas?.[kind].tiles[name];if(!sheet||!rect)return false;c.drawImage(sheet,rect.x,rect.y,rect.w,rect.h,x,y,w,h);return true}
 drawGround(c:CanvasRenderingContext2D,sx:number,sy:number,scale:number){
  const px=scale<1.7?8:scale<3.5?16:24
  for(const index of this.visible){const chunk=this.chunks.get(index.id),key=`${this.season}:${this.weather}:${px}:${!!this.sheets.ground}:${!!chunk}`,old=this.cache.get(index.id);let off=old?.key===key?old.canvas:undefined
   // At overview zoom more than twelve chunks can be visible. Draw overflow
   // directly rather than thrashing every cached canvas on every animation frame.
   if(this.visible.indexOf(index)>=12){for(let y=0;y<index.height;y++)for(let x=0;x<index.width;x++){const dx=(index.x+x)*sx,dy=(index.y+y)*sy;c.fillStyle=this.color(index.x+x,index.y+y);c.fillRect(dx,dy,sx+.1,sy+.1);if(chunk)this.drawSprite(c,'ground',chunk.layers.terrain[y][x],dx,dy,sx,sy)}continue}
   if(!off){if(old){old.canvas.width=0;this.cache.delete(index.id)}off=document.createElement('canvas');off.width=index.width*px;off.height=index.height*px;const ctx=off.getContext('2d')!;ctx.imageSmoothingEnabled=false;for(let y=0;y<index.height;y++)for(let x=0;x<index.width;x++){ctx.fillStyle=this.color(index.x+x,index.y+y);ctx.fillRect(x*px,y*px,px,px);if(chunk)this.drawSprite(ctx,'ground',chunk.layers.terrain[y][x],x*px,y*px,px,px)}this.tint(ctx,off.width,off.height);metrics.cacheBuilds++;this.cache.set(index.id,{canvas:off,key})}else{this.cache.delete(index.id);this.cache.set(index.id,old!)}
   c.drawImage(off,index.x*sx,index.y*sy,index.width*sx,index.height*sy)
   while(this.cache.size>12){const id=this.cache.keys().next().value!;this.cache.get(id)!.canvas.width=0;this.cache.delete(id)}
  }
  // Draw decorations directly so sprites spanning chunk boundaries are never clipped.
  for(const index of this.ring)for(const d of this.chunks.get(index.id)?.decor??[])this.drawSprite(c,'objects',d.type,(d.x-.2)*sx,(d.y-.5)*sy,sx*1.4,sy*1.5)
  metrics.cacheSize=this.cache.size
 }
 textured(){return this.visible.length>0&&Object.keys(this.sheets).length===2&&this.visible.every(c=>this.chunks.has(c.id))}
 private clearCache(){for(const entry of this.cache.values())entry.canvas.width=0;this.cache.clear();metrics.cacheSize=0}
 dispose(){this.stopped=true;this.abort.abort();for(const controller of this.active.values())controller.abort();clearTimeout(this.idleTimer);if(this.idleHandle)window.cancelIdleCallback(this.idleHandle);this.clearCache()}
}
