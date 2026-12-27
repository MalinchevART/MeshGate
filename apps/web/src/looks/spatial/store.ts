/* Състояние на „Машината на времето“ и общия фокус — малък глобален стор (без контекст).
 *  at   = начало на избрания час (ms, UTC) или null = „сега“ (живо)
 *  play = автоматично превъртане на часовете (повтор), всеки ~1.4 s един час напред
 *  focus = обект, върху който е мишката/кликът — подсветява се на всички визуализации (карта, радар, таблици) */
import { useSyncExternalStore } from 'react'

export type FocusKind = 'gateway' | 'bridge' | 'zone' | 'node'
export interface Focus { kind: FocusKind; id: string }
interface State { at: number | null; playing: boolean; focus: Focus | null; radar: boolean }

let state: State = { at: null, playing: false, focus: null, radar: false }
const subs = new Set<() => void>()
let timer: ReturnType<typeof setInterval> | null = null
let hoursRef: number[] = []

function emit(next: Partial<State>) {
  state = { ...state, ...next }
  subs.forEach((f) => f())
}
const stopTimer = () => { if (timer) { clearInterval(timer); timer = null } }

export function setHours(h: number[]) { hoursRef = h }
export function setAt(at: number | null) { emit({ at }) }
export function setFocus(focus: Focus | null) {
  if (focus?.id === state.focus?.id && focus?.kind === state.focus?.kind) return
  emit({ focus })
}
export function toggleRadar(v?: boolean) { emit({ radar: v ?? !state.radar }) }
export function stepAt(delta: number) {
  if (!hoursRef.length) return
  const cur = state.at == null ? hoursRef.length - 1 : Math.max(0, hoursRef.indexOf(state.at))
  const nx = cur + delta
  emit({ at: nx >= hoursRef.length - 1 ? null : hoursRef[Math.max(0, nx)] })
}
export function setPlaying(p: boolean) {
  stopTimer()
  if (p && hoursRef.length) {
    // започни от най-старото, ако сме на „сега“
    if (state.at == null) emit({ at: hoursRef[0] })
    timer = setInterval(() => {
      const i = state.at == null ? -1 : hoursRef.indexOf(state.at)
      if (i < 0 || i >= hoursRef.length - 2) { emit({ at: null, playing: false }); stopTimer(); return }
      emit({ at: hoursRef[i + 1] })
    }, 1400)
  }
  emit({ playing: p })
}

export function useSpatial(): State {
  return useSyncExternalStore((cb) => { subs.add(cb); return () => { subs.delete(cb) } }, () => state, () => state)
}
