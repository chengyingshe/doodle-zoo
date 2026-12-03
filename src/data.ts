export interface Species { id: string; label: string; habitat: string; color: string }
export const SPECIES: Species[] = [
  { id: 'cat', label: '猫', habitat: '林地', color: '#f59e0b' },
  { id: 'dog', label: '狗', habitat: '林地', color: '#a16207' },
  { id: 'rabbit', label: '兔子', habitat: '林地', color: '#f9a8d4' },
  { id: 'panda', label: '熊猫', habitat: '竹林', color: '#374151' },
  { id: 'elephant', label: '大象', habitat: '草原', color: '#94a3b8' },
  { id: 'giraffe', label: '长颈鹿', habitat: '草原', color: '#eab308' },
  { id: 'lion', label: '狮子', habitat: '草原', color: '#ea580c' },
  { id: 'penguin', label: '企鹅', habitat: '雪地', color: '#1e3a5f' },
  { id: 'bird', label: '鸟', habitat: '雨林', color: '#38bdf8' },
  { id: 'turtle', label: '乌龟', habitat: '水池', color: '#16a34a' },
  { id: 'fox', label: '狐狸', habitat: '林地', color: '#f97316' },
  { id: 'monkey', label: '猴子', habitat: '雨林', color: '#92400e' },
  { id: 'tiger', label: '老虎', habitat: '草原', color: '#f97316' },
  { id: 'zebra', label: '斑马', habitat: '草原', color: '#111827' },
  { id: 'hippo', label: '河马', habitat: '水池', color: '#7c3aed' },
  { id: 'kangaroo', label: '袋鼠', habitat: '草原', color: '#b45309' },
  { id: 'peacock', label: '孔雀', habitat: '林地', color: '#0d9488' },
  { id: 'deer', label: '鹿', habitat: '林地', color: '#a16207' },
  { id: 'squirrel', label: '松鼠', habitat: '林地', color: '#c2410c' },
  { id: 'raccoon', label: '浣熊', habitat: '林地', color: '#64748b' },
  { id: 'bear', label: '熊', habitat: '林地', color: '#78350f' },
  { id: 'wolf', label: '狼', habitat: '林地', color: '#475569' },
  { id: 'frog', label: '青蛙', habitat: '水池', color: '#22c55e' },
  { id: 'duck', label: '鸭子', habitat: '水池', color: '#facc15' },
  { id: 'fish', label: '鱼', habitat: '水池', color: '#0ea5e9' },
  { id: 'butterfly', label: '蝴蝶', habitat: '雨林', color: '#d946ef' },
  { id: 'snake', label: '蛇', habitat: '雨林', color: '#65a30d' },
  { id: 'horse', label: '马', habitat: '草原', color: '#92400e' },
  { id: 'sheep', label: '羊', habitat: '草原', color: '#e2e8f0' },
  { id: 'pig', label: '猪', habitat: '草原', color: '#fb7185' },
  { id: 'chicken', label: '鸡', habitat: '草原', color: '#ef4444' },
  { id: 'owl', label: '猫头鹰', habitat: '林地', color: '#854d0e' },
]

export const HABITATS = ['草原', '竹林', '水池', '雪地', '林地', '雨林'] as const
export const HABITAT_GROUND: Record<string, string> = {
  草原: '/img/zoo-images/scenes/habitat-grassland.png', 竹林: '/img/zoo-images/scenes/habitat-bamboo.png',
  水池: '/img/zoo-images/scenes/habitat-pond.png', 雪地: '/img/zoo-images/scenes/habitat-snow.png',
  林地: '/img/zoo-images/scenes/habitat-forest.png', 雨林: '/img/zoo-images/scenes/habitat-rainforest.png',
}
export const HABITAT_TREE: Record<string, string> = { 林地: 'forest', 草原: 'grassland', 雨林: 'rainforest' }

/** predator species -> prey species */
export const PREDATORS: Record<string, string[]> = {
  lion: ['rabbit', 'bird'], cat: ['bird'], tiger: ['rabbit', 'deer'], fox: ['rabbit', 'bird'],
}
/** friendly pairs (unordered species pairs) */
export const FRIEND_PAIRS: [string, string][] = [
  ['panda', 'rabbit'], ['elephant', 'giraffe'], ['penguin', 'bird'],
  ['monkey', 'bird'], ['peacock', 'bird'], ['hippo', 'turtle'],
]

