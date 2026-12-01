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
export function setNickname(n: string) { localStorage.setItem('doodle-zoo-nickname', n) }

export type ThemePref = 'light' | 'dark' | 'system'
export function getThemePref(): ThemePref {
  const t = localStorage.getItem('doodle-zoo-theme')
  return t === 'light' || t === 'dark' || t === 'system' ? t : 'system'
}
export function setThemePref(t: ThemePref) { localStorage.setItem('doodle-zoo-theme', t) }
export function isDarkTheme(pref: ThemePref): boolean {
  return pref === 'dark' || (pref === 'system' && typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches)
}

export interface VisitStats {
  total_visits: number
  today_visits: number
}

export async function trackVisit(path: string): Promise<VisitStats | null> {
  const marker = `tracked:${path}`
  if (sessionStorage.getItem(marker)) {
    try {
      const response = await fetch('/api/analytics/stats/public')
      return response.ok ? await response.json() as VisitStats : null
    } catch { return null }
  }
  sessionStorage.setItem(marker, '1')
  const body = JSON.stringify({ visitor_id: getDeviceId(), path })
  try {
    const response = await fetch('/api/analytics/track', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
    })
    if (!response.ok) throw new Error(`访问统计失败 ${response.status}`)
    return await response.json() as VisitStats
  } catch {
    try {
      navigator.sendBeacon('/api/analytics/track', new Blob([body], { type: 'application/json' }))
    } catch { /* analytics must never disrupt the app */ }
    return null
  }
}

async function call<T = any>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (init?.body && !(init.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const res = await fetch(path, { ...init, headers })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || data.error || `请求失败 ${res.status}`)
  return data as T
}

function dataUrlFile(dataUrl: string): File {
  const [head, encoded] = dataUrl.split(',')
  const mime = head.match(/data:([^;]+)/)?.[1] || 'image/png'
  const raw = atob(encoded)
  const bytes = new Uint8Array(raw.length)
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
  return new File([bytes], 'drawing.png', { type: mime })
}

export interface BirthResponse {
  animalId: number
  name: string
  habitat: string
  species: string
  species_label: string
  birth: { analysis: string; frames: string; relationships: string }
}
export interface BirthStatus {
  animal_id: number
  analysis_status: string
  frames_status: string
  relationships_status: string
  errors?: Record<string, unknown>
  completed_at?: string | null
}

export const api = {
  list: (deviceId: string) => call(`/api/listAnimals?deviceId=${encodeURIComponent(deviceId)}`),
  state: (deviceId: string) => call(`/api/state?deviceId=${encodeURIComponent(deviceId)}`),
  analyze: (imageData: string, name: string, randomName: boolean, deviceId: string, artistName: string) => {
    const form = new FormData()
    form.append('image', dataUrlFile(imageData))
    form.append('name', name)
    form.append('randomName', String(randomName))
    form.append('deviceId', deviceId)
    form.append('artistName', artistName || '访客')
    return call<BirthResponse>('/api/animals/analyze', { method: 'POST', body: form })
  },
  birth: (animalId: number) => call<BirthStatus>(`/api/animals/${animalId}/birth`),
  retryFrames: (animalId: number) => call(`/api/animals/${animalId}/frames/retry`, { method: 'POST' }),
  panel: (animalId: number, deviceId: string) => call(`/api/animals/${animalId}/panel?deviceId=${encodeURIComponent(deviceId)}`),
  graph: () => call('/api/world/graph'),
  event: (animalId: number, action: 'feed' | 'pet' | 'soothe' | 'call', deviceId: string, nickname: string, foodId?: string) =>
    call('/api/world/events', { method: 'POST', body: JSON.stringify({ animalId, action, deviceId, nickname, foodId }) }),
  rate: (animalId: number, stars: number, deviceId: string, nickname: string) =>
    call('/api/rateAnimal', { method: 'POST', body: JSON.stringify({ animalId, stars, deviceId, nickname }) }),
  collectFood: (deviceId: string, sourceId: string) =>
    call('/api/collectFood', { method: 'POST', body: JSON.stringify({ deviceId, sourceId }) }),
  claimTask: (deviceId: string, claimTask: string) =>
    call('/api/state', { method: 'POST', body: JSON.stringify({ deviceId, claimTask }) }),
}
