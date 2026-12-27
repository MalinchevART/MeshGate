/* Кои устройства се рисуват в дървото и в панорамата: активни сега (30 минути) · 24 ч · 48 ч · всички за седмицата. Един избор за двете; пази се в браузъра. */
import { useSyncExternalStore } from 'react'

export const WINS = ['now', '24', '48', 'all'] as const
export type Win = (typeof WINS)[number]
const KEY = 'mg.active', ls = new Set<() => void>()
let cur: Win = (() => { try { const v = localStorage.getItem(KEY) as Win; return WINS.includes(v) ? v : '24' } catch { return '24' } })()
export function setWin(w: Win): void { cur = w; try { localStorage.setItem(KEY, w) } catch { /* само за този прозорец */ } ls.forEach((f) => f()) }
export const useWin = (): Win => useSyncExternalStore((f) => { ls.add(f); return () => { ls.delete(f) } }, () => cur, () => cur)
/** Същият адрес като останалите екрани за 24 ч — една заявка за всички. */
export const netUrl = (w: Win): string => `/v1/monitoring/network${w === '24' ? '' : `?win=${w}`}`
export const winHours: Record<Win, number> = { now: 1, '24': 24, '48': 48, all: 168 }
