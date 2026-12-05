import { useEffect, useRef, useState, useCallback } from 'react'
import { canReleaseAnimal, ReleaseButton, ReleaseDialog } from './ReleaseAnimal'
import DrawPad, { type DrawDraft } from './DrawPad'
import AnimalPanel from './AnimalPanel'
import { affinityLabel } from './Growth'
import RelationshipGraph from './RelationshipGraph'
import ZooMap, { type DayPhase } from './ZooMap'
import { api, subscribeVisitorEvents, authApi, getAccessToken, getDeviceId, getGuestSessionId, getNickname, setNickname, getThemePref, setThemePref, isDarkTheme, trackVisit, ApiError, type User, type VisitStats, type ThemePref, type BirthStatus, type SpeciesCatalog, type SpeciesMode } from './api'
import { HeaderAuthSkeleton, AdminLogin, AdminPage, LoginModal, OAuthCallback, PrivacyPage, ProfilePage, logout } from './AuthUI'
import {
  SPECIES, HABITATS, HABITAT_GROUND, PREDATORS, areFriends, isPreyOf,
  ACHIEVEMENTS, badgesFor, FOODS, FOOD_MAP, SUPPLEMENT_FOODS, dietFor, dietLabel, foodEffectFor,
  FOOD_SOURCES, FEED_STATION_SOURCES, type Animal, type CustomSpecies, type FoodSourceDef,
} from './data'

interface Pos { x: number; y: number; tx: number; ty: number; scaredUntil: number; sleeping: boolean; jumping: boolean; dir: number }
interface StateData {
  apples: number; inventory: Record<string, number>; animals?: (Animal & { birthStatus?: string; birth?: any })[]
  tasks: { id: string; label: string; target: number; progress: number; claimed: boolean }[]
  achievements: string[]; achievementProgress?: Record<string, {progress:number;target:number}>; trees: Record<string, { apples: number }>
  sources: Record<string, { stock: number; updated_at?: number }>; keeperPoints: number
}
interface Review { score: number; verdict: string; comment: string; suggestion: string; passed: boolean }

const BROADCASTS = [
  '园长：今天的阳光真好，动物们都出来晒太阳啦！',
  '园长：饿肚子的动物要喂它爱吃的食物哦，点栖息地里的食物来源就能采集。',
  '园长：新朋友入园时，记得去给它打个分吧！',
  '园长：晚上园区会亮起灯，萤火虫也会出来，记得来看看夜景呀！',
]

const scene = (name: string) => `/img/zoo-images/scenes/${name}`

const SOURCE_HOME: Record<string, string> = {
  'apple-tree': '林地', 'carrot-patch': '草原', 'bamboo-grove': '竹林', 'berry-bush': '雨林',
  'nut-tree': '林地', 'fish-pond': '水池', 'banana-tree': '雨林', 'grass-meadow': '草原',
  'leaf-tree': '林地', 'veg-patch': '草原', watergrass: '水池', 'seed-feeder': '雨林', 'bug-log': '林地',
  'hunting-ground': '草原', 'stream-fish': '林地', 'snow-fish': '雪地',
  'orchard-apple': '果园', 'meadow-seed': '花田',
}
const SOURCE_POSITIONS: Record<string, { x: number; y: number }> = {
  'apple-tree': { x: 82, y: 20 }, 'carrot-patch': { x: 20, y: 73 }, 'bamboo-grove': { x: 80, y: 72 },
  'berry-bush': { x: 76, y: 72 }, 'nut-tree': { x: 82, y: 72 }, 'fish-pond': { x: 76, y: 70 },
  'banana-tree': { x: 22, y: 72 }, 'grass-meadow': { x: 18, y: 74 }, 'leaf-tree': { x: 18, y: 20 },
  'veg-patch': { x: 78, y: 72 }, watergrass: { x: 20, y: 72 }, 'seed-feeder': { x: 78, y: 20 },
  'bug-log': { x: 20, y: 72 }, 'hunting-ground': { x: 84, y: 42 }, 'stream-fish': { x: 52, y: 82 },
  'snow-fish': { x: 28, y: 66 },
}
const MAP_SOURCES = HABITATS.reduce<Record<string, FoodSourceDef[]>>((grouped, habitat) => {
  grouped[habitat] = FOOD_SOURCES.filter((source) => SOURCE_HOME[source.id] === habitat)
  return grouped
}, {})

/** Lightweight CSS/emoji stage dressing per habitat (transform-only animations, mobile-safe). */
function StageDecor({ habitat, dark }: { habitat: string; dark: boolean }) {
  const items: { e: string; cls: string; left: string; top: string }[] = [
    { e: '🌼', cls: 'decor-item sway', left: '4%', top: '78%' },
    { e: '🌼', cls: 'decor-item sway', left: '88%', top: '82%' },
    { e: '🪨', cls: 'decor-item', left: '12%', top: '86%' },
    { e: '🦋', cls: 'decor-item flutter', left: '30%', top: '18%' },
    { e: '🐝', cls: 'decor-item flutter', left: '60%', top: '28%' },
    { e: '☁️', cls: 'decor-item drift', left: '10%', top: '4%' },
    { e: '☁️', cls: 'decor-item drift slow', left: '62%', top: '8%' },
  ]
  if (habitat === '水池') {
    items.push(
      { e: '🐟', cls: 'decor-item swim', left: '20%', top: '72%' },
      { e: '🐟', cls: 'decor-item swim slow', left: '55%', top: '80%' },
      { e: '〰️', cls: 'decor-item ripple', left: '38%', top: '74%' },
      { e: '🌿', cls: 'decor-item sway', left: '92%', top: '70%' },
    )
  }
  if (habitat === '雪地') {
    items.push(
      { e: '❄️', cls: 'decor-item snowfall', left: '25%', top: '10%' },
      { e: '❄️', cls: 'decor-item snowfall slow', left: '70%', top: '6%' },
      { e: '⛄', cls: 'decor-item', left: '90%', top: '76%' },
    )
  }
  if (habitat === '竹林' || habitat === '雨林' || habitat === '林地') {
    items.push({ e: '🍄', cls: 'decor-item', left: '6%', top: '66%' })
    if (habitat !== '林地') items.push({ e: '🌺', cls: 'decor-item sway', left: '92%', top: '60%' })
  }
  if (habitat === '草原') {
    items.push(
      { e: '⛰️', cls: 'decor-item distant', left: '2%', top: '2%' },
      { e: '🌻', cls: 'decor-item sway', left: '94%', top: '64%' },
    )
  }
  if (habitat === '雨林') items.push({ e: '✨', cls: 'decor-item twinkle', left: '45%', top: '12%' })
  return (
    <div className="stage-decor" aria-hidden>
      {items.map((it, i) => (
        <span key={i} className={it.cls} style={{ left: it.left, top: it.top }}>{it.e}</span>
      ))}
      {dark && (
        <>
          <span className="firefly" style={{ left: '22%', top: '30%' }} />
          <span className="firefly" style={{ left: '48%', top: '55%', animationDelay: '1.2s' }} />
          <span className="firefly" style={{ left: '74%', top: '22%', animationDelay: '0.6s' }} />
          <span className="firefly" style={{ left: '85%', top: '60%', animationDelay: '2s' }} />
        </>
      )}
    </div>
  )
}

type View = 'zoo' | 'map' | 'draw' | 'mine' | 'graph' | 'profile' | 'admin' | 'admin-login' | 'privacy' | 'oauth-github' | 'oauth-google'
const PATH_FOR_VIEW: Record<View, string> = { zoo: '/', map: '/map', draw: '/draw', mine: '/mine', graph: '/graph', profile: '/profile', admin: '/admin', 'admin-login': '/admin/login', privacy: '/privacy', 'oauth-github': '/auth/github/callback', 'oauth-google': '/auth/google/callback' }
const VIEW_FOR_PATH: Record<string, View> = Object.fromEntries(Object.entries(PATH_FOR_VIEW).map(([view,path])=>[path,view])) as Record<string,View>
function viewFromPath(path: string): View {
  const clean = path.replace(/\/+$/, '') || '/'
  return VIEW_FOR_PATH[clean] ?? 'zoo'
}

