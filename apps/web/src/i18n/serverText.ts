/* Текстовете от сървъра на езика на интерфейса.
 * Сървърът говори български; при английски изглед api() минава отговора оттук.
 *  · точен текст или шаблон с {} (стойността вътре също се превежда)
 *  · имена на възли, канали и текстове от мрежата не се пипат
 *  · непознат текст остава какъвто е */
type Pair = [string, string]
interface Tpl { re: RegExp; lit: string; out: (string | number)[] }

const CYR = /[\u0400-\u04FF]/
const LETTERS = /[\u0400-\u04FF]/g
/** писано от хора или дошло от ефира — никога не се превежда */
const RAW = new Set(['payload', 'raw', 'decoded', 'long_name', 'short_name', 'longname', 'shortname', 'alias', 'message_text', 'definition', 'conditions'])
/** може да е име, дадено от човек: превежда се само дълъг познат текст (фабричните имена) */
const NAMEY = new Set(['name', 'gateway_name', 'node_name', 'culprit_name', 'from_name', 'channel', 'text', 'username', 'notes', 'topic', 'who'])
/** имена, които системата слага сама */
const AUTO = /^(MeshGate - |(?:Спри|Пусни|Ограничи) .*[↓↑] |изтрит мост |Брои: |До \d+\/мин|Мост |вътрешна|външна)|.\sпрез\s./
const CODE = /^([a-z_]+):\s+(?=\S)/

let exact = new Map<string, string>()
let tpls: Tpl[] = []
/** къси шаблони („{} от {}“): пробват се чак след разрязването на изречения */
let weak: Tpl[] = []
let memo = new Map<string, string>()
let ready = false

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

function template(bg: string, en: string): Tpl | null {
  const marks: string[] = []
  const lits = bg.split(/\{\{\}\}|\{\w*\}/)
  bg.replace(/\{\{\}\}|\{\w*\}/g, (m) => { marks.push(m); return m })
  if (!lits.some((l) => (l.match(LETTERS) ?? []).length >= 1)) return null
  let re = '^'
  lits.forEach((l, i) => {
    re += esc(l)
    if (i < marks.length) re += marks[i] === '{{}}' ? '\\{([\\s\\S]*?)\\}' : '([\\s\\S]*?)'
  })
  const names = marks.map((m) => m.replace(/[{}]/g, ''))
  const out: (string | number)[] = []
  let pos = 0, last = 0
  en.replace(/\{\{\}\}|\{\w*\}/g, (m, at: number) => {
    out.push(en.slice(last, at)); last = at + m.length
    const nm = m.replace(/[{}]/g, '')
    const idx = nm ? names.indexOf(nm) : names.findIndex((x, i) => !x && i >= pos)
    if (!nm) pos = idx + 1
    if (m === '{{}}') { out.push('{', idx, '}') } else out.push(idx)
    return m
  })
  out.push(en.slice(last))
  return { re: new RegExp(re + '$'), lit: lits.reduce((a, b) => (b.length > a.length ? b : a), ''), out }
}

export function loadServerPairs(pairs: Pair[]): void {
  exact = new Map(); tpls = []; memo = new Map()
  const add = (bg: string, en: string) => {
    if (!exact.has(bg)) exact.set(bg, en)
    if (/\{\w*\}/.test(bg)) { const t = template(bg, en); if (t) tpls.push(t) }
  }
  for (const [bg, en] of pairs) {
    add(bg, en)
    const c = CODE.exec(bg), d = CODE.exec(en)
    if (c && d && c[1] === d[1]) add(bg.slice(c[0].length), en.slice(d[0].length))
    if (bg !== bg.trim()) add(bg.trim(), en.trim())
    // парчета, които сървърът лепи пред или след стойност: „гейт “ + име
    if (/\s$/.test(bg)) { const t = template(bg + '{}', en + '{}'); if (t) tpls.push(t) }
    if (/^\s/.test(bg)) { const t = template('{}' + bg, '{}' + en); if (t) tpls.push(t) }
  }
  const weight = (t: Tpl) => t.re.source.length
  tpls.sort((a, b) => weight(b) - weight(a))
  const few = (t: Tpl) => (t.re.source.match(LETTERS) ?? []).length < 8
  weak = tpls.filter(few); tpls = tpls.filter((t) => !few(t))
  ready = true
}

let loading: Promise<void> | null = null
/** Речникът се дърпа веднъж, първия път, когато изгледът е на английски. */
export function ensureServerPairs(): Promise<void> {
  if (ready) return Promise.resolve()
  loading ??= import('./server.en.ts').then((m) => loadServerPairs(m.SERVER_EN)).catch(() => { loading = null })
  return loading
}

/** непознат цял текст се реже първо на изречения, после на все по-дребни части */
const SEPS = [/(\n+)/, /(; |\. (?=[\u0400-\u04FF]))/, /( · )/, /( — | → )/, /(: )/, /( \(|\)$|\) |, |„|“)/]

function look(s: string, depth: number, list: Tpl[] = tpls): string | null {
  const hit = exact.get(s)
  if (hit !== undefined) return hit
  for (const t of list) {
    if (!s.includes(t.lit)) continue
    const m = t.re.exec(s)
    if (!m) continue
    return t.out.map((p) => (typeof p === 'string' ? p : depth > 0 ? tr(m[p + 1] ?? '', depth - 1) : m[p + 1] ?? '')).join('')
  }
  return null
}

function tr(s: string, depth: number): string {
  if (!s || !CYR.test(s)) return s
  const whole = look(s, depth)
  if (whole !== null) return whole
  const trimmed = s.trim()
  if (trimmed !== s) return s.replace(trimmed, () => tr(trimmed, depth))
  if (depth <= 0) return s
  let sep = SEPS.slice(0, 2).find((x) => s.split(x).length > 1)
  if (!sep) {
    const small = look(s, depth, weak)
    if (small !== null) return small
    if (s.endsWith('.')) { const x = look(s.slice(0, -1), depth) ?? look(s.slice(0, -1), depth, weak); if (x !== null) return x + '.' }
    sep = SEPS.slice(2).find((x) => s.split(x).length > 1)
  }
  if (!sep) return s
  const parts = s.split(sep)
  return parts.map((p, i) => (i % 2 ? p : p ? tr(p, depth - 1) : p)).join('')
}

/** Един текст. */
export function serverText(s: string): string {
  if (!ready || !CYR.test(s)) return s
  const m = memo.get(s)
  if (m !== undefined) return m
  const r = tr(s, 8)
  if (memo.size > 8000) memo.clear()
  memo.set(s, r)
  return r
}

/** Цял отговор: сменя текстовете на място. */
export function serverData<T>(d: T, key = ''): T {
  if (!ready) return d
  if (typeof d === 'string') {
    if (!CYR.test(d) || RAW.has(key)) return d
    if (NAMEY.has(key) && (d.match(LETTERS) ?? []).length < 12 && !AUTO.test(d)) return d
    return serverText(d) as T
  }
  if (Array.isArray(d)) { for (let i = 0; i < d.length; i++) { const v = d[i]; if (v && (typeof v === 'object' || typeof v === 'string')) d[i] = serverData(v, key) } return d }
  if (d && typeof d === 'object') {
    for (const k of Object.keys(d)) {
      if (RAW.has(k)) continue
      const v = (d as any)[k]
      if (v && (typeof v === 'object' || typeof v === 'string')) (d as any)[k] = serverData(v, k)
    }
  }
  return d
}
