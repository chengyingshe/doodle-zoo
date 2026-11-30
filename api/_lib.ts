// Shared types + storage layer for the doodle-zoo serverless API.
// Storage: Supabase Postgres (project doodle-zoo) when SUPABASE_URL and
// SUPABASE_SERVICE_ROLE_KEY are set, otherwise a local JSON file under
// data/ (local dev only). Images still live on Vercel Blob (storeImage).
//
// Why Supabase instead of the old Blob JSON file: the DB used to be one
// Blob file (db/zoo.json, later versioned db/zoo-<ts>-<rand>.json) read
// through the Blob CDN, which caches for up to 5 minutes. A write could
// stay invisible to other requests, and a read-modify-write in that window
// (notably GET /api/state, called on load and every 30s) overwrote new
// writes with a stale snapshot — permanently deleting animals admitted
// minutes earlier (2026-11-30 bug, fixed by versioning, then fully fixed
// by moving to Postgres). Postgres reads are strongly consistent, so a
// write is visible to the very next request; no versioning is needed.
// Note: read-modify-write still has a theoretical race under concurrent
// writes; traffic here is tiny and low concurrency, so this is acceptable
// (see README).
import { put } from '@vercel/blob'
import { promises as fs } from 'fs'
import path from 'path'

// ---------------- foods & diets (shared with src/data.ts — keep in sync) ----------------
export interface Food { id: string; label: string; emoji: string }
export const FOODS: Food[] = [
  { id: 'meat', label: '肉', emoji: '🍖' },
  { id: 'fish', label: '鱼', emoji: '🐟' },
  { id: 'bone', label: '肉骨头', emoji: '🦴' },
  { id: 'carrot', label: '胡萝卜', emoji: '🥕' },
  { id: 'grass', label: '青草', emoji: '🌱' },
  { id: 'leaf', label: '树叶', emoji: '🍃' },
  { id: 'berry', label: '浆果', emoji: '🫐' },
  { id: 'banana', label: '香蕉', emoji: '🍌' },
  { id: 'bamboo', label: '竹子', emoji: '🎋' },
  { id: 'veg', label: '青菜', emoji: '🥬' },
  { id: 'watergrass', label: '水草', emoji: '🌿' },
  { id: 'nut', label: '坚果', emoji: '🌰' },
  { id: 'seed', label: '种子', emoji: '🌾' },
  { id: 'bug', label: '虫子', emoji: '🐛' },
  { id: 'apple', label: '苹果', emoji: '🍎' },
  { id: 'honey', label: '蜂蜜', emoji: '🍯' },
]
export const FOOD_LABEL: Record<string, string> = Object.fromEntries(FOODS.map((f) => [f.id, f.label]))

/** Main diet per built-in species. No bear exists in the 20 species — do not add one. */
export const DIETS: Record<string, string[]> = {
  lion: ['meat'], tiger: ['meat'], cat: ['fish'], penguin: ['fish'],
  rabbit: ['carrot', 'grass'], deer: ['leaf', 'berry'], zebra: ['grass'],
  elephant: ['banana', 'leaf'], giraffe: ['leaf'], kangaroo: ['grass'],
  hippo: ['watergrass'], panda: ['bamboo'], turtle: ['veg'],
  dog: ['bone'], monkey: ['banana'], fox: ['meat', 'berry'], squirrel: ['nut'],
  raccoon: ['berry', 'fish'], peacock: ['seed', 'berry'], bird: ['bug', 'seed'],
}
/** Supplementary foods: small satiety gain, never a main diet for anyone. */
export const SUPPLEMENT_FOODS: Record<string, string[]> = {
  apple: ['rabbit', 'deer', 'monkey', 'squirrel', 'raccoon'],
  honey: ['monkey', 'squirrel', 'raccoon'],
}