export default function App() {
  const [deviceId] = useState(getDeviceId)
  const [user, setUser] = useState<User | null>(null)
  const [authStatus, setAuthStatus] = useState<'checking' | 'authenticated' | 'anonymous'>(() => getAccessToken() ? 'checking' : 'anonymous')
  const [showLogin, setShowLogin] = useState(() => window.location.pathname === '/login')
  const [loginMessage, setLoginMessage] = useState('')
  const [accountOpen, setAccountOpen] = useState(false)
  const accountRef = useRef<HTMLDivElement>(null)
  const [nickname, setNick] = useState(getNickname())
  const [animals, setAnimals] = useState<Animal[]>([])
  const [customSpecies, setCustomSpecies] = useState<CustomSpecies[]>([])
  const [recentArtists, setRecentArtists] = useState<string[]>([])
  const [keeperBoard, setKeeperBoard] = useState<{ nickname: string; points: number }[]>([])
  const [popular, setPopular] = useState<Animal[]>([])
  const [stateData, setStateData] = useState<StateData | null>(null)
  const [view, setView] = useState<View>(() => viewFromPath(window.location.pathname))
  const [visitStats, setVisitStats] = useState<VisitStats | null>(null)
  useEffect(() => {
    if (getAccessToken()) authApi.me().then(u => { setUser(u); setNick(u.nickname); setAuthStatus('authenticated') }).catch(() => { setUser(null); setAuthStatus('anonymous') })
    const authChange = () => { if (!getAccessToken()) { setUser(null); setAuthStatus('anonymous') } }
    window.addEventListener('zoo-auth-change', authChange)
    return () => window.removeEventListener('zoo-auth-change', authChange)
  }, [])
  useEffect(() => {
    const close = (e: MouseEvent) => { if (accountRef.current && !accountRef.current.contains(e.target as Node)) setAccountOpen(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setAccountOpen(false) }
    document.addEventListener('mousedown', close); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', esc) }
  }, [])
  useEffect(() => {
    const onPop = () => { setView(viewFromPath(window.location.pathname)); setShowLogin(window.location.pathname === '/login') }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  useEffect(() => {
    const p = PATH_FOR_VIEW[view]
    if (window.location.pathname !== p) window.history.pushState(null, '', p)
    trackVisit(p).then((stats) => { if (stats) setVisitStats(stats) })
  }, [view])
  const [panelId, setPanelId] = useState<number | null>(null)
  const [graphFocus, setGraphFocus] = useState<number | null>(null)
  useEffect(()=>subscribeVisitorEvents(deviceId,event=>{if(event.type!=='crop_harvested')return;const d=event.payload||event;const crop=FOOD_MAP[d.crop||d.food]?.label||'作物';showToast(d.message||`你种的${crop}被${d.nickname||d.harvesterNickname||'访客'}收获啦`);window.dispatchEvent(new Event('zoo-garden-refresh'))}),[deviceId])
  const [sseStatus, setSseStatus] = useState<'connecting' | 'live' | 'retrying'>('connecting')
  const [flash, setFlash] = useState(0)
  const [controlled, setControlled] = useState<number | null>(null)
  const [inventoryOpen, setInventoryOpen] = useState(false)
  const [releaseTarget, setReleaseTarget] = useState<Animal | null>(null)
  const [releaseBusy, setReleaseBusy] = useState(false)
  const [releaseError, setReleaseError] = useState('')
  const releaseLock = useRef(false)
  const removedIds = useRef(new Set<number>())
  const [farewellIds, setFarewellIds] = useState<number[]>([])
  const [toast, setToast] = useState('')
  const [broadcast, setBroadcast] = useState(BROADCASTS[0])
  const [showTasks, setShowTasks] = useState(false)
  const [showAch, setShowAch] = useState(false)
  const [showBoard, setShowBoard] = useState(false)
  useEffect(() => {
    const notice=(e:Event)=>showToast((e as CustomEvent<string>).detail)
    const expired=()=>{setUser(null);setAuthStatus('anonymous');setLoginMessage('密码已更新，请重新登录');setShowLogin(true)}
    window.addEventListener('zoo-toast',notice);window.addEventListener('zoo-auth-expired',expired)
    return()=>{window.removeEventListener('zoo-toast',notice);window.removeEventListener('zoo-auth-expired',expired)}
  }, [])
  useEffect(()=>{setShowTasks(false);setShowAch(false);setShowBoard(false);setInventoryOpen(false)},[view])
  useEffect(()=>{const close=(e:MouseEvent)=>{if(!(e.target as Element).closest('.utility-nav,.utility-panel,.inventory-popover')){setShowTasks(false);setShowAch(false);setShowBoard(false);setInventoryOpen(false)}};document.addEventListener('mousedown',close);return()=>document.removeEventListener('mousedown',close)},[])
  const [themePref, setThemePrefState] = useState<ThemePref>(getThemePref)
  const dark = isDarkTheme(themePref)
  const [zooTime, setZooTime] = useState<{phase:DayPhase;time:string;label:string}>({phase:'day',time:'--:--',label:'游戏时间'})
  const [hungryFirst, setHungryFirst] = useState(false)
  const [affinityFirst,setAffinityFirst]=useState(false),[affinities,setAffinities]=useState<Record<number,number>>({}),[affinityError,setAffinityError]=useState('')
  useEffect(()=>{let live=true,version=0;const load=async()=>{const request=version;try{const d=await api.affinity(deviceId);if(live&&request===version){const points=Object.fromEntries(d.affinities.map(a=>[a.animalId,a.points]));setAffinities(points);setAffinityError('');window.dispatchEvent(new CustomEvent('zoo-affinities',{detail:points}))}}catch{if(live&&request===version)setAffinityError('亲密度暂未载入')}};const auth=()=>{version++;setAffinities({});window.dispatchEvent(new CustomEvent('zoo-affinities',{detail:{}}));void load()};void load();const timer=setInterval(load,15000);window.addEventListener('zoo-auth-change',auth);window.addEventListener('zoo-affinity-refresh',load);return()=>{live=false;clearInterval(timer);window.removeEventListener('zoo-auth-change',auth);window.removeEventListener('zoo-affinity-refresh',load)}},[deviceId])
  const phase: DayPhase = zooTime.phase

  // draw flow
  const [drawStep, setDrawStep] = useState<'draw' | 'info' | 'birth'>('draw')
  const [imageData, setImageData] = useState('')
  const [drawDraft,setDrawDraft]=useState<DrawDraft|null>(null)
  const [drawingKey,setDrawingKey]=useState(0)
  const [petName, setPetName] = useState('')
  const [randomPetName, setRandomPetName] = useState(false)
  const [reviewErr, setReviewErr] = useState('')
  const [submittingBirth, setSubmittingBirth] = useState(false)
  const [speciesCatalog, setSpeciesCatalog] = useState<SpeciesCatalog>({ predefined: SPECIES, custom: [] })
  const [speciesMode, setSpeciesMode] = useState<SpeciesMode | ''>('')
  const [speciesKey, setSpeciesKey] = useState('')
  const [customSpeciesName, setCustomSpeciesName] = useState('')
  const [birthId, setBirthId] = useState<number | null>(null)
  const [birthName, setBirthName] = useState('')
  const [birthHabitat, setBirthHabitat] = useState('林地')
  const [birthStatus, setBirthStatus] = useState<BirthStatus | null>(null)

  const posRef = useRef<Record<number, Pos>>({})
  const habitatRefs = useRef<Record<string, HTMLElement | null>>({})
  const [flashHabitat, setFlashHabitat] = useState('')
  const [tick, setTick] = useState(0)
  const playedPairs = useRef<Record<string, number>>({})
  const scaredRef = useRef<Record<number, number>>({})
  // Action frames (phase 3): movement tracking for the walk cycle, and the
  // eat-frame window after a feeding.
  const prevPosRef = useRef<Record<number, { x: number; y: number }>>({})
  const movingRef = useRef<Record<number, boolean>>({})
  const lastMoveRef = useRef<Record<number, number>>({})
  const eatingUntilRef = useRef<Record<number, number>>({})
  const actionRef = useRef<Record<number, string>>({})
  const tileMovementRef = useRef<Record<number, { tile:number[]; path:number[][]; startedAt:number; speed:number }>>({})
  const [intents, setIntents] = useState<Record<number, { icon: string; label: string; interaction?: string }>>({})
  const [speech, setSpeech] = useState<Record<number, string>>({})

  const customFriends = useCallback(() => {
    const m: Record<string, string[]> = {}
    for (const c of customSpecies) m[c.id] = c.friendlyWith || []
    return m
  }, [customSpecies])

  const refresh = useCallback(async () => {
    try {
      const d = await api.list(deviceId) as { animals: Animal[]; customSpecies: CustomSpecies[]; recentArtists: string[]; keeperBoard: { nickname: string; points: number }[]; popular: Animal[] }
      setAnimals(d.animals.filter(a => !removedIds.current.has(a.id))); setCustomSpecies(d.customSpecies || []); setRecentArtists(d.recentArtists); setKeeperBoard(d.keeperBoard); setPopular((d.popular || []).filter(a => !removedIds.current.has(a.id)))
    } catch { /* offline: keep old list */ }
    try {
      const s = await api.state(deviceId) as StateData & { newAchievements?: string[] }
      if (s.newAchievements?.length) {
        const names = ACHIEVEMENTS.filter((a) => s.newAchievements!.includes(a.id)).map((a) => a.label)
        if (names.length) showToast(`解锁成就：${names.join('、')}！`)
      }
      setStateData({ ...s, animals: s.animals?.filter(a => !removedIds.current.has(a.id)) })
    } catch { /* ignore */ }
  }, [deviceId])

  const removeAnimal = useCallback((id: number) => {
    if (!id) return
    removedIds.current.add(id)
    setFarewellIds([...removedIds.current])
    setAnimals(old => old.filter(a => a.id !== id))
    setPopular(old => old.filter(a => a.id !== id))
    setStateData(old => old ? { ...old, animals: old.animals?.filter(a => a.id !== id) } : old)
    setPanelId(old => old === id ? null : old)
    setGraphFocus(old => old === id ? null : old)
    setControlled(old => old === id ? null : old)
    setBirthId(old => old === id ? null : old)
    setReleaseTarget(old => old?.id === id ? null : old)
    for (const ref of [posRef, prevPosRef, movingRef, lastMoveRef, eatingUntilRef, actionRef, tileMovementRef, scaredRef]) delete ref.current[id]
    setSpeech(old => { const next = { ...old }; delete next[id]; return next })
    setIntents(old => { const next = { ...old }; delete next[id]; return next })
  }, [])
  const mayRelease = (a: Animal) => canReleaseAnimal(a, user, authStatus === 'checking')
  function requestRelease(a: Animal) {
    if (!mayRelease(a) || a.birthStatus !== 'born' || releaseLock.current) return
    setReleaseError(''); setReleaseTarget(a)
  }
  async function confirmRelease() {
    if (!releaseTarget || releaseLock.current || !mayRelease(releaseTarget)) return
    const animal = releaseTarget
    releaseLock.current = true; setReleaseBusy(true); setReleaseError('')
    try {
      await api.release(animal.id, deviceId)
      removeAnimal(animal.id)
      showToast(`${animal.name} 已放生，愿它在远方过得好`)
      void refresh(); void syncWorld()
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) removeAnimal(animal.id)
      const message = e instanceof Error ? e.message : '放生失败，请稍后再试'
      setReleaseError(message); showToast(message)
      void refresh()
    } finally { releaseLock.current = false; setReleaseBusy(false) }
  }
  useEffect(() => { setReleaseTarget(null); setReleaseError('') }, [user?.id, authStatus])

  useEffect(() => { refresh() }, [refresh, user])
  useEffect(() => { const t = setInterval(refresh, 30000); return () => clearInterval(t) }, [refresh])
  const pendingBirthIds = (stateData?.animals || []).filter(a => {
    const b = a.birth || {}
    const done = a.birthStatus === 'born' && b.analysis === 'complete' && ['complete', 'partial'].includes(b.frames || '') && ['complete', 'partial'].includes(b.relationships || '')
    const failed = a.birthStatus === 'failed' || b.analysis === 'failed'
    return !done && !failed
  }).map(a => a.id)
  const pendingBirthKey = pendingBirthIds.join(',')
  const previousPendingBirths = useRef<Set<number>>(new Set())
  useEffect(() => {
    const current = new Set(pendingBirthIds)
    for (const id of previousPendingBirths.current) {
      if (!current.has(id)) {
        const born = stateData?.animals?.find(a => a.id === id && a.birthStatus === 'born')
        if (born) { setBirthId(id); showToast(`${born.name} 已出生，欢迎入园！`) }
      }
    }
    previousPendingBirths.current = current
  }, [pendingBirthKey])
  useEffect(() => {
    if (!pendingBirthIds.length) return
    const t = window.setInterval(() => void refresh(), 5000)
    return () => window.clearInterval(t)
  }, [pendingBirthKey, refresh])
  useEffect(()=>{const updated=()=>{void refresh()};window.addEventListener('zoo-inventory-refresh',updated);return()=>window.removeEventListener('zoo-inventory-refresh',updated)},[refresh])
  useEffect(()=>{const timers=new Set<ReturnType<typeof setTimeout>>();const greet=(e:Event)=>{const d=(e as CustomEvent).detail;setSpeech(old=>({...old,[d.animalId]:d.text}));const timer=setTimeout(()=>{setSpeech(old=>{if(old[d.animalId]!==d.text)return old;const next={...old};delete next[d.animalId];return next});timers.delete(timer)},8000);timers.add(timer)};const clear=()=>setSpeech({});window.addEventListener('zoo-greeting',greet);window.addEventListener('zoo-auth-change',clear);return()=>{timers.forEach(clearTimeout);window.removeEventListener('zoo-greeting',greet);window.removeEventListener('zoo-auth-change',clear)}},[])
  const refreshSpecies = useCallback(async () => {
    try { setSpeciesCatalog(await api.species()) } catch { setSpeciesCatalog(old => old.predefined.length ? old : { predefined: SPECIES, custom: [] }) }
  }, [])
  useEffect(() => { if (view === 'draw' && drawStep === 'info') void refreshSpecies() }, [view, drawStep, refreshSpecies])
  const syncWorld = useCallback(async () => {
    try {
      const data = await api.worldSnapshot()
      window.dispatchEvent(new CustomEvent('zoo-world',{detail:{world:data.world,animals:data.animals}}))
      if (data.gameTime) { const g=data.gameTime; const hour=Number(g.hhmm.split(':')[0]); setZooTime({time:g.hhmm,label:g.phase,phase:hour<6||hour>=22?'night':hour<8?'dawn':hour>=18?'dusk':'day'}) }
      const next: Record<number, { icon: string; label: string; interaction?: string }> = {}
      for (const [rawId, world] of Object.entries(data.animals || {})) {
        if (!/^\d+$/.test(rawId)) continue
        if (removedIds.current.has(Number(rawId))) continue
        const id = Number(rawId), tilePos = world.pos || world.tile
        if (tilePos) {
          const x=Number(tilePos[0]), y=Number(tilePos[1]), facing=world.facing==='left'?-1:1
          const p = posRef.current[id] || (posRef.current[id] = { x, y, tx:x, ty:y, scaredUntil:0, sleeping:false, jumping:false, dir:facing })
          p.x=x; p.y=y; p.tx=x; p.ty=y; p.dir=facing
          tileMovementRef.current[id]={tile:(world.tile||tilePos).map(Number),path:(world.path||[]).map((t:any)=>t.map(Number)),startedAt:Number(world.pathStartedAt||Date.now()),speed:Number(world.speed||2.5)}
        }
        actionRef.current[id] = String(world.action || 'rest')
        next[id] = { icon: String(world.intentIcon || '🐾'), label: String(world.eventBubble || world.phaseLabel || world.intentLabel || world.intent || '散步'), interaction: world.interaction?.icon }
      }
      setIntents(next); setTick(t => t + 1)
    } catch { /* keep last world snapshot */ }
  }, [])
  useEffect(() => { syncWorld(); const t=setInterval(syncWorld, 5000); return ()=>clearInterval(t) }, [syncWorld])
  const hasGuestAnimal = animals.some(a => a.isMine && a.guestCreated)
  useEffect(() => {
    if (!hasGuestAnimal || user) return
    api.heartbeat().catch(() => {})
    const t = setInterval(() => api.heartbeat().catch(() => {}), 30000)
    const end = () => navigator.sendBeacon('/api/guest/session-end', new Blob([JSON.stringify({ guestSessionId: getGuestSessionId() })], { type: 'application/json' }))
    window.addEventListener('pagehide', end)
    return () => { clearInterval(t); window.removeEventListener('pagehide', end) }
  }, [hasGuestAnimal, user])
  useEffect(() => {
    const es = new EventSource('/api/world/stream')
    es.onopen = () => {setSseStatus('live');window.dispatchEvent(new Event('zoo-theater-open'))}
    es.addEventListener('interaction',event=>window.dispatchEvent(new MessageEvent('zoo-theater-event',{data:event.data})))
    es.onerror = () => setSseStatus('retrying')
    es.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data)
        if(event.type==='world_event'){window.dispatchEvent(new CustomEvent('zoo-world-event',{detail:event}));void syncWorld();return}
        if(event.type==='weather_changed'){void syncWorld();return}
        if(event.type==='craft_done'){const d=event.payload||event;window.dispatchEvent(new CustomEvent('zoo-craft-done',{detail:{...d,animalId:Number(d.animalId||event.actor_id)}}));void syncWorld();return}
        if(event.type==='animal_levelup'){const d=event.payload||event;const animalId=Number(d.animalId||event.actor_id);window.dispatchEvent(new CustomEvent('zoo-levelup',{detail:{animalId,level:d.level}}));void syncWorld();void refresh();return}
        const id = Number(event.actor_id || event.target_id)
        if (removedIds.current.has(id)) return
        if (id) {
          if (event.action) actionRef.current[id] = String(event.action).replace(/^settle_/, '')
          if (event.speech) { setSpeech((old) => ({ ...old, [id]: event.speech })); window.setTimeout(() => setSpeech((old) => { const next={...old}; delete next[id]; return next }), 8000) }
          const position = event.delta?.position
          if (position && posRef.current[id]) { posRef.current[id].x = Number(position.x); posRef.current[id].y = Number(position.y) }
          if (event.action === 'feed' || event.action === 'visitor_feed' || event.action === 'settle_feed_main') eatingUntilRef.current[id] = Date.now() + 6000
        }
        if(event.type==='parrot_echo'&&event.bubbles?.[1])window.setTimeout(()=>{setSpeech(old=>({...old,[id]:event.bubbles[1]}))},3000)
        if (event.speech&&event.type!=='parrot_echo') setBroadcast(`园区现场：${event.speech}`)
        if (event.type === 'animal_removed' || event.type === 'animal_farewell') { removeAnimal(Number(event.animalId)); refresh(); syncWorld(); return }
        if (event.action === 'animal_born') {
          const bornId=Number(event.actor_id); const mine=stateData?.animals?.find(a=>a.id===bornId)
          if (mine) showToast(`${mine.name} 入园啦！`)
          refresh(); syncWorld()
        }
        if (event.type === 'frames_complete') refresh()
        if (event.type === 'animal_released') refresh()
        if (event.action?.startsWith('settle_') || event.action?.startsWith('visitor_') || event.action === 'self_forage') refresh()
        setTick((t) => t + 1)
      } catch { /* EventSource reconnects automatically */ }
    }
    return () => es.close()
  }, [refresh, syncWorld, removeAnimal, stateData?.animals])
  useEffect(() => {
    const t = setInterval(() => setBroadcast(BROADCASTS[Math.floor(Math.random() * BROADCASTS.length)]), 30000)
    return () => clearInterval(t)
  }, [])

  // theme: apply + remember, follow system changes when pref is 'system'
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    setThemePref(themePref)
  }, [dark, themePref])
  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const h = () => setTick((t) => t + 1)
    mq.addEventListener('change', h)
    return () => mq.removeEventListener('change', h)
  }, [])
  function cycleTheme() {
    setThemePrefState(themePref === 'system' ? 'dark' : themePref === 'dark' ? 'light' : 'system')
  }
  const themeLabel = themePref === 'system' ? '🖥️ 跟随系统' : dark ? '🌙 夜间模式' : '☀️ 白天模式'

  function showToast(msg: string) { setToast(msg); setTimeout(() => setToast(''), 4000) }

  function bestFoodFor(a: Animal): string | null {
    const inv = stateData?.inventory || {}
    for (const f of dietFor(a.species, a.customFoods)) if ((inv[f] || 0) > 0) return f
    for (const f of Object.keys(SUPPLEMENT_FOODS)) {
      if ((inv[f] || 0) > 0 && (SUPPLEMENT_FOODS[f] || []).includes(a.species)) return f
    }
    const any = FOODS.find((f) => (inv[f.id] || 0) > 0)
    return any ? any.id : null
  }
  function satietyLabel(a: Animal): string {
    return a.customKind === 'plant' ? '水分/阳光' : '饱腹'
  }
  function feedVerb(a: Animal): string {
    return a.customKind === 'plant' ? '浇水/晒太阳' : '喂食'
  }

  // Pick which image to show for an animal on stage: the AI action frame
  // matching its current state, falling back to the original doodle.
  function frameFor(a: Animal): string {
    const f = { ...a.frames, ...a.frameThumbs }
    const now = Date.now()
    if (f.eat && ((eatingUntilRef.current[a.id] || 0) > now || ['eat','self_forage'].includes(actionRef.current[a.id] || '') || (actionRef.current[a.id] || '').includes('feed'))) return f.eat
    if (f.sleep && actionRef.current[a.id] === 'sleep') return f.sleep
    if ((f.walk1 || f.walk2) && (actionRef.current[a.id] === 'move' || movingRef.current[a.id])) {
      return tick % 2 === 0 ? (f.walk1 || (f.walk2 as string)) : (f.walk2 || (f.walk1 as string))
    }
    return f.walk1 || f.walk2 || a.thumbUrl || a.imageUrl
  }

  // ---- collision: keep animals from stacking on top of each other ----
  // Positions are in % of the stage, but an animal is a fixed 84px disc, so
  // the gap must be measured in screen pixels, not %: on a phone the stage
  // is ~360px wide and a 4.5% gap is only ~16px, so % distances still looked
  // stacked (the first version of this had exactly that bug). MIN_PX (90) is
  // one disc + a small gap, measured against the real stage size. The game
  // distances below are px too, scaled to match the old % values on a
  // ~900px desktop stage: chase 200 (was 22), flee 170 (was 18), catch 100
  // (was 5), friends 120 (was 8). Catch (100) stays just above the
  // separation floor (90) so lions can still catch rabbits. Plants are
  // rooted and never move.
  const MIN_PX = 90
  function habitatPx(habitatName: string): { w: number; h: number } {
    const r = habitatRefs.current[habitatName]?.getBoundingClientRect()
    return { w: r?.width || 300, h: r?.height || 260 }
  }
  function separatePositions(list: Animal[], w: number, h: number) {
    const movers = list.filter((a) => a.customKind !== 'plant')
    for (let i = 0; i < movers.length; i++) {
      for (let j = i + 1; j < movers.length; j++) {
        const a = posRef.current[movers[i].id]
        const b = posRef.current[movers[j].id]
        if (!a || !b) continue
        const dxPx = ((b.x - a.x) / 100) * w
        const dyPx = ((b.y - a.y) / 100) * h
        const d = Math.hypot(dxPx, dyPx)
        if (d >= MIN_PX) continue
        const push = (MIN_PX - d) / 2
        const nx = d < 0.01 ? 1 : dxPx / d
        const ny = d < 0.01 ? 0 : dyPx / d
        a.x = Math.max(2, Math.min(92, a.x - ((nx * push) / w) * 100))
        a.y = Math.max(2, Math.min(78, a.y - ((ny * push) / h) * 100))
        b.x = Math.max(2, Math.min(92, b.x + ((nx * push) / w) * 100))
        b.y = Math.max(2, Math.min(78, b.y + ((ny * push) / h) * 100))
      }
    }
  }

  // Would (x, y) put this animal within MIN_PX of another animal?
  function collidesAt(x: number, y: number, selfId: number, list: Animal[], w: number, h: number): boolean {
    for (const o of list) {
      if (o.id === selfId || o.customKind === 'plant') continue
      const op = posRef.current[o.id]
      if (!op) continue
      if (Math.hypot(((op.x - x) / 100) * w, ((op.y - y) / 100) * h) < MIN_PX) return true
    }
    return false
  }

  // ---- simulation tick ----
  useEffect(() => {
    const t = setInterval(() => {
      const now = Date.now()
      const friends = customFriends()
      for (const habitatName of HABITATS) {
        const shown = animals.filter((a) => a.habitat === habitatName)
        const { w: sw, h: sh } = habitatPx(habitatName)
        for (const a of shown) {
          let p = posRef.current[a.id]
          if (!p) {
            p = posRef.current[a.id] = { x: 10 + Math.random() * 70, y: 10 + Math.random() * 55, tx: 50, ty: 30, scaredUntil: 0, sleeping: false, jumping: false, dir: 1 }
          }
        // Server intent snapshots own autonomous animals; keep the legacy local
        // wanderer only as an offline fallback until the first snapshot arrives.
        if (intents[a.id]) {
          const movement=tileMovementRef.current[a.id]
          if(movement&&movement.path.length){let left=Math.max(0,(now-movement.startedAt)/1000*movement.speed),cur=[...movement.tile];for(const target of movement.path){const d=Math.hypot(target[0]-cur[0],target[1]-cur[1]);if(left>=d){left-=d;cur=[...target]}else{const r=d?left/d:1;cur=[cur[0]+(target[0]-cur[0])*r,cur[1]+(target[1]-cur[1])*r];break}}p.x=cur[0];p.y=cur[1]}
          movingRef.current[a.id] = actionRef.current[a.id] === 'move'; continue
        }
        // Plants stay rooted; at night all currently supported species sleep.
        if (a.customKind === 'plant' || phase === 'night') { movingRef.current[a.id] = false; continue }
        // random new target
        if (Math.hypot(p.tx - p.x, p.ty - p.y) < 3 || Math.random() < 0.05) {
          p.tx = 5 + Math.random() * 80; p.ty = 5 + Math.random() * 60
        }
        let speed = 1.6 * (phase === 'dawn' || phase === 'dusk' ? 0.5 : 1)
        // predator chase
        for (const other of shown) {
          if (other.id === a.id || other.customKind === 'plant') continue
          const op = posRef.current[other.id]
          if (!op) continue
          const d = Math.hypot(((op.x - p.x) / 100) * sw, ((op.y - p.y) / 100) * sh)
          if (isPreyOf(a.species, other.species) && d < 200) {
            // a hunts other
            p.tx = op.x; p.ty = op.y; speed = 2.6
            if (d < 100) {
              scaredRef.current[other.id] = now + 20000
              setBroadcast(`园长：哎呀！${a.name}又在追${other.name}啦，${other.name}吓坏了，快去安抚它！`)
            }
          }
          if (isPreyOf(other.species, a.species) && d < 170) {
            // a flees
            p.tx = Math.max(2, Math.min(92, p.x + (p.x - op.x) * 2))
            p.ty = Math.max(2, Math.min(75, p.y + (p.y - op.y) * 2))
            speed = 3
            p.scaredUntil = Math.max(p.scaredUntil, now + 8000)
          }
          // friends play together
          if (areFriends(a.species, other.species, friends) && d < 120) {
            const key = [a.id, other.id].sort().join('-')
            if (now - (playedPairs.current[key] || 0) > 120000) {
              playedPairs.current[key] = now
              setBroadcast(`园长：${a.name}和${other.name}玩得正开心，头顶都冒出音符啦！`)
              api.event(a.id, 'call', deviceId, nickname).catch(() => {})
            }
          }
        }
        if (now < (scaredRef.current[a.id] || 0)) { p.scaredUntil = scaredRef.current[a.id]; speed = 0.4 }
        const dx = p.tx - p.x, dy = p.ty - p.y, dist = Math.hypot(dx, dy) || 1
        const step = Math.min(dist, speed)
        const nx = p.x + (dx / dist) * step
        const ny = p.y + (dy / dist) * step
        // Collision: don't walk through other animals — try the full step,
        // then slide along one axis, else stay put. (Separation alone only
        // corrects after each tick, so two animals heading for the same spot
        // kept oscillating into each other and still looked stacked.)
        if (!collidesAt(nx, ny, a.id, shown, sw, sh)) { p.x = nx; p.y = ny }
        else if (!collidesAt(nx, p.y, a.id, shown, sw, sh)) { p.x = nx }
        else if (!collidesAt(p.x, ny, a.id, shown, sw, sh)) { p.y = ny }
        p.dir = dx >= 0 ? 1 : -1
      }
      separatePositions(shown.filter(a => !intents[a.id]), sw, sh)
      // track movement for action frames: walking vs idle/sleeping
      for (const a of shown) {
        const p = posRef.current[a.id]
        if (!p) continue
        const prev = prevPosRef.current[a.id]
        if (prev && Math.hypot(p.x - prev.x, p.y - prev.y) > 0.3) {
          movingRef.current[a.id] = true
          lastMoveRef.current[a.id] = now
        } else {
          movingRef.current[a.id] = false
        }
        prevPosRef.current[a.id] = { x: p.x, y: p.y }
      }
      }
      setTick((t) => t + 1)
    }, 700)
    return () => clearInterval(t)
  }, [animals, deviceId, nickname, customFriends, phase, intents])

  // ---- keyboard control ----
  useEffect(() => {
    if (controlled == null) return
    const h = (e: KeyboardEvent) => {
      const p = posRef.current[controlled]
      if (!p) return
      const k = e.key.toLowerCase()
      const animal = animals.find((a) => a.id === controlled)
      if (!animal) return
      const { w, h } = habitatPx(animal.habitat)
      const list = animals.filter((a) => a.habitat === animal.habitat)
      // Manual moves respect collision too: a blocked step just doesn't move.
      const tryKey = (nx: number, ny: number) => {
        if (!collidesAt(nx, ny, controlled, list, w, h)) { p.x = nx; p.y = ny; return true }
        return false
      }
      if (k === 'arrowup' || k === 'w') tryKey(p.x, Math.max(2, p.y - 4))
      else if (k === 'arrowdown' || k === 's') tryKey(p.x, Math.min(78, p.y + 4))
      else if (k === 'arrowleft' || k === 'a') { if (tryKey(Math.max(2, p.x - 4), p.y)) p.dir = -1 }
      else if (k === 'arrowright' || k === 'd') { if (tryKey(Math.min(92, p.x + 4), p.y)) p.dir = 1 }
      else if (k === ' ') { p.jumping = true; setTimeout(() => { p.jumping = false }, 500) }
      else return
      separatePositions(list, w, h)
      e.preventDefault()
      setTick((t) => t + 1)
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [controlled])

  async function startBirth() {
    if (submittingBirth) return
    if (!randomPetName && !petName.trim()) { showToast('先给动物起名，或点随机名字'); return }
    const customLabel = customSpeciesName.trim().replace(/\s+/g, ' ')
    if (!speciesMode || (speciesMode === 'preset' && !speciesKey) || (speciesMode === 'custom' && !customLabel)) { showToast('先选一个种类吧'); return }
    setReviewErr(''); setSubmittingBirth(true)
    try {
      const result = await api.analyze(imageData, petName.trim(), randomPetName, deviceId, nickname, { speciesMode, speciesKey: speciesMode === 'preset' ? speciesKey : undefined, customSpecies: speciesMode === 'custom' ? customLabel : undefined })
      setBirthId(result.animalId); setBirthName(result.name)
      setDrawStep('draw'); setDrawDraft(null); setDrawingKey(k=>k+1); setImageData(''); setPetName(''); setRandomPetName(false); setSpeciesMode(''); setSpeciesKey(''); setCustomSpeciesName('')
      setView('mine'); showToast('已提交！正在「我的动物」里等待它出生')
      await refresh()
    } catch (e) {
      const message = e instanceof Error ? e.message : '提交失败'
      setReviewErr(message); setDrawStep('info')
      if (e instanceof ApiError && e.status === 403 && message.includes('游客')) setLoginMessage(message)
    } finally { setSubmittingBirth(false) }
  }

  function onAnimalClick(a: Animal) { setPanelId(a.id) }

  async function collect(source: FoodSourceDef) {
    const stock = stateData?.sources?.[source.id]?.stock ?? 0
    if (stock < 1) { showToast('采完啦，等一会儿再长出来'); return }
    try {
      const d = await api.collectFood(deviceId, source.id) as { foodLabel: string; stock?: number; inventory?: Record<string, number>; sources?: StateData['sources'] }
      window.dispatchEvent(new CustomEvent('zoo-collected',{detail:{sourceId:source.id,emoji:source.emoji}}))
      showToast(`采到 1 个${d.foodLabel}（${d.foodLabel}共 ${d.inventory?.[source.food] ?? (inventory[source.food] || 0) + 1} 个）`)
      if (d.inventory || d.sources) setStateData((old) => old ? { ...old, inventory: d.inventory || old.inventory, sources: d.sources || old.sources } : old)
      else refresh()
    } catch (e) {
      if ((e instanceof ApiError && e.status === 409) || (e instanceof Error && /采完|长出来|库存/.test(e.message))) showToast('采完啦，等一会儿再长出来')
      else showToast(e instanceof Error ? e.message : '采集失败')
    }
  }

  async function claim(taskId: string) {
    try {
      await api.claimTask(deviceId, taskId)
      showToast('领取成功，+3 食物（苹果、青草、种子各 1）！')
      refresh()
    } catch (e) { showToast(e instanceof Error ? e.message : '领取失败') }
  }

  function loggedIn(u: User) {
    setUser(u); setAuthStatus('authenticated'); setNick(u.nickname); setNickname(u.nickname)
    void api.adoptGuest(deviceId).then(refresh).catch(() => refresh())
  }

  const inventory = stateData?.inventory || {}
  const inventoryTotal = Object.values(inventory).reduce((s, v) => s + v, 0)
  const mapVisible = view === 'zoo' || view === 'map'

  return (
    <div className="app">
      <header className="site-header">
        <div className="brand-row"><button className="brand" onClick={()=>setView('zoo')}>涂鸦动物园</button><span className={`live ${sseStatus}`}>● {sseStatus==='live'?'实时开放':sseStatus==='retrying'?'正在重连':'正在开园'}</span><button className="btn primary main-action" onClick={()=>setView('draw')}>✏️ 画动物入园</button>
          <div className="utility-nav"><button title="食物背包" onClick={()=>setInventoryOpen(!inventoryOpen)}>🎒{inventoryTotal>0&&<em>{inventoryTotal}</em>}</button><button title="今日任务" onClick={()=>setShowTasks(!showTasks)}>📋{!!stateData?.tasks.filter(t=>t.progress>=t.target&&!t.claimed).length&&<em>{stateData.tasks.filter(t=>t.progress>=t.target&&!t.claimed).length}</em>}</button><button title="成就" onClick={()=>setShowAch(!showAch)}>🏅{!!stateData?.achievements.length&&<em>{stateData.achievements.length}</em>}</button><button title="榜单" onClick={()=>setShowBoard(!showBoard)}>🏆</button><button title="主题" onClick={cycleTheme}>🎨<span>主题</span></button></div>
          {authStatus==='anonymous'&&<button className="btn login-button" onClick={()=>setShowLogin(true)}>登录</button>}{authStatus==='checking'&&<HeaderAuthSkeleton/>}
          {user?<div className="account-menu" ref={accountRef}><button className="account-trigger" onClick={()=>setAccountOpen(!accountOpen)}>{user.avatar_url||user.avatarUrl?<img src={user.avatar_url||user.avatarUrl||''} alt=""/>:<span>{user.nickname.slice(0,1)}</span>}<b>{user.nickname}</b></button>{accountOpen&&<div className="account-dropdown"><button onClick={()=>{setView('profile');setAccountOpen(false)}}>个人信息</button>{user.role==='admin'&&<button onClick={()=>{setView('admin');setAccountOpen(false)}}>管理后台</button>}<button onClick={logout}>退出登录</button></div>}</div>:null}
        </div>
        <nav className="page-tabs"><button className={mapVisible?'active':''} onClick={()=>setView('zoo')}>地图</button><button className={view==='graph'?'active':''} onClick={()=>{setGraphFocus(null);setView('graph')}}>图谱</button><button className={view==='mine'?'active':''} onClick={()=>setView('mine')}>我的动物</button>{authStatus==='anonymous'&&<label className="nick">画师昵称（署名用）<input value={nickname} onChange={e=>{setNick(e.target.value);setNickname(e.target.value)}} placeholder="访客"/></label>}</nav>
        {inventoryOpen&&<div className="popover inventory-popover"><button className="popover-close" aria-label="关闭背包" onClick={()=>setInventoryOpen(false)}>×</button><b>食物背包</b>{FOODS.filter(f=>(inventory[f.id]||0)>0).map(f=><span key={f.id}>{f.emoji}{f.label} ×{inventory[f.id]}</span>)}{inventoryTotal===0&&<span>背包是空的</span>}<small>去地图上点采集点拿食物</small></div>}
      </header>

      {showTasks && stateData && (
        <section className="panel utility-panel">
          <button className="popover-close" aria-label="关闭" onClick={()=>setShowTasks(false)}>×</button><h2>今日任务（每天刷新，完成领 +3 食物：苹果、青草、种子各 1）</h2>
          {stateData.tasks.map((t) => (
            <div key={t.id} className="task task-link" onClick={()=>{setShowTasks(false);setView('zoo')}}>
              <span>{t.label}：{t.progress}/{t.target}<progress aria-label={t.label} value={t.progress} max={t.target}/></span>
              {t.claimed ? <span>已领取</span> : (
                <button className="btn small" disabled={t.progress < t.target} onClick={(e) => { e.stopPropagation(); claim(t.id) }}>领取 +3 食物</button>
              )}
            </div>
          ))}
        </section>
      )}
      {showAch && stateData && (
        <section className="panel utility-panel">
          <button className="popover-close" aria-label="关闭" onClick={()=>setShowAch(false)}>×</button><h2>成就墙（{stateData.achievements.length}/9）</h2>
          <div className="ach-grid">
            {ACHIEVEMENTS.map((a) => (
              <div key={a.id} className={stateData.achievements.includes(a.id) ? 'ach on' : 'ach'}>
                <b>{stateData.achievements.includes(a.id) ? '★ ' : '☆ '}{a.label}</b><span>{a.desc}</span><small>{stateData.achievementProgress?.[a.id]?.progress ?? (stateData.achievements.includes(a.id)?1:0)}/{stateData.achievementProgress?.[a.id]?.target ?? 1}</small>
              </div>
            ))}
          </div>
        </section>
      )}
      {showBoard && (
        <section className="panel utility-panel">
          <button className="popover-close" aria-label="关闭" onClick={()=>setShowBoard(false)}>×</button><h2>本周饲养员榜（喂对主食+5、辅食+3、安抚+4、打分+3）</h2>
          {keeperBoard.length === 0 ? <p>本周还没有饲养员积分，快来喂动物吧！</p> : keeperBoard.map((k, i) => (
            <div key={k.nickname} className={`task ${((k as any).isMine||(k as any).isMe)?'current-user':''}`}><span>{i + 1}. {k.nickname}</span><span>{k.points} 分</span></div>
          ))}
          <h3>最受欢迎（按平均分排序）</h3>
          {popular.length === 0 ? <p>还没有动物获得评分。</p> : popular.map((a) => (
            <div key={a.id} className="task"><span>{a.name}（{a.speciesLabel}）</span><span>★ {a.ratingAvg}（{a.ratingCount} 人）</span></div>
          ))}
        </section>
      )}

      {view === 'profile' && <ProfilePage user={user} authStatus={authStatus} onUser={setUser} onAnimal={setPanelId} animals={stateData?.animals || []} onRelease={requestRelease} canRelease={mayRelease}/>}
      {view === 'admin-login' && <AdminLogin user={user} authStatus={authStatus} onNavigate={()=>setView('admin')} onSuccess={loggedIn}/>}
      {view === 'admin' && <AdminPage user={user} authStatus={authStatus}/>}
      {view === 'privacy' && <PrivacyPage/>}
      {view === 'oauth-github' && <OAuthCallback provider="github" onSuccess={loggedIn}/>}
      {view === 'oauth-google' && <OAuthCallback provider="google" onSuccess={loggedIn}/>}

      {view === 'mine' && <section className="panel mine-page"><h2>我的动物</h2><label><input type="checkbox" checked={hungryFirst} onChange={e=>{setHungryFirst(e.target.checked);setAffinityFirst(false)}}/> 最饿优先</label><label><input type="checkbox" checked={affinityFirst} onChange={e=>{setAffinityFirst(e.target.checked);setHungryFirst(false)}}/> 亲密度优先</label>{affinityError&&<small role="status">{affinityError}</small>}{!stateData?<div className="loading-skeleton"><span/>正在找到你的动物…</div>:<>{!user&&(stateData.animals||[]).some(a=>a.guestCreated)&&<div className="guest-banner">登录后可永久保存并管理它；离开后动物仍会留在园中。 <button onClick={()=>setShowLogin(true)}>登录并认领</button></div>}{(stateData.animals||[]).length===0?<div className="empty-state"><h3>这里还没有你的动物</h3><p>{user?'画一只新朋友，它会一直保存在账号里。':'游客每台设备可画 1 只；离开后动物留在园中，登录后可以认领。'}</p><button className="btn primary" onClick={()=>setView('draw')}>去画一只</button></div>:[...(stateData.animals||[])].sort((a,b)=>affinityFirst?(affinities[b.id]||0)-(affinities[a.id]||0):hungryFirst?a.satiety-b.satiety:0).map(a=>{const b=a.birth||{};const pipelineDone=b.analysis==='complete'&&['complete','partial'].includes(b.frames||'')&&['complete','partial'].includes(b.relationships||'');const pending=a.birthStatus!=='born'||!pipelineDone;const failed=a.birthStatus==='failed'||b.analysis==='failed';return <div className={`my-animal ${pending?'pending-animal':''} ${birthId===a.id?'new-birth-card':''}`} key={a.id} onClick={()=>!pending&&setPanelId(a.id)}><span className="animal-avatar" style={{background:`hsl(${a.id*47%360} 45% 45%)`}}>{a.name.slice(0,1)}{(a.thumbUrl||a.imageUrl)&&<img src={a.thumbUrl || a.imageUrl} alt={a.name} onError={e=>{e.currentTarget.style.display='none'}}/>}</span><span><b>{a.name} {a.guestCreated&&!a.ownerUserId&&<em className="guest-tag">游客</em>}</b>{pending?<><small>{failed?'出生遇到问题':'正在出生，约 1–3 分钟后入园'}</small><span className="mini-progress"><i className={b.analysis==='complete'?'done':''}>① 认识外形</i><i className={['complete','partial'].includes(b.frames)?'done':''}>② 准备动作</i><i className={['complete','partial'].includes(b.relationships)?'done':''}>③ 认识伙伴</i></span></>:<small>{a.speciesLabel}{a.isCustom&&<em className="custom-species-tag">自创物种</em>} · {a.habitat} · Lv.{a.level} · {affinityLabel(affinities[a.id]||0)} {affinities[a.id]||0} 点</small>}{!pending&&<span className="mini-stats"><label>饱食 <meter min="0" max="100" low={35} value={a.satiety}/></label><label>心情 <meter min="0" max="100" low={35} value={(a as any).mood ?? a.affection}/></label>{a.satiety<35&&<em>饿了</em>}</span>}</span>{failed&&<button className="btn small" onClick={e=>{e.stopPropagation();api.retryBirth(a.id,deviceId).then(()=>{showToast('已重新排队');refresh()}).catch(e=>showToast(e.message))}}>重试</button>}{!pending&&<i>打开面板 →</i>}{mayRelease(a)&&<ReleaseButton animal={a} onRelease={requestRelease}/>}</div>})}</>}</section>}

      {view === 'graph' && <RelationshipGraph removedIds={farewellIds} focusId={graphFocus} onAnimal={setPanelId}/>}

      {view === 'draw' && (
        <section className="panel birth-flow">
          <h2>画一个新朋友</h2>
          <div className="stepper"><span className={drawStep==='draw'?'active':'done'}>① 画画</span><span className={drawStep==='info'?'active':''}>② 起名选种</span><span>③ 入园</span></div>
          <p className="hint">园长会从你的画里认识它的性格。</p>
          <div hidden={drawStep !== 'draw'}><DrawPad key={drawingKey} draft={drawDraft} onDraftChange={setDrawDraft} onNotice={showToast} onDone={(d) => { setImageData(d); setDrawStep('info') }} /></div>
          {drawStep === 'info' && <div className="info-form">
            <aside className="drawing-preview"><img src={imageData} alt="你的画" className="preview"/><p>地图里约这么大</p><img src={imageData} alt="地图尺寸参照" width="48" height="48"/><p>入园后它会探索、交朋友；你可以随时来照顾它。</p></aside>
            <label>给它起个名字
              <span className="name-row"><input value={petName} onChange={(e) => setPetName(e.target.value)} placeholder="例如：唧唧" maxLength={20}/><button className={randomPetName?'btn active':'btn'} onClick={()=>{const names=['圆圆','小柚','团团','阿栗','绒绒','星星','豆包','小溪'];setPetName(names[Math.floor(Math.random()*names.length)]);setRandomPetName(false)}}>🎲 随机名字</button></span>
            </label>
            <div className="species-picker" role="group" aria-label="选择物种">
              <h3>按栖息地选种</h3><small>彩色圆点代表物种所属栖息地</small>
              {HABITATS.map(h=><div className="species-group" key={h}><b>{h}</b><div className="species-grid">{speciesCatalog.predefined.filter(s=>s.habitat===h).map(s=><button type="button" key={s.id} className={`species-chip ${speciesMode==='preset'&&speciesKey===s.id?'on':''}`} onClick={()=>{setSpeciesMode('preset');setSpeciesKey(s.id);setCustomSpeciesName('')}}><i style={{background:s.color}}/>{s.label}</button>)}</div></div>)}
              {speciesCatalog.custom.length>0&&<><h3>大家发明的物种</h3><div className="species-grid custom-species-grid">{speciesCatalog.custom.map(s=><button type="button" key={s.id} className={`species-chip ${speciesMode==='custom'&&customSpeciesName===s.label&&speciesKey===s.id?'on':''}`} onClick={()=>{setSpeciesMode('custom');setSpeciesKey(s.id);setCustomSpeciesName(s.label)}}>{s.label}<small>×{s.usageCount}</small></button>)}</div></>}
              <label>自己发明一个<input maxLength={12} value={customSpeciesName} placeholder="最多 12 个字" onChange={e=>{setCustomSpeciesName(e.target.value);setSpeciesMode(e.target.value.trim()?'custom':'');setSpeciesKey('')}}/></label>
              <button type="button" className={`species-chip guess ${speciesMode==='ai'?'on':''}`} onClick={()=>{setSpeciesMode('ai');setSpeciesKey('');setCustomSpeciesName('')}}>✨ 让园长猜（园长看画猜物种）</button>
            </div>
            {!user&&<label>画师昵称（署名用）<input value={nickname} onChange={(e)=>{setNick(e.target.value);setNickname(e.target.value)}} placeholder="访客"/></label>}
            <p className="submit-note">提交后它会自己出生，约 1–3 分钟后入园；进度在「我的动物」里看。</p>
            {reviewErr&&<p className="err">{reviewErr}</p>}
            <div className="row"><button className="btn" disabled={submittingBirth} onClick={()=>setDrawStep('draw')}>← 回去重画</button><button className="btn primary" disabled={submittingBirth} onClick={startBirth}>{submittingBirth?'正在提交…':'提交入园'}</button></div>
          </div>}
          {drawStep === 'birth' && <div className="birth-progress"><img src={imageData} alt="正在出生的动物" className="preview"/><h3>{birthName?`${birthName} 正在来到动物园…`:'园长正在认识它…'}</h3>{[
            ['analysis_status','分析画面与性格','正在分析它的样子和性格…'],['frames_status','生成动作图','正在为它生成动作图…'],['relationships_status','认识园中伙伴','正在判断它和大家的关系…']
          ].map(([key,label,waiting])=>{const status=(birthStatus as any)?.[key]||'pending';const done=status==='complete'||status==='partial';return <div className={`birth-step ${done?'done':status==='running'?'running':''}`} key={key}><span>{done?'✓':status==='running'?'◌':'○'}</span><div><b>{label}</b><small>{done?'完成':waiting}</small></div></div>})}{birthStatus?.frames_status==='partial'&&birthId&&<button className="btn small" onClick={()=>api.retryFrames(birthId,deviceId)}>重试缺少的动作图</button>}</div>}
        </section>
      )}

      {mapVisible && (
        <>
          {!stateData&&animals.length===0?<section className="zoo-map-panel map-loading"><div className="loading-skeleton"><span/>正在打开动物园…</div></section>:<section className="zoo-map-panel">
            <div className="map-heading">
              <div><h2>动物园大地图</h2><p>12 个区域 · 6 个栖息地，点采集点拿食物，点动物看档案。</p></div>
              <span className="map-inventory">🎒 背包 {inventoryTotal}</span>
            </div>
            <ZooMap affinities={affinities} animals={animals} sources={stateData?.sources || {}} mapSources={MAP_SOURCES} sourcePositions={SOURCE_POSITIONS}
              positions={posRef} phase={phase} time={zooTime.time} phaseLabel={zooTime.label} flashHabitat={flashHabitat} flash={flash} birthId={birthId}
              controlled={controlled} speech={speech} intents={intents} frameFor={frameFor} onAnimal={onAnimalClick} onCollect={collect}
              habitatRef={(name,node)=>{habitatRefs.current[name]=node}} feedStation={<aside className="feed-station" aria-label="饲料站">
                <img src={scene('decor-feed-station.png')} alt=""/><strong>饲料站</strong><div>{FEED_STATION_SOURCES.map(source=>{const stock=stateData?.sources?.[source.id]?.stock??0;return <button key={source.id} className={stock<1?'empty-source':''} onClick={()=>collect(source)}>{source.emoji}<b>×{stock}</b></button>})}</div>
              </aside>}/>
            <p className="hint map-help">点动物看档案；点食物采集点直接放进背包。{controlled ? ' 正在手动控制动物：WASD/方向键移动，空格跳。' : ''}</p>
          </section>}
          <div className="below-map">{panelId===null&&<div className="broadcast"><img src="/scenes/keeper-portrait.webp" alt="园长"/><span>{broadcast}</span></div>}{recentArtists.length>0&&<div className="artists">最近来过的画师：{recentArtists.join('、')}</div>}</div>
          {customSpecies.length > 0 && <section className="panel custom-summary"><h2>自创种类（{customSpecies.length}）</h2>{customSpecies.map((c) => <div key={c.id} className="task"><span>✨ {c.label}（{c.kind === 'plant' ? '植物' : '动物'}{c.habitat?` · 住${c.habitat}`:''}）</span><span>{c.description}</span></div>)}</section>}
        </>
      )}

      {panelId !== null && animals.find(a=>a.id===panelId) && <AnimalPanel canRelease={mayRelease(animals.find(a=>a.id===panelId)!)} onRelease={requestRelease} animal={animals.find(a=>a.id===panelId)!} deviceId={deviceId} nickname={nickname} inventory={inventory} notify={showToast} onChanged={refresh} onAnimal={setPanelId} onClose={()=>setPanelId(null)} onGraph={(id)=>{setPanelId(null);setGraphFocus(id);setView('graph')}}/>}
      {releaseTarget && <ReleaseDialog animal={releaseTarget} guest={!user} busy={releaseBusy} error={releaseError} onCancel={()=>setReleaseTarget(null)} onConfirm={confirmRelease}/>}
      {showLogin && <LoginModal message={loginMessage} onClose={()=>{setShowLogin(false);setLoginMessage('');if(location.pathname==='/login')history.replaceState(null,'','/')}} onSuccess={loggedIn}/>}
      {toast && <div className="toast" role="status">{toast}</div>}
      <nav className="mobile-nav"><button className={mapVisible?'active':''} onClick={()=>setView('zoo')}>🗺️<span>地图</span></button><button className={view==='draw'?'active':''} onClick={()=>setView('draw')}>✏️<span>画画</span></button><button className={view==='mine'?'active':''} onClick={()=>setView('mine')}>🐾<span>我的</span></button><button className={view==='graph'?'active':''} onClick={()=>setView('graph')}>🕸️<span>图谱</span></button></nav>
      <footer>
        <div>涂鸦动物园 · 画画、评分、喂食、一起玩 · <a href="/privacy" onClick={e=>{e.preventDefault();setView('privacy')}}>隐私说明</a></div>
        {visitStats && <div className="visit-stats">总访问量 {visitStats.total_visits.toLocaleString()} · 今日访问 {visitStats.today_visits.toLocaleString()}</div>}
      </footer>
    </div>
  )
}
