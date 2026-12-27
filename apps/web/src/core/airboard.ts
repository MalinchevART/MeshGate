/* „Кой пречи“ — деветте проверки, събрани по устройство: един рутер = един ред с всичките му причини. Чиста логика (node:test). */
export type AirShelf = 'hurts' | 'helps' | 'key' | 'jam' | 'check' | 'silent' | 'few'
export const AIR_SHELVES: AirShelf[] = ['hurts', 'helps', 'key', 'jam', 'check', 'silent', 'few']
export type AirSrc = 'roles' | 'keystone' | 'fingerprint' | 'collisions' | 'witnesses' | 'beacons' | 'chorus' | 'power' | 'spill'
export const AIR_SRC: AirSrc[] = ['roles', 'keystone', 'fingerprint', 'collisions', 'witnesses', 'beacons', 'chorus', 'power', 'spill']
export interface AirReason { src: AirSrc; shelf: AirShelf; key: string; v: Record<string, string | number>; raw: any; weight: number }
export interface AirSubject { id: string; node: string | null; title: string; gw: boolean; group?: 'one_of' | 'choir' | 'outage' | 'unknown'; shelf: AirShelf; reasons: AirReason[]; also: AirShelf[] }

const r1 = (x: number | null | undefined) => (x == null ? '?' : (Math.round(x * 10) / 10).toString().replace('.', ','))
const pct = (x: number) => Math.round(x * 100)

/** Едно наблюдение → на кой рафт отива и защо; null = няма какво да се каже. */
function reason(src: AirSrc, x: any): Omit<AirReason, 'raw'> | null {
  const R = (shelf: AirShelf, key: string, v: Record<string, string | number> = {}, weight = 1) => ({ src, shelf, key, v, weight })
  switch (src) {
    case 'roles':
      if (x.verdict === 'few') return R('few', 'r_few', { p: x.packets })
      if (x.verdict === 'hurts') return R(x.level === 'suspect' ? 'check' : 'hurts', x.level === 'suspect' ? 'r_suspect' : 'r_hurts', { a: r1(x.reach_with), b: r1(x.reach_without) }, 1000 * x.share)
      return R(x.verdict === 'helps' ? 'helps' : 'few', x.verdict === 'helps' ? 'r_helps' : 'r_neutral', { a: r1(x.reach_with), b: r1(x.reach_without) }, 1000 * x.share)
    case 'keystone':
      if (x.verdict === 'key') return R('key', 'k_key', { n: x.lost.length, e: x.episodes }, 100 * x.lost.length)
      if (x.verdict === 'path') return R('key', 'k_path', { n: x.longer.length }, x.longer.length)
      return x.verdict === 'safe' ? R('few', 'k_safe', { n: x.tested }, 2) : null
    case 'fingerprint':
      return x.verdict === 'two' ? R('check', 'f_two', { a: x.odd, b: x.judged }, x.level === 'likely' ? 300 : 200) : x.verdict === 'moved' ? R('check', 'f_moved', {}, 50) : null
    case 'collisions': return R('jam', 'c_jam', { g: x.gateway.title, a: pct(x.loss_near), b: pct(x.loss_usual) }, 100 * x.loss_near)
    case 'witnesses': return x.verdict === 'differs' ? R('check', `w_${x.why[0]}`, { n: x[x.why[0]], m: x.shared }, 40) : null
    case 'beacons':
      if (x.kind === 'gateway') return R('silent', `b_${x.verdict}`, { n: x.beacons ?? 0 }, 500)
      return x.verdict === 'silent' ? R('silent', 'b_silent', { k: x.missed_now ?? 0 }, 100) : x.verdict === 'loses' ? R('silent', 'b_loses', { a: x.lost ?? 0, b: x.expected }, 50) : null
    case 'chorus': return R('jam', 'h_choir', { n: x.size, m: r1(x.period_min) }, x.size)
    case 'power': return R('silent', 'p_out', { n: x.nodes }, 80)
    case 'spill': return x.verdict === 'spills' ? R('check', 'i_spill', { n: r1(x.per_hour) }, 400) : null
  }
}
function who(src: AirSrc, x: any): Pick<AirSubject, 'id' | 'node' | 'title' | 'gw' | 'group'> {
  if (src === 'witnesses') return { id: x.gateway.id, node: x.gateway.id, title: x.gateway.title, gw: true }
  if (src === 'beacons' && x.kind === 'gateway') return { id: x.gateway.id, node: x.gateway.id, title: x.gateway.title, gw: true }
  if (src === 'chorus') return { id: `choir:${x.subject}`, node: null, title: '', gw: false, group: 'choir' }
  if (src === 'power') return { id: `power:${x.subject}`, node: null, title: '', gw: false, group: 'outage' }
  if (x.node) return { id: x.node.id, node: x.node.id, title: x.node.title, gw: false }
  return { id: x.subject, node: null, title: (x.candidates ?? []).slice(0, 3).map((c: any) => c.title).join(', '), gw: false, group: x.subject === 'unknown' ? 'unknown' : 'one_of' }
}

/** Рафтът на устройството е най-сериозната му причина; другите остават като бележка („помага“ и „ключов“ едновременно). */
export function buildBoard(data: Partial<Record<AirSrc, any[]>>): Record<AirShelf, AirSubject[]> {
  const m = new Map<string, AirSubject>()
  for (const src of AIR_SRC) for (const x of data[src] ?? []) {
    const r = reason(src, x)
    if (!r) continue
    const w = who(src, x)
    const s = m.get(w.id) ?? { ...w, shelf: 'few' as AirShelf, reasons: [], also: [] }
    s.gw ||= w.gw
    s.reasons.push({ ...r, raw: x })
    m.set(w.id, s)
  }
  const out = Object.fromEntries(AIR_SHELVES.map((k) => [k, [] as AirSubject[]])) as Record<AirShelf, AirSubject[]>
  // „за проверка“ и „мълчи“ не бива да скриват, че устройството пречи; „ключов“ е по-важно от „помага“
  const rank: Record<AirShelf, number> = { hurts: 0, key: 1, jam: 2, check: 3, silent: 4, helps: 5, few: 6 }
  for (const s of m.values()) {
    s.reasons.sort((a, b) => rank[a.shelf] - rank[b.shelf] || b.weight - a.weight)
    s.shelf = s.reasons[0].shelf
    s.also = [...new Set(s.reasons.slice(1).map((r) => r.shelf))].filter((k) => k !== s.shelf && k !== 'few')
    out[s.shelf].push(s)
  }
  for (const k of AIR_SHELVES) out[k].sort((a, b) => b.reasons[0].weight - a.reasons[0].weight || a.title.localeCompare(b.title))
  return out
}

/** Кои устройства засяга находката. Различните проверки ги пращат различно: възел, списък от обекти, списък от имена или само брой. */
export function idsOf(s: AirSubject): string[] {
  if (s.node) return [s.node]
  const r = s.reasons[0]?.raw ?? {}, list = (x: unknown): any[] => (Array.isArray(x) ? x : [])
  return [...list(r.candidates), ...list(r.gateways), ...list(r.plan)].map((c) => (typeof c === 'string' ? c : c?.id ?? c?.node ?? c?.gateway)).filter((x): x is string => typeof x === 'string')
}
