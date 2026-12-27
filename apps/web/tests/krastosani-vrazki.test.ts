/* Т. 1 от Е1 (04.12.2026): кръстосаните връзки водят ТОЧНО там, където казват, и целевият екран чете адреса.
 * Повод: ревизията „какво трябва да прави / какво прави“ — връзки с ?view=, ?from=, ?id=, ?rule=, ?node= и котви #…,
 * които целевата страница пренебрегваше (кликът „работи“, но показва грешното или общия списък). */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { navigate } from '../src/core/go.ts'

function walk(dir: string, out: string[] = []): string[] {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.tsx?$/.test(n)) out.push(p)
  }
  return out
}
const SRC = walk('src').map((f) => ({ f, s: readFileSync(f, 'utf8') }))
const ALL = SRC.map((x) => x.s).join('\n')
const ADVICE = readFileSync('../api/app/analytics/point_advice.py', 'utf8')
const read = (f: string) => readFileSync(f, 'utf8')

/** вътрешните връзки: navigate('…'), to="…", to={`…`}, Link to, "to": "…" (съветникът) */
function links(): string[] {
  const out: string[] = []
  const re = /(?:navigate\(\s*|\bto=\{?\s*|\bto:\s*|"to":\s*f?)(['"`])(\/[^'"`]*)\1/g
  for (const src of [ALL, ADVICE]) for (const m of src.matchAll(re)) out.push(m[2])
  return out
}

test('всеки параметър ?x= във връзка се чете от някой екран', () => {
  const params = new Set<string>()
  for (const l of links()) {
    const q = l.split('#')[0].split('?')[1]
    if (!q) continue
    for (const kv of q.split('&')) { const k = kv.split('=')[0]; if (/^[a-z_]+$/.test(k)) params.add(k) }
  }
  const missing = [...params].filter((k) => !new RegExp(`\\.get\\(\\s*'${k}'\\s*\\)`).test(ALL))
  assert.deepEqual(missing, [], `връзки с параметри, които никой не чете: ${missing.join(', ')}`)
})

test('всяка котва #раздел във връзка съществува като id на страница', () => {
  const ids = new Set<string>()
  for (const l of links()) { const h = l.split('#')[1]; if (h && /^[\w-]+$/.test(h)) ids.add(h) }
  assert.ok(ids.size >= 4, 'очакват се котвите att, notify, core, known, gw-mode, lb-account')
  const missing = [...ids].filter((id) => !new RegExp(`id=["'{]+${id}["'}]`).test(ALL))
  assert.deepEqual(missing, [])
})

test('гейтове: ?view, ?pk, ?bridge се четат; „директно“ води към филтъра директно', () => {
  const s = read('src/looks/_shared/gateways/GatewaysScreen.tsx')
  for (const k of ['view', 'pk', 'bridge']) assert.match(s, new RegExp(`query\\.get\\('${k}'\\)`))
  assert.equal(SRC.filter((x) => /(direct|DIRECT)\s*\?\s*'\/gateways'\s*:/.test(x.s) || /direct \? navigate\('\/gateways'\)/.test(x.s)).map((x) => x.f).length, 0)
})

test('пакети: подателят е from (from_node), гейтът е node; профилът на възел води по подателя', () => {
  const s = read('src/looks/_shared/mon/PacketsScreen.tsx')
  assert.match(s, /from: q\.get\('from'\)/)
  assert.match(s, /\}, \[qk\]\)/, 'филтрите не следват адреса при връзка към същата страница')
  assert.match(read('src/looks/noc/pages/Packets.tsx'), /<PacketsScreen /)
  const m = read('src/looks/spatial/pages/Packets.tsx')          // Метро има свой екран: ушите се търсят по подателя
  assert.match(m, /const from = fromIn \?\? p\?\.from \?\? null/)
  assert.match(m, /qs\.set\('from', from\)/)
  assert.doesNotMatch(read('src/looks/noc/pages/Nodes.tsx'), /packets\?node=/)
  assert.match(read('src/looks/_shared/ops/monitor.ts'), /drillNode = \(node: string\) => navigate\(`\/packets\?from=/)
  assert.match(read('../api/app/routes/packets.py'), /from_node = \$/)
  assert.doesNotMatch(s, /FilterButton context=\{\{ from: p\.node/)
})

test('чип на филтър/зона води към точно този обект; Филтри отварят ?id=', () => {
  const s = read('src/components/kit/EntityChip.tsx')
  assert.match(s, /case 'filter': return `\$\{pathFor\('filters'\)\}\?id=/)
  assert.match(s, /case 'zone': return `\$\{pathFor\('zones'\)\}\?zone=/)
  assert.match(read('src/looks/_shared/filters/FiltersStudio.tsx'), /query\.get\('id'\)/)
  assert.match(read('src/looks/noc/pages/PointFilters.tsx'), /\/filters\?id=\$\{encodeURIComponent\(r\.id\)\}/)
})

test('карта ?node=, рутиране ?rule=, клетка гейт×мост фокусира двойката', () => {
  assert.match(read('src/looks/_shared/mon/MapScreen.tsx'), /query\.get\('node'\)/)
  for (const f of ['src/looks/noc/pages/Map.tsx', 'src/looks/spatial/pages/Map.tsx']) assert.match(read(f), /<MapScreen /, f)
  assert.match(read('src/looks/_shared/routing/RoutingStudio.tsx'), /query\.get\('rule'\)/)
  assert.match(read('src/looks/noc/Heat.tsx'), /nocSetFocus\([^)]*\{ gateway: g\.gateway_id, bridge: b\.id \}\)/)
})

test('navigate с котва: адресът е без #, разделът се осветява след рендера на новата страница', () => {
  const pushed: string[] = []
  const cls = new Set<string>()
  let state: 'old' | 'none' | 'new' = 'old'   // на старата страница има раздел със същото id (/gateways/A → /gateways/B#gw-mode)
  const mk = (connected: boolean) => ({ isConnected: connected, scrollIntoView: () => {}, classList: { add: (c: string) => cls.add(c), remove: (c: string) => cls.delete(c) }, offsetWidth: 1 })
  const g = globalThis as any
  g.location = { pathname: '/gateways/A', search: '' }
  g.history = { pushState: (_a: unknown, _b: string, u: string) => { pushed.push(u); g.location = { pathname: u.split('?')[0], search: u.includes('?') ? u.slice(u.indexOf('?')) : '' } }, replaceState: () => {} }
  g.Event = class { type: string; constructor(type: string) { this.type = type } }
  const timers: (() => void)[] = []
  g.window = { dispatchEvent: () => true, scrollTo: () => {}, setTimeout: (fn: () => void) => { timers.push(fn); return 0 } }
  g.document = { getElementById: (id: string) => (id !== 'gw-mode' ? null : state === 'old' ? mk(false) : state === 'new' ? mk(true) : null) }
  navigate('/gateways/B#gw-mode')
  assert.deepEqual(pushed, ['/gateways/B'])
  assert.equal(cls.size, 0, 'синхронно не се осветява нищо (React още не е сменил страницата)')
  timers.shift()!()                 // първи опит: старият елемент вече е откачен → не се брои
  assert.equal(cls.size, 0)
  state = 'none'; timers.shift()!() // данните още не са дошли
  assert.equal(cls.size, 0)
  state = 'new'; timers.shift()!()  // новият раздел е на екрана
  assert.ok(cls.has('mg-flash'))
  timers.length = 0; cls.clear()   // таймерът, който маха осветяването, не ни интересува
  navigate('/gateways/B#gw-mode')   // същата страница: само осветява, без нов запис в историята
  assert.deepEqual(pushed, ['/gateways/B'])
  timers.shift()!()
  assert.ok(cls.has('mg-flash'))
})
