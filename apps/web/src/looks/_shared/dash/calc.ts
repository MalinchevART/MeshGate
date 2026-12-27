/* Сметките на таблото (чисто, node:test). */
/** Границите за „Дял спряно“: обичайното за последните 24 ч плюс запас, поне 20 %. Едни и същи навсякъде. */
export function shareLimits(b: { n: number; hi: number }): { warn: number; bad: number } { const warn = Math.min(90, Math.max(20, Math.round(b.n >= 20 ? b.hi : 0))); return { warn, bad: Math.min(98, warn + 15) } }
/** С колко процента е повече или по-малко от предишния период; само по дните, за които има данни и от двата, и поне 10 такива. */
export function compare(cur: number[], prev: (number | null)[] | null): number | null {
  if (!prev) return null
  let a = 0, b = 0, n = 0
  prev.forEach((p, i) => { if (p != null && p > 0 && cur[i] > 0 && i < prev.length - 1) { a += cur[i]; b += p; n++ } })   // днешният ден още не е пълен
  return n >= 10 && b > 0 ? Math.round((a / b - 1) * 100) : null
}
/** Година на 365 дни → месеци (за рисунка със спирки). */
export function byMonth<T extends { t: string; packets: number }>(pts: T[]): { t: string; packets: number }[] {
  const m = new Map<string, number>(); pts.forEach((p) => { const k = p.t.slice(0, 7); m.set(k, (m.get(k) ?? 0) + p.packets) })
  return [...m].map(([k, packets]) => ({ t: `${k}-01T00:00:00+00:00`, packets }))
}

/** Плъзгаща средна за k дни назад; празните дни не я дърпат надолу. */
export function trend(v: number[], k = 7): (number | null)[] { return v.map((_x, i) => { const a = v.slice(Math.max(0, i - k + 1), i + 1).filter((x) => x > 0); return a.length >= 3 ? a.reduce((x, y) => x + y, 0) / a.length : null }) }
/** Средно по ден от седмицата, от понеделник; само пълните дни с данни. */
export function weekdays(p: { t: string; packets: number }[]): number[] { const s = Array(7).fill(0), n = Array(7).fill(0); p.slice(0, -1).forEach((x) => { if (x.packets > 0) { const d = (new Date(x.t).getUTCDay() + 6) % 7; s[d] += x.packets; n[d]++ } }); return s.map((x, i) => (n[i] ? x / n[i] : 0)) }
/** Последните 7 пълни дни спрямо предишните 7, в проценти. */
export function week2week(v: number[]): number | null { const f = v.slice(0, -1), a = f.slice(-7).filter((x) => x > 0), b = f.slice(-14, -7).filter((x) => x > 0), m = (q: number[]) => q.reduce((x, y) => x + y, 0) / q.length; return a.length >= 4 && b.length >= 4 ? Math.round((m(a) / m(b) - 1) * 100) : null }
