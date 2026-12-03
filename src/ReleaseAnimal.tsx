import { useEffect, useRef } from 'react'
import type { User } from './api'
import type { Animal } from './data'

export function canReleaseAnimal(animal: Animal, user: User | null, checking = false): boolean {
  if (checking) return false
  if (user) return animal.ownerUserId === user.id
  return !animal.ownerUserId && !!animal.guestCreated && !!(animal.isMine || animal.claimable)
}

export function ReleaseButton({ animal, onRelease, disabled = false }: { animal: Animal; onRelease: (animal: Animal) => void; disabled?: boolean }) {
  const pending = animal.birthStatus !== 'born'
  return <span className="release-control"><button type="button" className="btn small release-button" disabled={disabled || pending} title={pending ? '它还在出生中，稍后再放生' : '放生后不可恢复'} onClick={e => { e.stopPropagation(); onRelease(animal) }}>放生</button>{pending && <small>它还在出生中，稍后再放生</small>}</span>
}

export function ReleaseDialog({ animal, guest, busy, error, onCancel, onConfirm }: { animal: Animal; guest: boolean; busy: boolean; error: string; onCancel: () => void; onConfirm: () => void }) {
  const dialog = useRef<HTMLDivElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (error) window.dispatchEvent(new CustomEvent('zoo-toast', { detail: error })) }, [error])
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    cancel.current?.focus()
    return () => { if (previous?.isConnected) previous.focus() }
  }, [])
  return <div className="modal release-modal" onClick={() => !busy && onCancel()}><div ref={dialog} className="card release-dialog" role="alertdialog" aria-modal="true" aria-labelledby="release-title" aria-describedby="release-description" aria-busy={busy} onClick={e => e.stopPropagation()} onKeyDown={e => {
    if (e.key === 'Escape') { e.stopPropagation(); if (!busy) onCancel() }
    if (e.key === 'Tab') {
      const buttons = dialog.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
      if (!buttons?.length) { e.preventDefault(); return }
      const first = buttons[0], last = buttons[buttons.length - 1]
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
    }
  }}><h2 id="release-title">放生 {animal.name}</h2><div id="release-description"><p>确定放生「{animal.name}」吗？放生后它将离开动物园，图片和记录一并清除，此操作不可恢复。</p>{guest && <p className="release-warning">放生后游客名额不恢复，登录后可以继续画新动物。</p>}</div>{error && <p className="err" role="alert">{error}</p>}<div className="row"><button ref={cancel} className="btn" disabled={busy} onClick={onCancel}>取消</button><button className="btn release-confirm" disabled={busy} onClick={onConfirm}>{busy ? '正在放生…' : '确认放生'}</button></div></div></div>
}
