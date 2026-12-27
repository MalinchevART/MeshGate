/* Е1ж стъпка 4 — живинката в графиките на мониторинга: пътищата на частиците, общата верига и закачането по графики. */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { bezPt, polyPt, uAtX, vertexU } from '../src/core/motion/paths.ts'

const near = (a: number, b: number, e = 1e-6) => Math.abs(a - b) <= e

test('polyPt върви равномерно по дължина и спира в краищата', () => {
  const p = polyPt([[0, 0], [100, 0], [100, 100]])
  assert.deepEqual(p(0), [0, 0]); assert.deepEqual(p(1), [100, 100])
  assert.deepEqual(p(0.5), [100, 0])
  assert.deepEqual(p(0.25), [50, 0]); assert.deepEqual(p(0.75), [100, 50])
  assert.deepEqual(p(-1), [0, 0]); assert.deepEqual(p(2), [100, 100])
})

test('uAtX и vertexU: влакчето спира точно на контролния пункт', () => {
  const pts: [number, number][] = [[100, 40], [500, 40]]
  assert.ok(near(uAtX(pts, 300), 0.5, 1e-6))
  assert.ok(near(polyPt(pts)(uAtX(pts, 237))[0], 237, 1e-6))
  assert.deepEqual(vertexU([[0, 0], [30, 0], [30, 10]]), [0, 0.75, 1])
})

test('bezPt минава през началото и края', () => {
  const b = bezPt(0, 0, 50, 0, 50, 100, 100, 100)
  assert.deepEqual(b(0), [0, 0]); assert.deepEqual(b(1), [100, 100])
  assert.deepEqual(b(0.5), [50, 50])
})

test('общата верига: работи само при „пълно“ и видим раздел; при „спокойно“ спира изцяло и се връща при смяна на data-motion', async () => {
  let attr = 'full', hidden = false
  const q: ((t: number) => void)[] = []
  let mo: (() => void) | null = null
  const g = globalThis as any
  g.document = { documentElement: { getAttribute: () => attr }, get hidden() { return hidden } }
  g.requestAnimationFrame = (f: (t: number) => void) => { q.push(f); return q.length }
  g.cancelAnimationFrame = () => { q.length = 0 }
  g.MutationObserver = class { constructor(cb: () => void) { mo = cb } observe() {} disconnect() {} }
  const { onTick, tickerSubs, liveNow } = await import('../src/core/motion/ticker.ts')
  let n = 0
  const off = onTick(() => { n++ })
  const step = () => { const f = q.shift(); f?.(performance.now()) }
  step(); assert.equal(n, 1)
  attr = 'calm'; assert.equal(liveNow(), false); step(); assert.equal(n, 1, 'спокойно = нула кадри')
  assert.equal(q.length, 0, 'при „спокойно“ веригата не иска нови кадри (не буди процесора)')
  attr = 'full'; mo!(); assert.equal(q.length, 1, 'смяната на data-motion я връща'); step(); assert.equal(n, 2)
  hidden = true; assert.equal(liveNow(), false, 'скрит раздел: събитията не раждат частици'); step(); assert.equal(n, 2, 'скрит раздел = нула кадри')
  hidden = false; step(); assert.equal(n, 3)
  off(); assert.equal(tickerSubs(), 0); assert.equal(q.length, 0, 'без абонати веригата спира')
})

test('сянката на манометъра е делът ПРЕДИ ЧАС, не в началото на текущия час', async () => {
  const { ghostShare } = await import('../src/core/motion/ghost.ts')
  const H = 3600e3, now = 10 * H + 5 * 60e3   // 10:05
  // 9:00–10:00 по 100 получени, 50 спрени (50 %); 8:00–9:00 по 100 и 10 (10 %); 10:00–10:05 — 100 и 50
  const hb = [{ t: 8 * H, step: H, recv: 100, blk: 10 }, { t: 9 * H, step: H, recv: 100, blk: 50 }, { t: 10 * H, step: H, recv: 100, blk: 50 }]
  // преди час = до 9:05: 100 + 100·5/60 получени, 10 + 50·5/60 спрени → ≈ 13,1 %; сега 210/300 → 36,7 % (стрелката е на същата основа)
  const gh = ghostShare(hb, now, 36.6667)!
  assert.ok(Math.abs(gh - ((10 + 50 / 12) / (100 + 100 / 12)) * 100) < 0.01, `получено ${gh}`)
  // старата грешка (без последната кофа = началото на часа) даваше 30 % — далеч от истинското
  assert.ok(Math.abs(gh - 30) > 10)
  const mins = Array.from({ length: 120 }, (_, k) => ({ t: now - (120 - k) * 60e3, step: 60e3, recv: 10, blk: k < 60 ? 1 : 9 }))
  assert.ok(Math.abs(ghostShare(mins, now, 50)! - 10) < 1e-9, 'по минути: точно първия час (10 %)')
  assert.equal(ghostShare([], now, 40), null); assert.equal(ghostShare(hb, now, null), null)
})

test('„ново“: първото зареждане не се брои, а влизането на познат гейт в слот не е ново', async () => {
  const { newIdsStep } = await import('../src/core/motion/newIds.ts')
  const st = { known: null as Set<string> | null, fresh: new Map<string, number>() }
  assert.equal(newIdsStep(st, ['a', 'b'], false, 0).size, 0, 'преди данните')
  assert.equal(newIdsStep(st, ['a', 'b'], true, 1000).size, 0, 'първото зареждане')
  assert.deepEqual([...newIdsStep(st, ['a', 'b', 'c'], true, 2000)], ['c'])
  assert.deepEqual([...newIdsStep(st, ['b', 'a', 'c'], true, 3000)], ['c'], 'пренареждане не е ново')
  assert.equal(newIdsStep(st, ['a', 'b', 'c'], true, 7000).size, 0, 'след 4 s вече не е ново')
})

