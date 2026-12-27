/* i18n без зависимости: t('ключ', {променлива}). Речници: bg.ts (източникът на ключовете), en.ts.
 * Липсващ ключ в избрания език → пада на bg, после на самия ключ (никога празно). */
import { bg } from './bg.ts'
import { en } from './en.ts'

export type Lang = 'bg' | 'en'
export type DictKey = keyof typeof bg
export const LANGS: Lang[] = ['bg', 'en']
const DICTS: Record<Lang, Record<string, string>> = { bg, en }

let current: Lang = 'bg'
const listeners = new Set<() => void>()

export function getLang(): Lang { return current }

export function setLang(l: Lang): void {
  if (l !== 'bg' && l !== 'en') return
  if (l === current) return
  current = l
  try { document.documentElement.lang = l } catch { /* няма DOM */ }
  listeners.forEach((f) => f())
}

export function subscribeLang(f: () => void): () => void {
  listeners.add(f)
  return () => { listeners.delete(f) }
}

export function interpolate(s: string, vars?: Record<string, string | number>): string {
  if (!vars) return s
  return s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m))
}

export function translate(lang: Lang, key: string, vars?: Record<string, string | number>): string {
  const s = DICTS[lang][key] ?? DICTS.bg[key] ?? key
  return interpolate(s, vars)
}

/** Има ли такъв ключ в речника (за помощ, която се показва само когато е написана). */
export function hasKey(key: string): boolean {
  return key in DICTS.bg
}

/** Превод на текущия език. Извиквай в render (или чрез useT(), за да се прерисува при смяна). */
export function t(key: DictKey | (string & {}), vars?: Record<string, string | number>): string {
  return translate(current, key, vars)
}

/** Множествено число: tn('x.items', 3) → ключове x.items.one / x.items.other ({n} е наличен). */
export function tn(key: string, n: number, vars?: Record<string, string | number>): string {
  return t(`${key}.${n === 1 ? 'one' : 'other'}`, { n, ...vars })
}

/** Дата/час по локала на езика. */
export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString(current === 'bg' ? 'bg-BG' : 'en-GB')
}
