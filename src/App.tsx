import { useEffect, useRef, useState, useCallback } from 'react'
import DrawPad from './DrawPad'
import AnimalPanel from './AnimalPanel'
import RelationshipGraph from './RelationshipGraph'
import { api, authApi, getAccessToken, getDeviceId, getGuestSessionId, getNickname, setNickname, getThemePref, setThemePref, isDarkTheme, trackVisit, ApiError, type User, type VisitStats, type ThemePref, type BirthStatus } from './api'
import { AdminLogin, AdminPage, LoginModal, OAuthCallback, PrivacyPage, ProfilePage, logout } from './AuthUI'
import {
  SPECIES, HABITATS, HABITAT_GROUND, HABITAT_TREE, PREDATORS, areFriends, isPreyOf,
  ACHIEVEMENTS, badgesFor, FOODS, FOOD_MAP, SUPPLEMENT_FOODS, dietFor, dietLabel, foodEffectFor,
  sourcesForHabitat, FEED_STATION_SOURCES, type Animal, type CustomSpecies, type FoodSourceDef,
} from './data'

interface Pos { x: number; y: number; tx: number; ty: number; scaredUntil: number; sleeping: boolean; jumping: boolean; dir: number }
interface StateData {
  apples: number; inventory: Record<string, number>
  tasks: { id: string; label: string; target: number; progress: number; claimed: boolean }[]
  achievements: string[]; trees: Record<string, { apples: number }>
  sources: Record<string, { stock: number }>; keeperPoints: number
}
interface Review { score: number; verdict: string; comment: string; suggestion: string; passed: boolean }

const BROADCASTS = [
  '园长：今天的阳光真好，动物们都出来晒太阳啦！',
  '园长：饿肚子的动物要喂它爱吃的食物哦，点栖息地里的食物来源就能采集。',
  '园长：新朋友入园时，记得去给它打个分吧！',
  '园长：晚上园区会亮起灯，萤火虫也会出来，记得来看看夜景呀！',
]