test('звукът, включен преди презареждане, се събужда от първия клик (браузърът не пуска звук без жест)', async () => {
  const g = globalThis as any
  const ev: Record<string, (() => void)[]> = {}
  let resumed = 0
  g.localStorage = { getItem: (k: string) => (k === 'mg.sound' ? '1' : null), setItem: () => {} }
  g.window = { addEventListener: (k: string, f: () => void) => { (ev[k] ??= []).push(f) }, AudioContext: class { state = 'suspended'; resume() { resumed++; this.state = 'running'; return Promise.resolve() } } }
  g.document = g.document ?? { documentElement: { getAttribute: () => 'full' }, hidden: false }
  const s = await import('../src/core/motion/sound.ts')
  assert.equal(s.soundOn(), true)
  assert.equal(s.audioWaiting(), true, 'бутонът казва „чака клик“')
  assert.ok(ev.pointerdown?.length && ev.keydown?.length && ev.storage?.length)
  ev.pointerdown[0]()
  assert.equal(resumed, 1, 'първият клик пуска звука')
  await Promise.resolve()
  assert.equal(s.audioWaiting(), false)
})

const src = (p: string) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8')

test('всяка графика на мониторинга от таблица 4 е закачена на живия език', () => {
  // частици по пътищата: Sankey, Метро, Конвейер — общият слой FlowCanvas + истинските събития от шината
  for (const f of ['looks/noc/Sankey.tsx', 'looks/spatial/MetroMap.tsx', 'looks/noc/Pipeline.tsx']) {
    const s = src(f)
    assert.match(s, /<FlowCanvas /, `${f}: няма слой с частици`)
    assert.match(s, /motionBus\.subscribe/, `${f}: не слуша истинските събития`)
  }
  assert.doesNotMatch(src('looks/spatial/MetroMap.tsx'), /animateMotion/, 'старите вечни точки в Метро са махнати')
  assert.match(src('looks/spatial/Radar.tsx'), /onTick\(/, 'лъчът на радара е на общата верига')
  assert.doesNotMatch(src('looks/spatial/Radar.tsx'), /className="sp-ping"/, 'радарът не пулсира на случаен принцип')
  assert.match(src('looks/noc/Pulse.tsx'), /noc-drops/, 'Пулс: червени капки')
  assert.match(src('looks/noc/Heat.tsx'), /noc-heat__row--sleep/, 'Топлинна карта: заспиване')
  assert.match(src('looks/_shared/charts/Gauge.tsx'), /mgc-ghost/, 'Манометър: сянка')
  assert.match(src('looks/noc/pages/Dashboard.tsx'), /ghost=\{ghost\}/); assert.match(src('looks/spatial/pages/Dashboard.tsx'), /ghost=\{ghost\}/)
  assert.match(src('looks/noc/BridgeViz.tsx'), /useBlockFlash\(\)/, 'Мостове: червен пулс при спрян')
  assert.match(src('looks/noc/BridgeViz.tsx'), /mv-down/, 'Мостове: паднал = пунктир')
  assert.match(src('looks/noc/Compare.tsx'), /noc-cmp__col--both/, 'Сравнение: общите пулсират')
  assert.match(src('looks/noc/pages/Bridges.tsx'), /<Pipeline [^>]*bridge=\{id\}/, 'Конвейерът знае своя мост')
  assert.match(src('looks/noc/Sankey.tsx'), /kill: x\.total > 0 \? x\.deny \/ x\.total : 0/, 'Sankey: червените частици са истинският дял')
  assert.match(src('looks/spatial/MetroMap.tsx'), /useNewIds\(net\.gateways\.map/, 'Метро: „ново“ по всички гейтове')
  assert.match(src('core/motion/flow.tsx'), /if \(!liveNow\(\)\) return false/, 'скрит раздел: spawn не трупа')
})

test('новият код не върти свои анимационни вериги (една обща за екрана)', () => {
  for (const f of ['looks/_shared/pano/Panorama.tsx', 'core/motion/flow.tsx', 'looks/noc/Sankey.tsx', 'looks/spatial/MetroMap.tsx', 'looks/noc/Pipeline.tsx', 'looks/spatial/Radar.tsx', 'looks/noc/Compare.tsx', 'looks/noc/BridgeViz.tsx'])
    assert.doesNotMatch(src(f), /requestAnimationFrame/, f)
})

test('„Движение“: Като Windows следва „намалено движение“, изричното Пълно е живо винаги', async () => {
  const { motionAttr } = await import('../src/core/motion/level.ts')
  assert.equal(motionAttr(undefined, true), 'calm'); assert.equal(motionAttr('auto', true), 'calm'); assert.equal(motionAttr('auto', false), 'full')
  assert.equal(motionAttr('full', true), 'full', 'изричното Пълно печели срещу Windows (иначе на машина с намалено движение нищо не оживява)')
  assert.equal(motionAttr('calm', false), 'calm'); assert.equal(motionAttr('off', false), 'off')
  for (const f of ['looks/spatial/spatial.css', 'styles.css', 'looks/noc/noc.css', 'looks/_shared/pano/pano.css'])
    assert.doesNotMatch(src(f), /prefers-reduced-motion/, `${f}: CSS не пита Windows направо — минава през data-motion`)
})
