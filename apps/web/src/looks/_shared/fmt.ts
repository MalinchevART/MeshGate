/* Общо форматиране на час, дата и число за всички облици. При BG — винаги 24-часов час (без AM/PM).
 * Не викай toLocaleTimeString директно в looks/ — ползвай тези помощници (има тест). */
import { getLang } from '../../i18n'

export const loc = (): string => (getLang() === 'bg' ? 'bg-BG' : 'en-GB')
type T = number | string | Date
const d = (x: T): Date => (x instanceof Date ? x : new Date(x))

export const hhmm = (x: T): string => d(x).toLocaleTimeString(loc(), { hour: '2-digit', minute: '2-digit', hour12: false })
export const hhmmss = (x: T): string => d(x).toLocaleTimeString(loc(), { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
/** „пн 14:30“ */
export const dayHhmm = (x: T): string => d(x).toLocaleString(loc(), { weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false })
/** „14.11., 14:30“ */
export const dateHhmm = (x: T): string => d(x).toLocaleString(loc(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
/** пълна дата и час */
export const dateTime = (x: T): string => d(x).toLocaleString(loc(), { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
/** „14.11.“ */
export const dayMon = (x: T): string => d(x).toLocaleDateString(loc(), { day: '2-digit', month: '2-digit' })
export const dateShort = (x: T): string => d(x).toLocaleDateString(loc(), { weekday: 'short', day: 'numeric', month: 'short' })

/** кратко число: 1,2k · 3,4M */
export function kfmt(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  const a = Math.abs(n)
  if (a >= 1e6) return `${(n / 1e6).toLocaleString(loc(), { maximumFractionDigits: 1 })}M`
  if (a >= 1e4) return `${Math.round(n / 1e3)}k`
  if (a >= 1e3) return `${(n / 1e3).toLocaleString(loc(), { maximumFractionDigits: 1 })}k`
  return String(Math.round(n))
}