const scene = (name: string) => `/img/zoo-images/scenes/${name}`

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
  const [habitat, setHabitat] = useState<string>('林地')
  const [view, setView] = useState<View>(() => viewFromPath(window.location.pathname))
  const [visitStats, setVisitStats] = useState<VisitStats | null>(null)
  useEffect(() => {
    if (getAccessToken()) authApi.me().then(u => { setUser(u); setNick(u.nickname) }).catch(() => setUser(null))
    const authChange = () => { if (!getAccessToken()) setUser(null) }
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
  const [sseStatus, setSseStatus] = useState<'connecting' | 'live' | 'retrying'>('connecting')
  const [flash, setFlash] = useState(0)
  const [selected, setSelected] = useState<Animal | null>(null)
  const [controlled, setControlled] = useState<number | null>(null)
  const [feedMode, setFeedMode] = useState(false)
  const [feedFood, setFeedFood] = useState('apple')
  const [modalFood, setModalFood] = useState('apple')
  const [toast, setToast] = useState('')
  const [broadcast, setBroadcast] = useState(BROADCASTS[0])
  const [showTasks, setShowTasks] = useState(false)
  const [showAch, setShowAch] = useState(false)
  const [showBoard, setShowBoard] = useState(false)
  const [themePref, setThemePrefState] = useState<ThemePref>(getThemePref)
  const dark = isDarkTheme(themePref)

  // draw flow
  const [drawStep, setDrawStep] = useState<'draw' | 'info' | 'birth'>('draw')
  const [imageData, setImageData] = useState('')
  const [petName, setPetName] = useState('')
  const [randomPetName, setRandomPetName] = useState(false)
  const [reviewErr, setReviewErr] = useState('')
  const [birthId, setBirthId] = useState<number | null>(null)
  const [birthName, setBirthName] = useState('')
  const [birthHabitat, setBirthHabitat] = useState('林地')
  const [birthStatus, setBirthStatus] = useState<BirthStatus | null>(null)

  const posRef = useRef<Record<number, Pos>>({})
  const stageRef = useRef<HTMLElement | null>(null)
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
  const [speech, setSpeech] = useState<Record<number, string>>({})

  const customFriends = useCallback(() => {
    const m: Record<string, string[]> = {}
    for (const c of customSpecies) m[c.id] = c.friendlyWith || []
    return m
  }, [customSpecies])

  const refresh = useCallback(async () => {
    try {
      const d = await api.list(deviceId) as { animals: Animal[]; customSpecies: CustomSpecies[]; recentArtists: string[]; keeperBoard: { nickname: string; points: number }[]; popular: Animal[] }
      setAnimals(d.animals); setCustomSpecies(d.customSpecies || []); setRecentArtists(d.recentArtists); setKeeperBoard(d.keeperBoard); setPopular(d.popular)
    } catch { /* offline: keep old list */ }
    try {
      const s = await api.state(deviceId) as StateData & { newAchievements?: string[] }
      if (s.newAchievements?.length) {
        const names = ACHIEVEMENTS.filter((a) => s.newAchievements!.includes(a.id)).map((a) => a.label)
        if (names.length) showToast(`解锁成就：${names.join('、')}！`)
      }
      setStateData(s)
    } catch { /* ignore */ }
  }, [deviceId])

  useEffect(() => { refresh() }, [refresh, user])
  useEffect(() => { const t = setInterval(refresh, 30000); return () => clearInterval(t) }, [refresh])
  const hasGuestAnimal = animals.some(a => a.isMine && a.guestCreated)
  useEffect(() => {
    if (!hasGuestAnimal || user) return
    api.heartbeat().catch(() => {})
    const t = setInterval(() => api.heartbeat().catch(() => {}), 30000)
    const end = () => navigator.sendBeacon('/api/guest/session-end', new Blob([JSON.stringify({ guestSessionId: getGuestSessionId() })], { type: 'application/json' }))
    window.addEventListener('beforeunload', end)
    return () => { clearInterval(t); window.removeEventListener('beforeunload', end) }
  }, [hasGuestAnimal, user])
  useEffect(() => {
    const es = new EventSource('/api/world/stream')
    es.onopen = () => setSseStatus('live')
    es.onerror = () => setSseStatus('retrying')
    es.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data)
        const id = Number(event.actor_id || event.target_id)
        if (id) {
          if (event.action) actionRef.current[id] = String(event.action).replace(/^settle_/, '')
          if (event.speech) { setSpeech((old) => ({ ...old, [id]: event.speech })); window.setTimeout(() => setSpeech((old) => { const next={...old}; delete next[id]; return next }), 8000) }
          const position = event.delta?.position
          if (position && posRef.current[id]) { posRef.current[id].x = Number(position.x); posRef.current[id].y = Number(position.y) }
          if (event.action === 'feed' || event.action === 'visitor_feed' || event.action === 'settle_feed_main') eatingUntilRef.current[id] = Date.now() + 6000
        }
        if (event.speech) setBroadcast(`园区现场：${event.speech}`)
        if (event.type === 'animal_removed') { const removed=Number(event.animalId); setAnimals(old=>old.filter(a=>a.id!==removed)); refresh() }
        if (event.type === 'animal_released') refresh()
        if (event.action?.startsWith('settle_') || event.action?.startsWith('visitor_')) refresh()
        setTick((t) => t + 1)
      } catch { /* EventSource reconnects automatically */ }
    }
    return () => es.close()
  }, [refresh])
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
    const f = a.frames
    if (!f) return a.imageUrl
    const now = Date.now()
    if (f.eat && ((eatingUntilRef.current[a.id] || 0) > now || (actionRef.current[a.id] || '').includes('feed'))) return f.eat
    if (f.sleep && (actionRef.current[a.id] === 'sleep' || (dark && now - (lastMoveRef.current[a.id] || 0) > 20000))) return f.sleep
    if ((f.walk1 || f.walk2) && movingRef.current[a.id]) {
      return tick % 2 === 0 ? (f.walk1 || (f.walk2 as string)) : (f.walk2 || (f.walk1 as string))
    }
    return a.imageUrl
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
  function stagePx(): { w: number; h: number } {
    const r = stageRef.current?.getBoundingClientRect()
    return { w: r?.width || 800, h: r?.height || 520 }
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
      const shown = animals.filter((a) => a.habitat === habitat)
      const { w: sw, h: sh } = stagePx()
      const friends = customFriends()
      for (const a of shown) {
        let p = posRef.current[a.id]
        if (!p) {
          p = posRef.current[a.id] = { x: 10 + Math.random() * 70, y: 10 + Math.random() * 55, tx: 50, ty: 30, scaredUntil: 0, sleeping: false, jumping: false, dir: 1 }
        }
        // Plants stay rooted where they were planted.
        if (a.customKind === 'plant') continue
        // random new target
        if (Math.hypot(p.tx - p.x, p.ty - p.y) < 3 || Math.random() < 0.05) {
          p.tx = 5 + Math.random() * 80; p.ty = 5 + Math.random() * 60
        }
        let speed = a.satiety < 30 ? 0.7 : 1.6
        // hungry: head to the tree
        const treeId = HABITAT_TREE[a.habitat]
        if (a.satiety < 30 && treeId) { p.tx = 78; p.ty = 12; speed = 1.2 }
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
      separatePositions(shown, sw, sh)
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
      setTick((t) => t + 1)
    }, 700)
    return () => clearInterval(t)
  }, [animals, habitat, deviceId, nickname, refresh, customFriends])

  // ---- keyboard control ----
  useEffect(() => {
    if (controlled == null) return
    const h = (e: KeyboardEvent) => {
      const p = posRef.current[controlled]
      if (!p) return
      const k = e.key.toLowerCase()
      const { w, h } = stagePx()
      const list = animals.filter((a) => a.habitat === habitat)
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
    if (!randomPetName && !petName.trim()) { showToast('先给动物起名，或点随机名字'); return }
    setReviewErr(''); setDrawStep('birth'); setBirthStatus(null)
    try {
      const result = await api.analyze(imageData, petName.trim(), randomPetName, deviceId, nickname)
      setBirthId(result.animalId); setBirthName(result.name); setBirthHabitat(result.habitat)
      setBirthStatus({ animal_id: result.animalId, analysis_status: result.birth.analysis, frames_status: result.birth.frames, relationships_status: result.birth.relationships })
    } catch (e) {
      const message = e instanceof Error ? e.message : '入园分析失败'
      setReviewErr(message); setDrawStep('info')
      if (e instanceof ApiError && e.status === 403 && message.includes('游客')) { setLoginMessage(message); setShowLogin(true) }
    }
  }

  useEffect(() => {
    if (drawStep !== 'birth' || !birthId) return
    let stopped = false
    let timer = 0
    const check = async () => {
      try {
        const status = await api.birth(birthId)
        if (stopped) return
        setBirthStatus(status)
        const done = status.frames_status === 'complete' && ['complete', 'partial'].includes(status.relationships_status)
        if (done) {
          await refresh(); setHabitat(birthHabitat); setFlash(Date.now())
          showToast(`${birthName} 出生啦！动作和关系都准备好了`)
          timer = window.setTimeout(() => { setView('zoo'); setDrawStep('draw'); setImageData(''); setPetName(''); setRandomPetName(false) }, 1200)
          return
        }
      } catch { /* transient errors are retried */ }
      timer = window.setTimeout(check, 2500)
    }
    check()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [drawStep, birthId, birthName, birthHabitat, refresh])

  async function onAnimalClick(a: Animal) {
    if (feedMode) {
      await feedAnimal(a, feedFood)
      return
    }
    setSelected(a)
    const best = bestFoodFor(a)
    if (best) setModalFood(best)
  }

  async function feedAnimal(a: Animal, foodId: string) {
    setFeedMode(false)
    try {
      await api.event(a.id, 'feed', deviceId, nickname, foodId)
      const foodName = FOOD_MAP[foodId]?.label || foodId
      showToast(`已把${foodName}送给 ${a.name}，状态会实时更新`)
      if (a.customKind !== 'plant') {
        eatingUntilRef.current[a.id] = Date.now() + 6000
        setTick((t) => t + 1)
      }
      refresh()
    } catch (e) { showToast(e instanceof Error ? e.message : '喂食失败') }
  }

  async function rate(a: Animal, stars: number) {
    try {
      await api.rate(a.id, stars, deviceId, nickname)
      showToast(`给 ${a.name} 打了 ${stars} 星，+3 饲养员积分`)
      setSelected(null); refresh()
    } catch (e) { showToast(e instanceof Error ? e.message : '打分失败') }
  }

  async function interact(a: Animal, action: 'feed' | 'play' | 'soothe') {
    try {
      if (action === 'feed') { await feedAnimal(a, modalFood); setSelected(null); return }
      if (action === 'play') await api.event(a.id, 'call', deviceId, nickname)
      else await api.event(a.id, 'soothe', deviceId, nickname)
      showToast(action === 'soothe' ? `已安抚 ${a.name}` : `已呼唤 ${a.name} 一起玩`)
    } catch (e) { showToast(e instanceof Error ? e.message : '操作失败') }
  }

  async function collect(source: FoodSourceDef) {
    try {
      const d = await api.collectFood(deviceId, source.id) as { foodLabel: string }
      showToast(`采到 1 个${d.foodLabel}！`)
      refresh()
    } catch (e) { showToast(e instanceof Error ? e.message : '采集失败') }
  }

  async function claim(taskId: string) {
    try {
      await api.claimTask(deviceId, taskId)
      showToast('领取成功，+3 食物（苹果、青草、种子各 1）！')
      refresh()
    } catch (e) { showToast(e instanceof Error ? e.message : '领取失败') }
  }

  async function loggedIn(u: User) {
    setUser(u); setNick(u.nickname); setNickname(u.nickname)
    try { await api.adoptGuest(deviceId) } catch { /* adoption may legitimately find nothing */ }
    await refresh()
  }

  const shown = animals.filter((a) => a.habitat === habitat)
  const treeId = HABITAT_TREE[habitat]
  const treeStock = treeId && stateData?.sources ? stateData.sources['apple-tree']?.stock ?? 0 : 0
  const inventory = stateData?.inventory || {}
  const inventoryTotal = Object.values(inventory).reduce((s, v) => s + v, 0)
  const habitatSources = sourcesForHabitat(habitat)

  return (
    <div className="app">
      <header>
        <h1>涂鸦动物园</h1>
        <p className="sub">大家一起画的动物园 · 每一笔都会长成有性格、有关系的生命 <span className={`live ${sseStatus}`}>● {sseStatus === 'live' ? '世界实时连接' : sseStatus === 'retrying' ? '正在重连' : '正在连接'}</span></p>
        <div className="topbar">
          <button className={view === 'zoo' ? 'btn primary' : 'btn'} onClick={() => setView('zoo')}>逛园区</button>
          <button className={view === 'map' ? 'btn primary' : 'btn'} onClick={() => setView('map')}>园区地图</button>
          <button className={view === 'graph' ? 'btn primary' : 'btn'} onClick={() => { setGraphFocus(null); setView('graph') }}>关系图谱</button>
          <button className={view === 'mine' ? 'btn primary' : 'btn'} onClick={() => setView('mine')}>我的动物</button>
          <button className={view === 'draw' ? 'btn primary' : 'btn'} onClick={() => setView('draw')}>画动物入园</button>
          <button className={feedMode ? 'btn active' : 'btn'} onClick={() => { setFeedMode(!feedMode); if (!feedMode) { const first = FOODS.find((f) => (inventory[f.id] || 0) > 0); if (first) setFeedFood(first.id) } }}>
            🎒 食物 ×{inventoryTotal}{feedMode ? `（喂：${FOOD_MAP[feedFood]?.emoji || ''}${FOOD_MAP[feedFood]?.label || ''}，点一只动物）` : ''}
          </button>
          <button className="btn" onClick={() => setShowTasks(!showTasks)}>今日任务</button>
          <button className="btn" onClick={() => setShowAch(!showAch)}>成就墙</button>
          <button className="btn" onClick={() => setShowBoard(!showBoard)}>饲养员榜</button>
          <button className="btn" onClick={cycleTheme} title="点一下切换：跟随系统 / 夜间 / 白天">{themeLabel}</button>
          {!user && <button className="btn primary" onClick={() => setShowLogin(true)}>登录</button>}
          {user ? <div className="account-menu" ref={accountRef}><button className="account-trigger" onClick={()=>setAccountOpen(!accountOpen)}>{user.avatar_url||user.avatarUrl?<img src={user.avatar_url||user.avatarUrl||''} alt=""/>:<span>{user.nickname.slice(0,1)}</span>}<b>{user.nickname}</b></button>{accountOpen&&<div className="account-dropdown"><button onClick={()=>{setView('profile');setAccountOpen(false)}}>个人信息</button>{user.role==='admin'&&<button onClick={()=>{setView('admin');setAccountOpen(false)}}>管理后台</button>}<button onClick={logout}>退出登录</button></div>}</div> : <label className="nick">我是 <input value={nickname} onChange={(e) => { setNick(e.target.value); setNickname(e.target.value) }} placeholder="访客" /></label>}
        </div>
        {feedMode && (
          <div className="food-strip">
            <span>选一种食物喂：</span>
            {FOODS.filter((f) => (inventory[f.id] || 0) > 0).map((f) => (
              <button key={f.id} className={feedFood === f.id ? 'food-chip on' : 'food-chip'} onClick={() => setFeedFood(f.id)}>
                {f.emoji}{f.label} ×{inventory[f.id]}
              </button>
            ))}
            {inventoryTotal === 0 && <span>背包是空的，去栖息地里采集吧！</span>}
          </div>
        )}
        {recentArtists.length > 0 && (
          <div className="artists">最近来过的画师：{recentArtists.join('、')}</div>
        )}
        <div className="broadcast"><img src={`/img/zoo-images/scenes/keeper-portrait.png`} alt="园长" /><span>{broadcast}</span></div>
      </header>

      {showTasks && stateData && (
        <section className="panel">
          <h2>今日任务（每天刷新，完成领 +3 食物：苹果、青草、种子各 1）</h2>
          {stateData.tasks.map((t) => (
            <div key={t.id} className="task">
              <span>{t.label}：{t.progress}/{t.target}</span>
              {t.claimed ? <span>已领取</span> : (
                <button className="btn small" disabled={t.progress < t.target} onClick={() => claim(t.id)}>领取 +3 食物</button>
              )}
            </div>
          ))}
        </section>
      )}
      {showAch && stateData && (
        <section className="panel">
          <h2>成就墙（{stateData.achievements.length}/9）</h2>
          <div className="ach-grid">
            {ACHIEVEMENTS.map((a) => (
              <div key={a.id} className={stateData.achievements.includes(a.id) ? 'ach on' : 'ach'}>
                <b>{stateData.achievements.includes(a.id) ? '★ ' : '☆ '}{a.label}</b><span>{a.desc}</span>
              </div>
            ))}
          </div>
        </section>
      )}
      {showBoard && (
        <section className="panel">
          <h2>本周饲养员榜（喂对主食+5、辅食+3、安抚+4、打分+3）</h2>
          {keeperBoard.length === 0 ? <p>本周还没有饲养员积分，快来喂动物吧！</p> : keeperBoard.map((k, i) => (
            <div key={k.nickname} className="task"><span>{i + 1}. {k.nickname}</span><span>{k.points} 分</span></div>
          ))}
          <h3>最受欢迎（至少 3 人评过）</h3>
          {popular.length === 0 ? <p>还没有动物攒够 3 个评分。</p> : popular.map((a) => (
            <div key={a.id} className="task"><span>{a.name}（{a.speciesLabel}）</span><span>★ {a.ratingAvg}（{a.ratingCount} 人）</span></div>
          ))}
        </section>
      )}

      {view === 'profile' && <ProfilePage user={user} onUser={setUser} onAnimal={setPanelId}/>}
      {view === 'admin-login' && <AdminLogin onSuccess={loggedIn}/>}
      {view === 'admin' && <AdminPage user={user}/>}
      {view === 'privacy' && <PrivacyPage/>}
      {view === 'oauth-github' && <OAuthCallback provider="github" onSuccess={loggedIn}/>}
      {view === 'oauth-google' && <OAuthCallback provider="google" onSuccess={loggedIn}/>}

      {view === 'map' && (
        <section className="panel mapview">
          <h2>园区地图 · 点一个区域跳过去</h2>
          <div className="mapwrap">
            <img src={`/img/zoo-images/scenes/park-map.png`} alt="园区全景地图" />
            {HABITATS.map((h, i) => (
              <button key={h} className="mapbtn" style={{ left: `${8 + (i % 3) * 32}%`, top: `${12 + Math.floor(i / 3) * 38}%` }}
                onClick={() => { setHabitat(h); setView('zoo'); setFlash(Date.now()) }}>{h}</button>
            ))}
          </div>
          <div className="mapsign"><img src={scene('decor-sign.png')} alt="木牌" /><span>入口售票亭旁边的地图牌也是这张图哦</span></div>
          {customSpecies.length > 0 && (
            <div>
              <h3>自创种类（{customSpecies.length}）</h3>
              {customSpecies.map((c) => (
                <div key={c.id} className="task"><span>✨ {c.label}（{c.kind === 'plant' ? '植物' : '动物'} · 住{c.habitat}）</span><span>{c.description}</span></div>
              ))}
            </div>
          )}
        </section>
      )}

      {view === 'mine' && <section className="panel"><h2>我的动物</h2>{!user&&animals.some(a=>a.isMine&&a.guestCreated)&&<div className="guest-banner">登录后可永久保存并管理它；不登录的话，你离开后它会留在动物园里，但不再属于你。 <button onClick={()=>setShowLogin(true)}>登录</button></div>}{!user&&animals.some(a=>a.claimable)&&<div className="guest-banner">你的游客动物还住在动物园里，登录即可认领它。 <button onClick={()=>setShowLogin(true)}>登录认领</button></div>}{animals.filter(a=>a.isMine).length===0?<p>{user?'账号里还没有动物。':'这次访问还没有属于你的动物。'}</p>:animals.filter(a=>a.isMine).map(a=><button className="my-animal" key={a.id} onClick={()=>setPanelId(a.id)}><img src={a.imageUrl} alt={a.name}/><span><b>{a.name} {a.guestCreated&&!a.guestReleased&&<em className="guest-tag">游客</em>}</b><small>{a.speciesLabel} · {a.habitat} · Lv.{a.level}</small></span><i>打开面板 →</i></button>)}</section>}

      {view === 'graph' && <RelationshipGraph focusId={graphFocus} onAnimal={(id)=>{const a=animals.find(x=>x.id===id);if(a)setSelected(a)}}/>}

      {view === 'draw' && (
        <section className="panel birth-flow">
          <h2>画一个新朋友</h2>
          <p className="hint">不用选种类，也没有分数门槛。园长会从你的画里认识它。</p>
          {drawStep === 'draw' && <DrawPad onDone={(d) => { setImageData(d); setDrawStep('info') }} />}
          {drawStep === 'info' && <div className="info-form">
            <img src={imageData} alt="你的画" className="preview" />
            <label>给它起个名字
              <span className="name-row"><input value={petName} disabled={randomPetName} onChange={(e) => setPetName(e.target.value)} placeholder="例如：唧唧" maxLength={20}/><button className={randomPetName?'btn active':'btn'} onClick={()=>{setRandomPetName(!randomPetName);if(!randomPetName)setPetName('')}}>🎲 随机名字</button></span>
            </label>
            <label>你的昵称 <input value={nickname} onChange={(e)=>{setNick(e.target.value);setNickname(e.target.value)}} placeholder="访客"/></label>
            {reviewErr&&<p className="err">{reviewErr}</p>}
            <div className="row"><button className="btn" onClick={()=>setDrawStep('draw')}>回去重画</button><button className="btn primary" onClick={startBirth}>让它出生</button></div>
          </div>}
          {drawStep === 'birth' && <div className="birth-progress"><img src={imageData} alt="正在出生的动物" className="preview"/><h3>{birthName?`${birthName} 正在来到动物园…`:'园长正在认识它…'}</h3>{[
            ['analysis_status','分析画面与性格','正在分析它的样子和性格…'],['frames_status','生成动作图','正在为它生成动作图…'],['relationships_status','认识园中伙伴','正在判断它和大家的关系…']
          ].map(([key,label,waiting])=>{const status=(birthStatus as any)?.[key]||'pending';const done=status==='complete'||status==='partial';return <div className={`birth-step ${done?'done':status==='running'?'running':''}`} key={key}><span>{done?'✓':status==='running'?'◌':'○'}</span><div><b>{label}</b><small>{done?'完成':waiting}</small></div></div>})}{birthStatus?.frames_status==='partial'&&birthId&&<button className="btn small" onClick={()=>api.retryFrames(birthId)}>重试缺少的动作图</button>}</div>}
        </section>
      )}

      {view === 'zoo' && (
        <>
          <nav className="habitats">
            {HABITATS.map((h) => (
              <button key={h} className={habitat === h ? 'btn primary' : 'btn'} onClick={() => setHabitat(h)}>
                {h}（{animals.filter((a) => a.habitat === h).length}）
              </button>
            ))}
          </nav>

          <section className="plaza">
            <img src={scene('decor-fountain.png')} alt="喷泉" className="decor" />
            <div className="plaza-text"><b>中心广场</b><span>喷泉 · 长椅 · 花坛 · 环形小路</span></div>
            <img src={scene('decor-flowerbed.png')} alt="花坛" className="decor" />
            <img src={scene('decor-bench.png')} alt="长椅" className="decor" />
            <img src={scene('decor-ticket.png')} alt="售票亭" className={`decor ${dark ? 'lit' : ''}`} />
            <img src={scene('decor-mushroom.png')} alt="蘑菇丛" className="decor" />
            <img src={scene('decor-sign.png')} alt="木牌" className="decor" />
          </section>

          <section ref={stageRef} className={`stage ${flash ? 'flash' : ''} ${dark ? 'night-stage' : ''}`} key={habitat + flash}
            style={{ backgroundImage: `url(${HABITAT_GROUND[habitat]})` }}>
            <StageDecor habitat={habitat} dark={dark} />
            {dark && (
              <div className="night-overlay" aria-hidden>
                <div className="stars" />
                <div className="moon">🌕</div>
              </div>
            )}
            {habitat === '水池' && <img src={scene('decor-bridge.png')} alt="木桥" className="bridge" />}
            {treeId && (
              <button className="tree" style={{ left: '76%', top: '6%' }} onClick={() => collect({ id: 'apple-tree', label: '苹果树', food: 'apple', emoji: '🍎', habitats: [] })} title="点一下采 1 个苹果">
                <img src={scene('decor-apple-tree.png')} alt="苹果树" />
                <span>苹果 ×{treeStock}</span>
              </button>
            )}
            {shown.length === 0 && <p className="empty">{habitat}里还没有动物，快去画一只吧！</p>}
            {shown.map((a) => {
              const p = posRef.current[a.id] || { x: 20, y: 20, dir: 1, scaredUntil: 0, jumping: false, tx: 0, ty: 0 }
              const scared = Date.now() < p.scaredUntil
              const hungry = a.satiety < 30
              const isPlant = a.customKind === 'plant'
              return (
                <button key={a.id} className={`animal ${controlled === a.id ? 'controlled' : ''} ${p.jumping ? 'jump' : ''} ${isPlant ? 'plant' : ''}`}
                  style={{ left: `${p.x}%`, top: `${p.y}%` }}
                  onClick={() => onAnimalClick(a)} title={`${a.name}（${a.speciesLabel}）`}>
                  <img src={frameFor(a)} alt={a.name} style={{ transform: `scaleX(${p.dir})` }} />
                  <span className="aname">{isPlant ? '🌱 ' : ''}{a.name}{a.guestCreated && !a.guestReleased ? ' · 游客' : ''}{a.isCustom ? ' ✨自创' : ''}{a.specialApproval ? ' ★特批' : ''}</span>
                  {scared && !isPlant && <span className="badge scared">！受惊了</span>}
                  {hungry && <span className="badge hungry">{isPlant ? '💧渴了' : '🍎饿'}</span>}
                  {a.satiety >= 30 && !scared && <span className="mood">{a.level >= 2 ? '★' : ''}</span>}
                  {speech[a.id] && <span className="speech">{speech[a.id]}</span>}
                  <span className="sat">{satietyLabel(a)} {a.satiety}</span>
                </button>
              )
            })}
          </section>
          <p className="hint">
            点动物看档案；{controlled ? '正在手动控制一头动物：WASD/方向键移动，空格跳。' : '在档案里点“手动控制”就能用 WASD/方向键带它散步。'}
            {feedMode ? `喂食模式：已选 ${FOOD_MAP[feedFood]?.emoji || ''}${FOOD_MAP[feedFood]?.label || ''}，点一只动物喂它（喂对主食回满${'饱腹'}，喂错只回一点）。` : '点顶部“🎒 食物”进入喂食模式，先选食物再点动物。'}
          </p>

          <section className="panel sources">
            <h2>🍽️ {habitat}的食物来源 · 点一下采集 1 份（慢慢会再长出来）</h2>
            <div className="source-grid">
              {habitatSources.map((s) => {
                const stock = stateData?.sources?.[s.id]?.stock ?? 0
                const food = FOOD_MAP[s.food]
                return (
                  <div key={s.id} className="source-card">
                    {s.image ? <img src={s.image} alt={s.label} /> : <span className="source-emoji">{s.emoji}</span>}
                    <b>{s.label}</b>
                    <span>产出：{food?.emoji}{food?.label}</span>
                    <span>库存 ×{stock}</span>
                    <button className="btn small" disabled={stock < 1} onClick={() => collect(s)}>采集</button>
                  </div>
                )
              })}
            </div>
            <h3>🏪 饲料站（所有栖息地通用）</h3>
            <div className="source-grid">
              {FEED_STATION_SOURCES.map((s) => {
                const stock = stateData?.sources?.[s.id]?.stock ?? 0
                const food = FOOD_MAP[s.food]
                return (
                  <div key={s.id} className="source-card">
                    {s.image ? <img src={s.image} alt={s.label} /> : <span className="source-emoji">{s.emoji}</span>}
                    <b>{s.label}</b>
                    <span>产出：{food?.emoji}{food?.label}</span>
                    <span>库存 ×{stock}</span>
                    <button className="btn small" disabled={stock < 1} onClick={() => collect(s)}>采集</button>
                  </div>
                )
              })}
            </div>
            <p className="hint">背包：{FOODS.filter((f) => (inventory[f.id] || 0) > 0).map((f) => `${f.emoji}${f.label} ×${inventory[f.id]}`).join('、') || '空空如也，先去采集吧'}</p>
          </section>

          <section className="panel">
            <h2>{habitat}的动物（{shown.length}）</h2>
            {shown.map((a) => (
              <div key={a.id} className="animal-row">
                <img src={a.imageUrl} alt={a.name} />
                <div><b>{a.name}</b>{a.isCustom ? ' ✨自创' : ''} · {a.speciesLabel}{a.customKind === 'plant' ? '（植物）' : ''} · {a.artistName}画 · Lv.{a.level} · 亲密度 {a.affection}
                  <br />★ {a.ratingAvg ?? '暂无评分'}（{a.ratingCount} 人评过）· {satietyLabel(a)} {a.satiety}
                  <br /><span className="diet">爱吃：{dietLabel(a.species, a.customFoods)}</span></div>
                <button className="btn small" onClick={() => setSelected(a)}>档案</button>
                <button className="btn small" onClick={() => { const f = bestFoodFor(a); if (!f) { showToast('没有它爱吃的食物，先去采集吧'); return } feedAnimal(a, f) }}>{feedVerb(a)}</button>
              </div>
            ))}
          </section>
        </>
      )}

      {selected && (
        <div className="modal" onClick={() => setSelected(null)}>
          <div className="card" onClick={(e) => e.stopPropagation()}>
            <img src={selected.imageUrl} alt={selected.name} className="card-img" />
            <h2>{selected.name} <span className="lvl">Lv.{selected.level}</span>{selected.isCustom ? ' ✨自创' : ''}</h2>
            <p>种类：{selected.speciesLabel}{selected.customKind === 'plant' ? '（植物）' : ''} · 栖息地：{selected.habitat}</p>
            {selected.isCustom && selected.customDescription && <p>自创介绍：{selected.customDescription}</p>}
            <p>🍽️ 爱吃：{dietLabel(selected.species, selected.customFoods)}（喂对回满{satietyLabel(selected)}，苹果/蜂蜜是部分动物的辅食，只回 25 点）</p>
            <p>画师：{selected.artistName} · 入园：{new Date(selected.createdAt).toLocaleDateString()}</p>
            <p>园长评语（{selected.score} 分）：{selected.verdict} —— {selected.comment}</p>
            <p>建议：{selected.suggestion}</p>
            <p>评分：★ {selected.ratingAvg ?? '暂无'}（{selected.ratingCount} 人）{selected.myStars ? ` · 你打了 ${selected.myStars} 星` : ''}</p>
            <p>亲密度 {selected.affection} · 喂食 {selected.feedCount} 次 · 玩耍 {selected.playCount} 次</p>
            <p>徽章：{badgesFor(selected).join('、') || '暂无'}</p>
            <p>怕谁：{selected.customKind === 'plant' ? '植物不怕谁，也不会被捕食' : Object.keys(PREDATORS).filter((pr) => (PREDATORS[pr] || []).includes(selected.species)).map((pr) => SPECIES.find((s) => s.id === pr)?.label).join('、') || '谁都不怕'}</p>
            <p>好友：{selected.customKind === 'plant' ? '植物静静扎根，不一起玩' : SPECIES.filter((s) => s.id !== selected.species && areFriends(s.id, selected.species, customFriends())).map((s) => s.label).join('、') || (customSpecies.find((c) => c.id === selected.species)?.friendlyWith?.length ? customSpecies.find((c) => c.id === selected.species)!.friendlyWith.map((f) => SPECIES.find((s) => s.id === f)?.label).join('、') : '同种动物')}</p>
            {!selected.isMine && (
              <div className="stars">
                打分：{[1, 2, 3, 4, 5].map((s) => (
                  <button key={s} className={selected.myStars >= s ? 'star on' : 'star'} onClick={() => rate(selected, s)}>★</button>
                ))}
                {selected.myStars > 0 && <span>（每设备每只限一次）</span>}
              </div>
            )}
            {selected.isMine && <p><b>这是我画的动物</b> · <button className="btn small" onClick={()=>{setPanelId(selected.id);setSelected(null)}}>直达我的动物面板</button></p>}
            <label className="feed-pick">用哪种食物{selected.customKind === 'plant' ? '养护' : '喂'}？
              <select value={modalFood} onChange={(e) => setModalFood(e.target.value)}>
                {FOODS.map((f) => (
                  <option key={f.id} value={f.id} disabled={(inventory[f.id] || 0) < 1}>
                    {f.emoji}{f.label} ×{inventory[f.id] || 0}{foodEffectFor(selected.species, f.id, selected.customFoods) === 'main' ? '（爱吃）' : foodEffectFor(selected.species, f.id, selected.customFoods) === 'supplement' ? '（辅食）' : '（不爱吃）'}
                  </option>
                ))}
              </select>
            </label>
            <div className="row">
              <button className="btn" onClick={() => interact(selected, 'feed')}>{feedVerb(selected)}（1 {FOOD_MAP[modalFood]?.label || '食物'}）</button>
              {selected.customKind !== 'plant' && <button className="btn" onClick={() => interact(selected, 'play')}>一起玩</button>}
              {selected.customKind !== 'plant' && <button className="btn" onClick={() => interact(selected, 'soothe')}>安抚</button>}
              {selected.customKind !== 'plant' && <button className="btn" onClick={() => { setControlled(selected.id); setSelected(null); setView('zoo'); setHabitat(selected.habitat) }}>手动控制</button>}
              <button className="btn" onClick={() => setSelected(null)}>关闭</button>
            </div>
          </div>
        </div>
      )}

      {panelId !== null && <AnimalPanel animalId={panelId} deviceId={deviceId} onClose={()=>setPanelId(null)} onGraph={(id)=>{setPanelId(null);setGraphFocus(id);setView('graph')}}/>}
      {showLogin && <LoginModal message={loginMessage} onClose={()=>{setShowLogin(false);setLoginMessage('');if(location.pathname==='/login')history.replaceState(null,'','/')}} onSuccess={loggedIn}/>}
      {toast && <div className="toast">{toast}</div>}
      <footer>
        <div>涂鸦动物园 · 画画、评分、喂食、一起玩 · <a href="/privacy" onClick={e=>{e.preventDefault();setView('privacy')}}>隐私说明</a></div>
        {visitStats && <div className="visit-stats">总访问量 {visitStats.total_visits.toLocaleString()} · 今日访问 {visitStats.today_visits.toLocaleString()}</div>}
      </footer>
    </div>
  )
}
