// GET /api/state?deviceId=... -> device inventory, today's tasks, achievements, sources
// POST /api/state { deviceId, claimTask: "feed"|"rate"|"play" } -> claim +3 foods (apple/grass/seed)
import type { VercelRequest, VercelResponse } from '@vercel/node'
import { readDb, writeDb, getDevice, refreshSources, FOOD_SOURCES } from './_lib.js'

export const TASKS = [
  { id: 'feed', label: '喂 3 只动物（喂对主食才算）', target: 3 },
  { id: 'rate', label: '给 2 只动物打分', target: 2 },
  { id: 'play', label: '让一对好友一起玩', target: 1 },
] as const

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
] as const

function checkAchievements(db: Awaited<ReturnType<typeof readDb>>, deviceId: string) {
  const dev = getDevice(db, deviceId)
  const newly: string[] = []
  const grant = (id: string, cond: boolean) => {
    if (cond && !dev.achievements.includes(id)) { dev.achievements.push(id); newly.push(id) }
  }
  grant('first-feed', dev.feedCount >= 1)
  grant('first-rate', dev.rateCount >= 1)
  grant('friend-play', dev.playCount >= 1)
  grant('feed-ten', dev.feedCount >= 10)
  grant('five-star-ten', dev.fiveStarCount >= 10)
  grant('five-species', new Set(db.animals.map((a) => a.species)).size >= 5)
  grant('keeper-hundred', dev.keeperPoints >= 100)
  grant('level-two', db.animals.some((a) => a.level >= 2))
  grant('apple-picker', dev.pickCount >= 10)
  return newly
}

export default async function handler(req: VercelRequest, res: VercelResponse) {
  const db = await readDb()
  // Snapshot before any mutation: a plain GET must not rewrite the DB when
  // nothing changed. Before 2026-11-30 it wrote on every call, so a GET
  // that had read a stale cached DB snapshot overwrote newer writes and
  // permanently deleted just-admitted animals. Only persist real changes.
  const before = JSON.stringify(db)
  refreshSources(db)
  const deviceId = (req.method === 'GET'
    ? req.query.deviceId
    : (req.body as Record<string, unknown> | undefined)?.deviceId) as string | undefined
  if (!deviceId) return res.status(400).json({ error: '需要 deviceId' })
  const dev = getDevice(db, deviceId)
  if (req.method === 'POST') {
    const { claimTask } = (req.body || {}) as Record<string, unknown>
    const task = TASKS.find((t) => t.id === claimTask)
    if (!task) return res.status(400).json({ error: '未知的任务' })
    if (dev.tasksClaimed.includes(task.id)) return res.status(409).json({ error: '今天已经领过这个任务的奖励了' })
    if (dev.tasks[task.id as keyof typeof dev.tasks] < task.target) {
      return res.status(409).json({ error: '任务还没完成' })
    }
    dev.tasksClaimed.push(task.id)
    // Reward: one of each staple food (apple / grass / seed).
    dev.inventory.apple = (dev.inventory.apple || 0) + 1
    dev.inventory.grass = (dev.inventory.grass || 0) + 1
    dev.inventory.seed = (dev.inventory.seed || 0) + 1
    await writeDb(db)
    return res.status(200).json({ inventory: dev.inventory, apples: dev.inventory.apple || 0, claimed: task.id })
  }
  if (req.method !== 'GET') return res.status(405).json({ error: 'Method not allowed' })
  const newly = checkAchievements(db, deviceId)
  if (JSON.stringify(db) !== before) await writeDb(db)
  const tasks = TASKS.map((t) => ({
    ...t, progress: dev.tasks[t.id as keyof typeof dev.tasks], claimed: dev.tasksClaimed.includes(t.id),
  }))
  return res.status(200).json({
    apples: dev.inventory.apple || 0,
    inventory: dev.inventory,
    tasks,
    achievements: dev.achievements,
    newAchievements: newly,
    trees: db.trees,
    sources: db.sources,
    foodSources: FOOD_SOURCES,
    keeperPoints: dev.keeperPoints,
  })
}