export function areFriends(a: string, b: string, customFriends: Record<string, string[]> = {}): boolean {
  if (a === b) return true
  if (FRIEND_PAIRS.some(([x, y]) => (x === a && y === b) || (x === b && y === a))) return true
  // custom species: friendlyWith is stored on the custom species record (by species id)
  if ((customFriends[a] || []).includes(b) || (customFriends[b] || []).includes(a)) return true
  return false
}
export function isPreyOf(predator: string, prey: string): boolean {
  // Custom species never hunt and are never hunted (unless a future version adds it).
  if (predator.startsWith('custom-') || prey.startsWith('custom-')) return false
  return (PREDATORS[predator] || []).includes(prey)
}

// ---------------- foods ----------------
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
export const FOOD_MAP: Record<string, Food> = Object.fromEntries(FOODS.map((f) => [f.id, f]))

export const DIETS: Record<string, string[]> = {
  lion: ['meat'], tiger: ['meat'], cat: ['fish'], penguin: ['fish'],
  rabbit: ['carrot', 'grass'], deer: ['leaf', 'berry'], zebra: ['grass'],
  elephant: ['banana', 'leaf'], giraffe: ['leaf'], kangaroo: ['grass'],
  hippo: ['watergrass'], panda: ['bamboo'], turtle: ['veg'],
  dog: ['bone'], monkey: ['banana'], fox: ['meat', 'berry'], squirrel: ['nut'],
  raccoon: ['berry', 'fish'], peacock: ['seed', 'berry'], bird: ['bug', 'seed'],
  bear: ['fish', 'berry', 'honey'], wolf: ['meat'], frog: ['bug'], duck: ['seed', 'watergrass'],
  fish: ['watergrass', 'bug'], butterfly: ['honey'], snake: ['meat'], horse: ['grass', 'carrot'],
  sheep: ['grass', 'leaf'], pig: ['veg', 'carrot'], chicken: ['seed', 'bug'], owl: ['meat'],
}
/** Supplementary foods: apple / honey are nobody's main food, but a few species like them a little. */
export const SUPPLEMENT_FOODS: Record<string, string[]> = {
  apple: ['rabbit', 'deer', 'monkey', 'squirrel', 'raccoon'],
  honey: ['monkey', 'squirrel', 'raccoon'],
}

export function dietFor(species: string, customFoods?: string[]): string[] {
  if (customFoods && customFoods.length) return customFoods
  return DIETS[species] || []
}
export function foodEffectFor(species: string, foodId: string, customFoods?: string[]): 'main' | 'supplement' | 'wrong' {
  if (dietFor(species, customFoods).includes(foodId)) return 'main'
  if (customFoods) return 'wrong'
  if ((SUPPLEMENT_FOODS[foodId] || []).includes(species)) return 'supplement'
  return 'wrong'
}
export function dietLabel(species: string, customFoods?: string[]): string {
  return dietFor(species, customFoods).map((f) => `${FOOD_MAP[f]?.emoji || ''}${FOOD_MAP[f]?.label || f}`).join(' / ') || '什么都吃一点'
}

