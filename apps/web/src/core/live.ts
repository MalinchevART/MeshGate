/* useLive(endpoint, { interval }) — ЕДИНСТВЕНИЯТ начин страниците да четат данни от API.
 *
 *   const { data, error, loading, refresh, updatedAt } = useLive<Bridge[]>('/v1/bridges', { interval: 5000 })
 *
 *  · endpoint null/undefined или enabled:false → хукът не прави нищо (условни заявки)
 *  · interval 0/пропуснат → еднократно с кеш; >0 → опресняване, паузира при скрит таб
 *  · един endpoint в много компоненти = една заявка (виж liveStore.ts)
 *  · 401 → api() вдига събитие mg:unauthorized → App води към вход (нищо за правене тук) */
import { useCallback, useEffect, useSyncExternalStore } from 'react'
import { api } from '../api'
import { LiveStore } from './liveStore.ts'
import type { LiveSnap } from './liveStore.ts'

export const liveStore = new LiveStore((ep) => api(ep))

if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => liveStore.setVisible(!document.hidden))
}

export interface UseLiveOptions {
  interval?: number
  enabled?: boolean
  maxAge?: number
}

const EMPTY: LiveSnap = { data: undefined, error: null, loading: false, updatedAt: 0 }
const noopSub = () => () => {}

export function useLive<T = any>(endpoint: string | null | undefined, opts: UseLiveOptions = {}) {
  const { interval = 0, enabled = true, maxAge } = opts
  const key = enabled && endpoint ? endpoint : null
  const subscribe = useCallback(
    (cb: () => void) => (key ? liveStore.subscribe(key, interval, cb, maxAge) : noopSub()),
    [key, interval, maxAge],
  )
  const getSnap = useCallback(() => (key ? liveStore.getSnapshot<T>(key) : (EMPTY as LiveSnap<T>)), [key])
  const snap = useSyncExternalStore(subscribe, getSnap, getSnap)
  const refresh = useCallback(() => (key ? liveStore.refresh(key) : Promise.resolve()), [key])
  useEffect(() => { /* ключът е в subscribe; ефектът държи реда на хуковете стабилен */ }, [key])
  return { data: snap.data, error: snap.error, loading: snap.loading && !!key, updatedAt: snap.updatedAt, refresh }
}
