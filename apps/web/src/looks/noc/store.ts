/* Глобалното състояние на облика „NOC“: прозорецът на времето (четка от „Пулса на мрежата“), фокусът (мост / гейт /
 * зона / възел — свързва топлинната карта със Sankey) и стенният режим. Малък стор без контекст:
 * useNoc() в компонент, nocSet*() навсякъде. Прозорецът НЕ се пази между сесии (иначе „залепва“); обхватът и стената — да. */
import { useSyncExternalStore } from 'react'

export type Win = { from: number; to: number }
export type Focus = { bridge?: string; gateway?: string; zone?: string; node?: string; guard?: string }
export type PulseMode = 'strip' | 'full'
export interface NocState { range: number; win: Win | null; focus: Focus; wall: boolean; now: number; dashPulse: PulseMode; pagePulse: PulseMode }

const LS = 'mg_noc'
export const RANGES = [15 * 60e3, 60 * 60e3, 3 * 3600e3, 6 * 3600e3, 24 * 3600e3, 48 * 3600e3] as const

function load(): Partial<NocState> {
  try { return JSON.parse(localStorage.getItem(LS) || '{}') } catch { return {} }
}
const saved = load()
let state: NocState = {
  range: RANGES.includes(saved.range as any) ? (saved.range as number) : 60 * 60e3,
  win: null, focus: {},
  wall: typeof location !== 'undefined' && new URLSearchParams(location.search).get('wall') === '1' ? true : !!saved.wall,
  now: Date.now(),
  dashPulse: saved.dashPulse === 'strip' ? 'strip' : 'full', pagePulse: saved.pagePulse === 'full' ? 'full' : 'strip',
}
const ls = new Set<() => void>()
function commit(p: Partial<NocState>) {
  state = { ...state, ...p }
  try { localStorage.setItem(LS, JSON.stringify({ range: state.range, wall: state.wall, dashPulse: state.dashPulse, pagePulse: state.pagePulse })) } catch { /* private mode */ }
  ls.forEach((l) => l())
}
export const nocGet = () => state
export function useNoc(): NocState { return useSyncExternalStore((cb) => { ls.add(cb); return () => { ls.delete(cb) } }, nocGet, nocGet) }
export const nocSetRange = (range: number) => commit({ range, win: null })
export const nocSetWin = (win: Win | null) => commit({ win })
export const nocSetFocus = (focus: Focus) => commit({ focus })
export const nocToggleFocus = (k: keyof Focus, v: string | undefined) =>
  commit({ focus: state.focus[k] === v || v == null ? {} : { [k]: v } })
export const nocSetWall = (wall: boolean) => commit({ wall })
export const nocTick = () => commit({ now: Date.now() })

/** активният интервал [from, to] — четката или целият обхват до „сега“ */
export function span(s: NocState): Win {
  return s.win ?? { from: s.now - s.range, to: s.now }
}
/** часове за API-тата, които работят само на цели часове (ceil до „сега“) */
export function hoursFor(s: NocState): number {
  const from = s.win ? s.win.from : s.now - s.range
  return Math.max(1, Math.min(168, Math.ceil((Date.now() - from) / 3600e3)))
}
export const nocSetPulse = (kind: 'dash' | 'page', m: PulseMode) => commit(kind === 'dash' ? { dashPulse: m } : { pagePulse: m })