export interface FoodSourceDef { id: string; label: string; food: string; emoji: string; habitats: string[]; image?: string }
export const FOOD_SOURCES: FoodSourceDef[] = [
  { id: 'apple-tree', label: '苹果树', food: 'apple', emoji: '🍎', habitats: ['林地', '草原', '雨林'], image: '/img/zoo-images/scenes/decor-apple-tree.png' },
  { id: 'carrot-patch', label: '胡萝卜地', food: 'carrot', emoji: '🥕', habitats: ['林地', '草原'], image: '/img/zoo-images/scenes/decor-carrot-patch.png' },
  { id: 'bamboo-grove', label: '竹林', food: 'bamboo', emoji: '🎋', habitats: ['竹林'] },
  { id: 'berry-bush', label: '浆果丛', food: 'berry', emoji: '🫐', habitats: ['林地', '雨林'], image: '/img/zoo-images/scenes/decor-berry-bush.png' },
  { id: 'nut-tree', label: '坚果树', food: 'nut', emoji: '🌰', habitats: ['林地'], image: '/img/zoo-images/scenes/decor-nut-tree.png' },
  { id: 'fish-pond', label: '鱼塘', food: 'fish', emoji: '🐟', habitats: ['水池'], image: '/img/zoo-images/scenes/decor-fish-pond.png' },
  { id: 'banana-tree', label: '香蕉树', food: 'banana', emoji: '🍌', habitats: ['雨林'], image: '/img/zoo-images/scenes/decor-banana-tree.png' },
  { id: 'grass-meadow', label: '青草地', food: 'grass', emoji: '🌱', habitats: ['草原', '林地'] },
  { id: 'leaf-tree', label: '大树', food: 'leaf', emoji: '🍃', habitats: ['草原', '林地', '雨林'] },
  { id: 'veg-patch', label: '青菜地', food: 'veg', emoji: '🥬', habitats: ['水池', '草原'] },
  { id: 'watergrass', label: '水草丛', food: 'watergrass', emoji: '🌿', habitats: ['水池'] },
  { id: 'seed-feeder', label: '谷物槽', food: 'seed', emoji: '🌾', habitats: ['草原', '雨林'] },
  { id: 'bug-log', label: '朽木虫窝', food: 'bug', emoji: '🐛', habitats: ['林地', '雨林'] },
  { id: 'hunting-ground', label: '猎场', food: 'meat', emoji: '🍖', habitats: ['草原'] },
  { id: 'stream-fish', label: '溪鱼', food: 'fish', emoji: '🐟', habitats: ['林地'] },
  { id: 'snow-fish', label: '冰湖鱼洞', food: 'fish', emoji: '🐟', habitats: ['雪地'], image: '/img/zoo-images/scenes/decor-fish-pond.png' },
  { id: 'feed-meat', label: '饲料站·肉块', food: 'meat', emoji: '🍖', habitats: ['饲料站'], image: '/img/zoo-images/scenes/decor-feed-station.png' },
  { id: 'feed-bone', label: '饲料站·肉骨头', food: 'bone', emoji: '🦴', habitats: ['饲料站'], image: '/img/zoo-images/scenes/decor-feed-station.png' },
  { id: 'feed-honey', label: '饲料站·蜂蜜', food: 'honey', emoji: '🍯', habitats: ['饲料站'], image: '/img/zoo-images/scenes/decor-feed-station.png' },
  { id: 'orchard-apple', label: '果园苹果树', food: 'apple', emoji: '🍎', habitats: ['果园'] },
  { id: 'meadow-seed', label: '花田种子槽', food: 'seed', emoji: '🌾', habitats: ['花田'] },
]
export function sourcesForHabitat(habitat: string): FoodSourceDef[] {
  return FOOD_SOURCES.filter((s) => s.habitats.includes(habitat))
}
export const FEED_STATION_SOURCES: FoodSourceDef[] = FOOD_SOURCES.filter((s) => s.habitats.includes('饲料站'))

// ---------------- custom species ----------------
export interface CustomSpecies {
  id: string; label: string; description: string; kind: 'animal' | 'plant'
  habitat: string; foods: string[]; friendlyWith: string[]; createdBy: string; createdAt: string
}

export const ACHIEVEMENTS = [
  { id: 'first-feed', label: '第一次喂食', desc: '喂了第一只动物' },
  { id: 'first-rate', label: '初次评分', desc: '给第一只动物打分' },
  { id: 'friend-play', label: '好友配对', desc: '让一对好友一起玩' },
  { id: 'feed-ten', label: '喂饱 10 只', desc: '累计喂食 10 次' },
  { id: 'five-star-ten', label: '五星伯乐', desc: '评出 10 个五星' },
  { id: 'five-species', label: '物种收藏家', desc: '园区集齐 5 个物种' },
  { id: 'keeper-hundred', label: '金牌饲养员', desc: '饲养员积分累计 100' },
  { id: 'level-two', label: '升级啦', desc: '有动物升到 2 级' },
  { id: 'apple-picker', label: '采摘达人', desc: '累计采集 10 份食物' },
]

export interface Animal {
  id: number; name: string; species: string; speciesLabel: string; habitat: string
  imageUrl: string; thumbUrl?: string; mediumUrl?: string
  frames?: { walk1?: string; walk2?: string; eat?: string; sleep?: string }
  frameThumbs?: { walk1?: string; walk2?: string; eat?: string; sleep?: string }
  artistName: string; score: number; verdict: string; comment: string
  suggestion: string; specialApproval: boolean; createdAt: string; lastFedAt: string
  affection: number; level: number; feedCount: number; playCount: number
  ratingAvg: number | null; ratingCount: number; satiety: number
  birthStatus?: string
  myStars: number; isMine: boolean
  guestCreated?: boolean; guestReleased?: boolean; claimable?: boolean; ownerUserId?: number | null
  isCustom?: boolean; customKind?: 'animal' | 'plant'; customDescription?: string
  customFoods?: string[]; customSpeciesId?: string
}

export const BADGES: Record<string, string> = {
  firstFeed: '小吃货',
}
export function badgesFor(a: Animal): string[] {
  const b: string[] = []
  if (a.feedCount >= 5) b.push('小吃货')
  if ((a.ratingAvg || 0) >= 4.5 && a.ratingCount >= 3) b.push('人气王')
  if (a.level >= 3) b.push('园中明星')
  if (a.specialApproval) b.push('园长特批')
  if (a.playCount >= 3) b.push('社交达人')
  if (a.isCustom) b.push('自创')
  return b
}
