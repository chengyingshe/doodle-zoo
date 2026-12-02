import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { canReleaseAnimal, ReleaseButton, ReleaseDialog } from '../src/ReleaseAnimal'
import { api, ApiError, type User } from '../src/api'
import type { Animal } from '../src/data'

const user = { id: 7 } as User
const animal = { id: 42, name: '小鹿', birthStatus: 'born', ownerUserId: 7, isMine: true } as Animal
assert.equal(canReleaseAnimal(animal, user), true)
assert.equal(canReleaseAnimal(animal, { id: 8 } as User), false)
assert.equal(canReleaseAnimal(animal, null), false)
assert.equal(canReleaseAnimal(animal, user, true), false)
const guest = { ...animal, ownerUserId: null, guestCreated: true }
assert.equal(canReleaseAnimal(guest, null), true)
assert.equal(canReleaseAnimal({ ...guest, isMine: false, claimable: true }, null), true)
assert.equal(canReleaseAnimal({ ...guest, isMine: false, claimable: false }, null), false)
assert.equal(canReleaseAnimal(guest, user), false)
for (const status of ['queued', 'failed', undefined]) {
  const html = renderToStaticMarkup(React.createElement(ReleaseButton, { animal: { ...animal, birthStatus: status }, onRelease() {} }))
  assert.match(html, /disabled=""/)
  assert.match(html, /它还在出生中，稍后再放生/)
}
assert.doesNotMatch(renderToStaticMarkup(React.createElement(ReleaseButton, { animal, onRelease() {} })), /disabled=""/)
for (const isGuest of [true, false]) {
  const html = renderToStaticMarkup(React.createElement(ReleaseDialog, { animal, guest: isGuest, busy: false, error: '', onCancel() {}, onConfirm() {} }))
  assert.match(html, /role="alertdialog"/)
  assert.match(html, /确定放生「小鹿」吗？放生后它将离开动物园，图片和记录一并清除，此操作不可恢复。/)
  assert.equal(html.includes('放生后游客名额不恢复，登录后可以继续画新动物。'), isGuest)
}
const storage = new Map([['zoo-access', 'test-token'], ['zoo-guest-session', 'test-session']])
Object.assign(globalThis, { localStorage: { getItem: (key: string) => storage.get(key) || null }, sessionStorage: { getItem: (key: string) => storage.get(key) || null } })
let calls = 0
globalThis.fetch = async (path, init) => {
  calls++
  assert.equal(path, '/api/animals/42/release')
  assert.equal(init?.method, 'POST')
  assert.equal(new Headers(init?.headers).get('Authorization'), 'Bearer test-token')
  assert.deepEqual(JSON.parse(String(init?.body)), { deviceId: 'test-device', guestSessionId: 'test-session' })
  return new Response(JSON.stringify({ released: true, animalId: 42 }), { status: 200 })
}
assert.equal((await api.release(42, 'test-device')).animalId, 42)
assert.equal(calls, 1)
for (const status of [403, 404, 409]) {
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: '放生失败' }), { status })
  await assert.rejects(api.release(42, 'test-device'), (e: unknown) => e instanceof ApiError && e.status === status && e.message === '放生失败')
}
console.log('PASS: ownership (8 cases), birth disable (3 states), shared confirmation, API identity/body and 403/404/409 errors')