export interface FoodSourceDef { id: string; label: string; food: string; emoji: string; habitats: string[]; image?: string }
export const FOOD_SOURCES: FoodSourceDef[] = [
  { id: 'apple-tree', label: '苹果树', food: 'apple', emoji: '🍎', habitats: ['林地', '草原', '雨林'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-apple-tree.png?v=2' },
  { id: 'carrot-patch', label: '胡萝卜地', food: 'carrot', emoji: '🥕', habitats: ['林地', '草原'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-carrot-patch.png' },
  { id: 'bamboo-grove', label: '竹林', food: 'bamboo', emoji: '🎋', habitats: ['竹林'] },
  { id: 'berry-bush', label: '浆果丛', food: 'berry', emoji: '🫐', habitats: ['林地', '雨林'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-berry-bush.png' },
  { id: 'nut-tree', label: '坚果树', food: 'nut', emoji: '🌰', habitats: ['林地'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-nut-tree.png' },
  { id: 'fish-pond', label: '鱼塘', food: 'fish', emoji: '🐟', habitats: ['水池'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-fish-pond.png' },
  { id: 'banana-tree', label: '香蕉树', food: 'banana', emoji: '🍌', habitats: ['雨林'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-banana-tree.png' },
  { id: 'grass-meadow', label: '青草地', food: 'grass', emoji: '🌱', habitats: ['草原', '林地'] },
  { id: 'leaf-tree', label: '大树', food: 'leaf', emoji: '🍃', habitats: ['草原', '林地', '雨林'] },
  { id: 'veg-patch', label: '青菜地', food: 'veg', emoji: '🥬', habitats: ['水池', '草原'] },
  { id: 'watergrass', label: '水草丛', food: 'watergrass', emoji: '🌿', habitats: ['水池'] },
  { id: 'seed-feeder', label: '谷物槽', food: 'seed', emoji: '🌾', habitats: ['草原', '雨林'] },
  { id: 'bug-log', label: '朽木虫窝', food: 'bug', emoji: '🐛', habitats: ['林地', '雨林'] },
  { id: 'feed-meat', label: '饲料站·肉块', food: 'meat', emoji: '🍖', habitats: ['饲料站'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-feed-station.png?v=2' },
  { id: 'feed-bone', label: '饲料站·肉骨头', food: 'bone', emoji: '🦴', habitats: ['饲料站'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-feed-station.png?v=2' },
  { id: 'feed-honey', label: '饲料站·蜂蜜', food: 'honey', emoji: '🍯', habitats: ['饲料站'], image: 'https://4pigflb5l0wo2k6o.public.blob.vercel-storage.com/scenes/decor-feed-station.png?v=2' },
]

export function dietFor(species: string, customFoods?: string[]): string[] {
  if (customFoods && customFoods.length) return customFoods
  return DIETS[species] || []
}

/** 'main' = full satiety + full affection; 'supplement' = +25 satiety; 'wrong' = +5 satiety. */
export function foodEffect(a: { species: string; customFoods?: string[] }, foodId: string): 'main' | 'supplement' | 'wrong' {
  const diet = dietFor(a.species, a.customFoods)
  if (diet.includes(foodId)) return 'main'
  if (a.customFoods) return 'wrong'
  if ((SUPPLEMENT_FOODS[foodId] || []).includes(a.species)) return 'supplement'
  return 'wrong'
}

// ---------------- custom species ----------------
export interface CustomSpecies {
  id: string
  label: string
  description: string
  kind: 'animal' | 'plant'
  habitat: string
  foods: string[]
  friendlyWith: string[]
  createdBy: string
  createdAt: string
}

/** AI-generated action frames for one animal (Blob URLs). */
export interface AnimalFrames {
  walk1?: string
  walk2?: string
  eat?: string
  sleep?: string
}

export interface Animal {
  id: number
  name: string
  species: string
  speciesLabel: string
  habitat: string
  imageUrl: string
  frames?: AnimalFrames
  artistName: string
  deviceId?: string
  score: number
  verdict: string
  comment: string
  suggestion: string
  specialApproval: boolean
  createdAt: string
  lastFedAt: string
  /** Satiety bookkeeping: explicit satiety value + when it was set (decays 1pt/2min). */
  satietyUpdatedAt?: string
  satiety?: number
  affection: number
  level: number
  feedCount: number
  playCount: number
  ratingAvg: number | null
  ratingCount: number
  ratings: Record<string, number>
  isCustom?: boolean
  customKind?: 'animal' | 'plant'
  customDescription?: string
  customFoods?: string[]
  customSpeciesId?: string
}

export interface DeviceState {
  inventory: Record<string, number>
  feedCount: number
  rateCount: number
  fiveStarCount: number
  pickCount: number
  playCount: number
  sootheCount: number
  keeperPoints: number
  achievements: string[]
  tasksDate: string
  tasks: { feed: number; rate: number; play: number }
  tasksClaimed: string[]
}

export interface Db {
  animals: Animal[]
  nextId: number
  customSpecies: CustomSpecies[]
  nextCustomId: number
  keeperBoard: { nickname: string; points: number; week: string }[]
  devices: Record<string, DeviceState>
  trees: Record<string, { apples: number; updatedAt: number }>
  sources: Record<string, { stock: number; updatedAt: number }>
}

function useSupabase(): boolean {
  return !!process.env.SUPABASE_URL && !!process.env.SUPABASE_SERVICE_ROLE_KEY
}

// ---------------- Supabase (PostgREST) ----------------
// Tables (see supabase/schema.sql): meta, animals, custom_species,
// keeper_board, devices, trees, sources. Only the service_role key is used,
// server-side; RLS is enabled with no policies, so the anon key cannot read
// or write anything even if it leaks to a browser.
function sb(path: string): string {
  return `${process.env.SUPABASE_URL!.replace(/\/$/, '')}/rest/v1/${path}`
}

function sbHeaders(): Record<string, string> {
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY!
  return { apikey: key, Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' }
}

async function sbGet<T>(table: string, query = 'select=*'): Promise<T[]> {
  const res = await fetch(`${sb(table)}?${query}`, { headers: sbHeaders(), cache: 'no-store' })
  if (!res.ok) throw new Error(`Supabase 读取 ${table} 失败: ${res.status}`)
  return (await res.json()) as T[]
}

async function sbUpsert(table: string, onConflict: string, rows: unknown[]): Promise<void> {
  if (!rows.length) return
  const res = await fetch(`${sb(table)}?on_conflict=${onConflict}`, {
    method: 'POST',
    headers: { ...sbHeaders(), Prefer: 'resolution=merge-duplicates,return=minimal' },
    body: JSON.stringify(rows),
  })
  if (!res.ok) throw new Error(`Supabase 写入 ${table} 失败: ${res.status} ${await res.text()}`)
}

// Row (snake_case) <-> model (camelCase) mapping.
type AnimalRow = Record<string, unknown>
function animalFromRow(r: AnimalRow): Animal {
  return {
    id: r.id as number, name: r.name as string, species: r.species as string,
    speciesLabel: r.species_label as string, habitat: r.habitat as string,
    imageUrl: r.image_url as string, frames: (r.frames as AnimalFrames) || undefined,
    artistName: (r.artist_name as string) || '访客',
    deviceId: (r.device_id as string) || undefined,
    score: r.score as number, verdict: r.verdict as string, comment: r.comment as string,
    suggestion: r.suggestion as string, specialApproval: r.special_approval as boolean,
    createdAt: r.created_at as string, lastFedAt: r.last_fed_at as string,
    satietyUpdatedAt: (r.satiety_updated_at as string) || undefined,
    satiety: (r.satiety as number) ?? undefined,
    affection: r.affection as number, level: r.level as number,
    feedCount: r.feed_count as number, playCount: r.play_count as number,
    ratingAvg: (r.rating_avg as number) ?? null, ratingCount: r.rating_count as number,
    ratings: (r.ratings as Record<string, number>) || {},
    isCustom: r.is_custom as boolean || undefined,
    customKind: (r.custom_kind as Animal['customKind']) || undefined,
    customDescription: (r.custom_description as string) || undefined,
    customFoods: (r.custom_foods as string[]) || undefined,
    customSpeciesId: (r.custom_species_id as string) || undefined,
  }
}
function animalToRow(a: Animal): AnimalRow {
  return {
    id: a.id, name: a.name, species: a.species, species_label: a.speciesLabel,
    habitat: a.habitat, image_url: a.imageUrl, frames: a.frames ?? null,
    artist_name: a.artistName,
    device_id: a.deviceId ?? null, score: a.score, verdict: a.verdict,
    comment: a.comment, suggestion: a.suggestion, special_approval: a.specialApproval,
    created_at: a.createdAt, last_fed_at: a.lastFedAt,
    satiety_updated_at: a.satietyUpdatedAt ?? null, satiety: a.satiety ?? null,
    affection: a.affection, level: a.level, feed_count: a.feedCount,
    play_count: a.playCount, rating_avg: a.ratingAvg, rating_count: a.ratingCount,
    ratings: a.ratings, is_custom: !!a.isCustom, custom_kind: a.customKind ?? null,
    custom_description: a.customDescription ?? null,
    custom_foods: a.customFoods ?? null, custom_species_id: a.customSpeciesId ?? null,
  }
}
function speciesFromRow(r: Record<string, unknown>): CustomSpecies {
  return {
    id: r.id as string, label: r.label as string, description: r.description as string,
    kind: r.kind as CustomSpecies['kind'], habitat: r.habitat as string,
    foods: (r.foods as string[]) || [], friendlyWith: (r.friendly_with as string[]) || [],
    createdBy: r.created_by as string, createdAt: r.created_at as string,
  }
}
function speciesToRow(c: CustomSpecies): Record<string, unknown> {
  return {
    id: c.id, label: c.label, description: c.description, kind: c.kind,
    habitat: c.habitat, foods: c.foods, friendly_with: c.friendlyWith,
    created_by: c.createdBy, created_at: c.createdAt,
  }
}
function deviceFromRow(r: Record<string, unknown>): DeviceState {
  return {
    inventory: (r.inventory as Record<string, number>) || {},
    feedCount: r.feed_count as number, rateCount: r.rate_count as number,
    fiveStarCount: r.five_star_count as number, pickCount: r.pick_count as number,
    playCount: r.play_count as number, sootheCount: r.soothe_count as number,
    keeperPoints: r.keeper_points as number,
    achievements: (r.achievements as string[]) || [],
    tasksDate: r.tasks_date as string,
    tasks: (r.tasks as DeviceState['tasks']) || { feed: 0, rate: 0, play: 0 },
    tasksClaimed: (r.tasks_claimed as string[]) || [],
  }
}
function deviceToRow(deviceId: string, d: DeviceState): Record<string, unknown> {
  return {
    device_id: deviceId, inventory: d.inventory, feed_count: d.feedCount,
    rate_count: d.rateCount, five_star_count: d.fiveStarCount,
    pick_count: d.pickCount, play_count: d.playCount, soothe_count: d.sootheCount,
    keeper_points: d.keeperPoints, achievements: d.achievements,
    tasks_date: d.tasksDate, tasks: d.tasks, tasks_claimed: d.tasksClaimed,
  }
}

const TREE_IDS = ['forest', 'grassland', 'rainforest']

export function emptyDb(): Db {
  const now = Date.now()
  return {
    animals: [],
    nextId: 1,
    customSpecies: [],
    nextCustomId: 1,
    keeperBoard: [],
    devices: {},
    trees: Object.fromEntries(TREE_IDS.map((t) => [t, { apples: 5, updatedAt: now }])),
    sources: Object.fromEntries(FOOD_SOURCES.map((s) => [s.id, { stock: 5, updatedAt: now }])),
  }
}

export function emptyDevice(): DeviceState {
  return {
    inventory: { apple: 3, grass: 2, seed: 1 },
    feedCount: 0, rateCount: 0, fiveStarCount: 0, pickCount: 0,
    playCount: 0, sootheCount: 0, keeperPoints: 0,
    achievements: [], tasksDate: todayKey(), tasks: { feed: 0, rate: 0, play: 0 }, tasksClaimed: [],
  }
}

export function todayKey(d = new Date()): string {
  return d.toISOString().slice(0, 10)
}

export function weekKey(d = new Date()): string {
  const date = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()))
  const day = date.getUTCDay() || 7
  date.setUTCDate(date.getUTCDate() + 4 - day)
  const yearStart = new Date(Date.UTC(date.getUTCFullYear(), 0, 1))
  const week = Math.ceil(((date.getTime() - yearStart.getTime()) / 86400000 + 1) / 7)
  return `${date.getUTCFullYear()}-W${String(week).padStart(2, '0')}`
}

export function levelFor(affection: number): number {
  return 1 + Math.floor(affection / 50)
}

/** Satiety 0-100: loses 1 point every 2 minutes from the last feeding. */
export function satietyOf(a: Animal, now = Date.now()): number {
  const base = a.satiety !== undefined ? a.satiety : 100
  const since = a.satietyUpdatedAt ? new Date(a.satietyUpdatedAt).getTime() : new Date(a.lastFedAt).getTime()
  const mins = (now - since) / 60000
  return Math.max(0, Math.min(100, Math.round(base - mins / 2)))
}

function useBlob(): boolean {
  return !!process.env.BLOB_READ_WRITE_TOKEN
}

function localPath(): string {
  return path.join(process.cwd(), 'data', 'zoo.json')
}

function migrateDb(db: Db): Db {
  const base = emptyDb()
  const out: Db = { ...base, ...db, trees: { ...base.trees, ...(db.trees || {}) }, sources: { ...base.sources, ...((db as Db).sources || {}) } }
  if (!db.sources) {
    // Old db only had apple trees: seed apple-tree stock from the forest tree.
    const apples = db.trees?.forest?.apples ?? 5
    out.sources['apple-tree'] = { stock: apples, updatedAt: Date.now() }
  }
  if (!db.customSpecies) out.customSpecies = []
  if (!db.nextCustomId) out.nextCustomId = (db.customSpecies?.length || 0) + 1
  // Migrate legacy per-device `apples` number into the inventory.
  for (const dev of Object.values(out.devices || {})) {
    const legacy = (dev as unknown as { apples?: number }).apples
    if (!dev.inventory) {
      dev.inventory = { apple: typeof legacy === 'number' ? legacy : 3, grass: 2, seed: 1 }
    }
    delete (dev as unknown as { apples?: number }).apples
  }
  return out
}

export async function readDb(): Promise<Db> {
  if (useSupabase()) {
    // Postgres reads are strongly consistent: a write is visible to the
    // very next request. Never fall back to an empty DB when a read fails:
    // a later writeDb would persist the empty DB and wipe the zoo.
    const [meta, animalRows, speciesRows, keeperRows, deviceRows, treeRows, sourceRows] = await Promise.all([
      sbGet<Record<string, unknown>>('meta'),
      // Newest first: PostgREST has no stable row order, and every upsert
      // rewrites rows (MVCC), so heap order drifts after each write. The
      // frontend shows animals in this order, and admitAnimal unshifts new
      // animals to the front — created_at desc reproduces that.
      sbGet<AnimalRow>('animals', 'select=*&order=created_at.desc'),
      sbGet<Record<string, unknown>>('custom_species', 'select=*&order=created_at.desc'),
      sbGet<Record<string, unknown>>('keeper_board'),
      sbGet<Record<string, unknown>>('devices'),
      sbGet<Record<string, unknown>>('trees'),
      sbGet<Record<string, unknown>>('sources'),
    ])
    const base = emptyDb()
    const db: Db = {
      ...base,
      nextId: (meta[0]?.next_id as number) || base.nextId,
      nextCustomId: (meta[0]?.next_custom_id as number) || base.nextCustomId,
      animals: animalRows.map(animalFromRow),
      customSpecies: speciesRows.map(speciesFromRow),
      keeperBoard: keeperRows.map((r) => ({
        nickname: r.nickname as string, points: r.points as number, week: r.week as string,
      })),
      devices: Object.fromEntries(deviceRows.map((r) => [r.device_id as string, deviceFromRow(r)])),
      trees: {
        ...base.trees,
        ...Object.fromEntries(treeRows.map((r) => [
          r.id as string, { apples: r.apples as number, updatedAt: Number(r.updated_at) },
        ])),
      },
      sources: {
        ...base.sources,
        ...Object.fromEntries(sourceRows.map((r) => [
          r.id as string, { stock: r.stock as number, updatedAt: Number(r.updated_at) },
        ])),
      },
    }
    return migrateDb(db)
  }
  try {
    const raw = await fs.readFile(localPath(), 'utf-8')
    const db = JSON.parse(raw) as Db
    return migrateDb(db)
  } catch {
    return emptyDb()
  }
}

export async function writeDb(db: Db): Promise<void> {
  if (useSupabase()) {
    await Promise.all([
      sbUpsert('meta', 'id', [{ id: 1, next_id: db.nextId, next_custom_id: db.nextCustomId }]),
      sbUpsert('animals', 'id', db.animals.map(animalToRow)),
      sbUpsert('custom_species', 'id', db.customSpecies.map(speciesToRow)),
      sbUpsert('keeper_board', 'nickname,week', db.keeperBoard.map((k) => ({
        nickname: k.nickname, points: k.points, week: k.week,
      }))),
      sbUpsert('devices', 'device_id', Object.entries(db.devices).map(([id, d]) => deviceToRow(id, d))),
      sbUpsert('trees', 'id', Object.entries(db.trees).map(([id, t]) => ({
        id, apples: t.apples, updated_at: t.updatedAt,
      }))),
      sbUpsert('sources', 'id', Object.entries(db.sources).map(([id, s]) => ({
        id, stock: s.stock, updated_at: s.updatedAt,
      }))),
    ])
    return
  }
  await fs.mkdir(path.dirname(localPath()), { recursive: true })
  await fs.writeFile(localPath(), JSON.stringify(db, null, 2), 'utf-8')
}

export async function storeImage(png: Buffer, filename: string): Promise<string> {
  if (useBlob()) {
    const blob = await put(`animals/${filename}`, png, {
      access: 'public', addRandomSuffix: false, contentType: 'image/png',
    })
    return blob.url
  }
  const dir = path.join(process.cwd(), 'data', 'images')
  await fs.mkdir(dir, { recursive: true })
  await fs.writeFile(path.join(dir, filename), png)
  return `/api/image/${filename}`
}

export function getDevice(db: Db, deviceId: string): DeviceState {
  if (!db.devices[deviceId]) db.devices[deviceId] = emptyDevice()
  const dev = db.devices[deviceId]
  if (!dev.inventory) dev.inventory = { apple: 3, grass: 2, seed: 1 }
  if (dev.tasksDate !== todayKey()) {
    dev.tasksDate = todayKey()
    dev.tasks = { feed: 0, rate: 0, play: 0 }
    dev.tasksClaimed = []
  }
  return dev
}

/** Lazily regrow source stock: +1 per 60s, cap 5. Also keeps legacy trees in sync. */
export function refreshSources(db: Db, now = Date.now()): void {
  for (const s of Object.values(db.sources)) {
    const grown = Math.floor((now - s.updatedAt) / 60000)
    if (grown > 0) {
      s.stock = Math.min(5, s.stock + grown)
      s.updatedAt = now
    }
  }
  for (const t of Object.values(db.trees)) {
    const grown = Math.floor((now - t.updatedAt) / 60000)
    if (grown > 0) {
      t.apples = Math.min(5, t.apples + grown)
      t.updatedAt = now
    }
  }
  // Legacy trees field mirrors the single shared apple-tree stock.
  const appleStock = db.sources['apple-tree']?.stock ?? 5
  for (const t of Object.values(db.trees)) t.apples = appleStock
}

export function refreshTrees(db: Db, now = Date.now()): void {
  refreshSources(db, now)
}

export function publicAnimal(a: Animal, deviceId?: string) {
  const { ratings, deviceId: owner, ...rest } = a
  void ratings; void owner
  return {
    ...rest,
    satiety: satietyOf(a),
    myStars: deviceId && a.ratings[deviceId] ? a.ratings[deviceId] : 0,
    isMine: !!deviceId && a.deviceId === deviceId,
  }
}

export function json(res: { status: (c: number) => { json: (o: unknown) => void }; json: (o: unknown) => void }, status: number, obj: unknown) {
  res.status(status).json(obj)
}

export async function readJsonBody(req: { body?: unknown }): Promise<Record<string, unknown>> {
  if (req.body && typeof req.body === 'object') return req.body as Record<string, unknown>
  return {}
}
