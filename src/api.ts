export function getDeviceId(): string {
  let id = localStorage.getItem('doodle-zoo-device')
  if (!id) {
    id = 'dev-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36)
    localStorage.setItem('doodle-zoo-device', id)
  }
  return id
}

export function getNickname(): string {
  return localStorage.getItem('doodle-zoo-nickname') || '访客'
}
export function setNickname(n: string) {
  localStorage.setItem('doodle-zoo-nickname', n)
}

export type ThemePref = 'light' | 'dark' | 'system'
export function getThemePref(): ThemePref {
  const t = localStorage.getItem('doodle-zoo-theme')
  return t === 'light' || t === 'dark' || t === 'system' ? t : 'system'
}
export function setThemePref(t: ThemePref) {
  localStorage.setItem('doodle-zoo-theme', t)
}
export function isDarkTheme(pref: ThemePref): boolean {
  if (pref === 'dark') return true
  if (pref === 'light') return false
  return typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches
}

async function call(path: string, init?: RequestInit) {
  const res = await fetch(path, { ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) } })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error((data as { error?: string }).error || `请求失败 ${res.status}`)
  return data
}

export interface CustomDef {
  label: string
  description: string
  kind: 'animal' | 'plant'
  habitat: string
  foods: string[]
  friendlyWith: string[]
}

export const api = {
  list: (deviceId: string) => call(`/api/listAnimals?deviceId=${encodeURIComponent(deviceId)}`),
  state: (deviceId: string) => call(`/api/state?deviceId=${encodeURIComponent(deviceId)}`),
  review: (imageData: string, species: string, custom?: { label: string; description: string; kind: string }) =>
    call('/api/reviewDrawing', { method: 'POST', body: JSON.stringify({ imageData, species, customLabel: custom?.label, customDescription: custom?.description, customKind: custom?.kind }) }),
  admit: (body: Record<string, unknown>) =>
    call('/api/admitAnimal', { method: 'POST', body: JSON.stringify(body) }),
  generateFrames: (animalId: number, deviceId: string, poses?: string[]) =>
    call('/api/generateFrames', { method: 'POST', body: JSON.stringify({ animalId, deviceId, poses }) }),
  rate: (animalId: number, stars: number, deviceId: string, nickname: string) =>
    call('/api/rateAnimal', { method: 'POST', body: JSON.stringify({ animalId, stars, deviceId, nickname }) }),
  interact: (animalId: number, action: string, deviceId: string, nickname: string, foodId?: string) =>
    call('/api/interactAnimal', { method: 'POST', body: JSON.stringify({ animalId, action, deviceId, nickname, foodId }) }),
  pickApple: (deviceId: string, treeId: string) =>
    call('/api/pickApple', { method: 'POST', body: JSON.stringify({ deviceId, treeId }) }),
  collectFood: (deviceId: string, sourceId: string) =>
    call('/api/collectFood', { method: 'POST', body: JSON.stringify({ deviceId, sourceId }) }),
  claimTask: (deviceId: string, claimTask: string) =>
    call('/api/state', { method: 'POST', body: JSON.stringify({ deviceId, claimTask }) }),
}
