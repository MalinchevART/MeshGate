/* №19 „Кога важи“: прозорец на правило като cron (часова зона София). Дни + часове → израз и обратно. Чиста логика. */
export interface When { days: number[]; from: number; to: number }        // days: 1 = понеделник … 7 = неделя; to е без последния час (24 = полунощ)
export const ALWAYS: When = { days: [1, 2, 3, 4, 5, 6, 7], from: 0, to: 24 }
export const WHEN_PRESETS: { v: string; k: string }[] = [
  { v: '', k: 'fm.when.always' }, { v: '* 22-23,0-5 * * *', k: 'fm.when.night' }, { v: '* 8-17 * * 1-5', k: 'fm.when.work' }, { v: '* * * * 0,6', k: 'fm.when.weekend' },
]

function runs(xs: number[]): string {
  const s = [...new Set(xs)].sort((a, b) => a - b), out: string[] = []
  for (let i = 0; i < s.length; i++) { let j = i; while (s[j + 1] === s[j] + 1) j++; out.push(j > i ? `${s[i]}-${s[j]}` : `${s[i]}`); i = j }
  return out.join(',')
}
/** 22 → 6 минава през полунощ. При избрани дни нощта е на деня, в който започва: „пт 22–6“ = пт 22–24 и сб 0–6,
 *  затова изразът е от две части. from == to значи цяло денонощие. */
export function toCron(w: When): string {
  const all = w.from % 24 === w.to % 24
  const hours = all ? '*' : w.from < w.to ? runs(range(w.from, w.to)) : `${runs(range(w.from, 24))},${runs(range(0, w.to))}`.replace(/,$/, '')
  const days = w.days.length === 7 || !w.days.length ? '*' : runs(w.days.map((d) => d % 7))
  if (!all && w.from > w.to && days !== '*') return `* ${runs(range(w.from, 24))} * * ${days}; * ${runs(range(0, w.to))} * * ${runs(w.days.map((d) => (d + 1) % 7))}`
  return hours === '*' && days === '*' ? '' : `* ${hours} * * ${days}`
}
const range = (a: number, b: number) => Array.from({ length: Math.max(0, b - a) }, (_, i) => a + i)

function field(s: string, lo: number, hi: number): number[] | null {
  if (s === '*') return range(lo, hi + 1)
  const out: number[] = []
  for (const p of s.split(',')) {
    const m = /^(\d+)(?:-(\d+))?$/.exec(p)
    if (!m) return null
    const a = +m[1], b = m[2] == null ? a : +m[2]
    if (a < lo || b > hi || a > b) return null
    out.push(...range(a, b + 1))
  }
  return out
}
/** Израз, който формата може да покаже; по-сложен (минути, дати, месеци) → null и остава като текст. */
export function fromCron(c: string | null | undefined): When | null {
  const s = (c ?? '').trim()
  if (!s) return ALWAYS
  if (s.includes(';')) {
    const [a, b, more] = s.split(';').map((x) => fromCron(x))
    if (!a || !b || more !== undefined || a.to !== 24 || b.from !== 0) return null
    const next = a.days.map((d) => (d % 7) + 1).sort((x, y) => x - y)
    return String(next) === String(b.days) ? { days: a.days, from: a.from, to: b.to } : null
  }
  const p = s.split(/\s+/)
  if (p.length !== 5 || p[0] !== '*' || p[2] !== '*' || p[3] !== '*') return null
  const h = field(p[1], 0, 23), d = field(p[4], 0, 7)
  if (!h || !d) return null
  const days = [...new Set(d.map((x) => (x === 0 ? 7 : x)))].sort((a, b) => a - b), set = new Set(h)
  if (set.size === 24) return { days, from: 0, to: 24 }
  const starts = [...set].filter((x) => !set.has((x + 23) % 24))
  if (starts.length !== 1) return null
  const from = starts[0], to = (from + set.size) % 24
  if (to !== 0 && from > to && days.length < 7) return null               // стар запис: сутрешните часове са на същите дни, не на следващите
  return { days, from, to: to === 0 ? 24 : to }
}
