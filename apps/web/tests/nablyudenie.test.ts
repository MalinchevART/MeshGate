// „Наблюдение“: цветовете, състоянията, какво казва пакетът, картата, „Кой пречи“ по устройства, менюто и помощта на всяка страница.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { blinks, cluster, counts, hopsOf, inGroup, problems, sayOf, shelfOf, snrTone, wallGateways } from '../src/core/mon.ts'
import type { MonNet, MonNode } from '../src/core/mon.ts'
import { buildBoard } from '../src/core/airboard.ts'
import { ROUTES, resolvePath } from '../src/core/routes.ts'
import { bg } from '../src/i18n/bg.ts'
import { en } from '../src/i18n/en.ts'

const now = Date.parse('2026-12-26T12:00:00Z')
const N = (id: string, x: Partial<MonNode> = {}): MonNode => ({ id, name: id, state: 'online', gws: 0, n24: 0, last: '2026-12-26T11:55:00Z', named: true, ...x })
const G = (health: any, x: any = {}) => ({ health, last: '2026-12-26T11:00:00Z', behind: 0, only: 0, packets: 1, recent: 1, usual: 1, bridges: [], direct: true, ...x })

test('четирите цвята: границите са 5, 0 и −7 dB', () => {
  assert.deepEqual([12, 5, 4.9, 0, -0.1, -7, -7.1, null].map((v) => snrTone(v)), ['good', 'good', 'fair', 'fair', 'poor', 'poor', 'bad', 'none'])
  assert.match(readFileSync('../api/app/routes/devices.py', 'utf8'), /"good_db": 5[^}]*"fair_db": 0[^}]*"poor_db": -7/)
})
test('група „моите“ включва и възлите, чути през мой гейт', () => {
  const g = N('!a', { mine: true }), n = N('!b', { via: [{ gw: '!a', n: 3, direct: 1, snr: 1 }] }), o = N('!c')
  const by = new Map([g, n, o].map((x) => [x.id, x]))
  assert.deepEqual([g, n, o].map((x) => inGroup(x, 'mine', new Set(), by)), [true, true, false])
  assert.deepEqual([g, n, o].map((x) => inGroup(x, 'pick', new Set(['!c']), by)), [false, false, true])
})
test('всеки възел е точно на един рафт; отишлият си е над 7 дни', () => {
  assert.equal(shelfOf(N('!a', { mine: true, last: '2026-11-01T00:00:00Z' }), now), 'mine')
  assert.equal(shelfOf(N('!a', { last: '2026-12-18T11:00:00Z' }), now), 'gone')
  assert.equal(shelfOf(N('!a', { named: false }), now), 'unnamed')
  assert.equal(shelfOf(N('!a'), now), 'known')
})
test('какво казва пакетът: дума за всеки вид, на двата езика', () => {
  const all = [sayOf('meshtastic-text', { text: 'здравей' }, false), sayOf('meshtastic-text', undefined, true), sayOf('meshtastic-encrypted', undefined, false), sayOf('meshtastic-nodeinfo', { name: 'X' }, false), sayOf('meshtastic-nodeinfo', undefined, false),
    sayOf('meshtastic-map', { name: 'X', lat: 1, lng: 2 }, false), sayOf('meshtastic-map', undefined, false), sayOf('meshtastic-position', { lat: 42.1, lng: 23.2 }, false), sayOf('meshtastic-position', {}, false), sayOf('meshtastic-telemetry', { battery: 101 }, false), sayOf('meshtastic-telemetry', { battery: 81.6 }, false),
    sayOf('meshtastic-telemetry', { temperature: 2.7 }, false), sayOf('meshtastic-telemetry', {}, false), sayOf('meshtastic-neighbor', { neighbors: 4 }, false), sayOf('meshtastic-neighbor', {}, false), sayOf('meshtastic-traceroute', { route: 2 }, false), sayOf('meshtastic-traceroute', {}, false), sayOf('meshtastic-routing', {}, false), sayOf('meshtastic-routing', { ack_error_reason: 'NO_ROUTE' }, false),
    sayOf('meshtastic-range_test_app', {}, false, 'msh/x'), sayOf('binary', undefined, false, 'nm/x')]
  assert.deepEqual(all.map((x) => x.k), ['text', 'pki', 'closed', 'name', 'name0', 'map_name', 'map', 'pos', 'pos0', 'power', 'batt', 'temp', 'tele', 'nb', 'nb0', 'route', 'route0', 'ack', 'nack', 'other', 'plain'])
  for (const d of [bg, en] as Record<string, string>[]) for (const x of all) {
    const s = d[`mo.say.${x.k}`]; assert.ok(s, x.k)
    assert.deepEqual([...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort(), Object.keys(x.v ?? {}).sort(), x.k)
  }
  assert.equal(hopsOf({ hop_start: 5, hop_limit: 3 }), 2); assert.equal(hopsOf({ hop_start: 0, hop_limit: 3 }), null)
})
test('карта: мига само паднал следен гейт; проблемите — нашите отпред; изгледите филтрират', () => {
  const nodes = [N('!1', { g: G('down'), mine: true }), N('!2', { g: G('down', { behind: 9 }) }), N('!3', { g: G('up'), fav: true }), N('!4', { g: G('gone') }), N('!5', { g: G('deaf') }), N('!6')]
  const net = { nodes, bridges: [{ id: 'b', name: 'B', enabled: true, direction: 'in', health: 'down', error: 'x', n24: 0, last: null }, { id: 'c', name: 'C', enabled: false, direction: 'in', health: 'off', error: null, n24: 0, last: null }], ts: '', watched: 2, groups: {} } as MonNet
  assert.deepEqual(nodes.filter(blinks).map((n) => n.id), ['!1'])
  assert.deepEqual(problems(net).map((p) => p.id), ['b', '!1', '!2', '!5'])
  assert.deepEqual(wallGateways(nodes, 'mine').map((n) => n.id), ['!1', '!3']); assert.deepEqual(wallGateways(nodes, 'bad').map((n) => n.id), ['!1', '!2', '!5'])
  assert.deepEqual(counts(net), { up: 1, warn: 1, down: 3 })
})
test('купчини: близките са заедно и през границата на клетка, далечните — отделно, нищо не се губи', () => {
  const pts = [{ x: 49, y: 10 }, { x: 52, y: 10 }, { x: 300, y: 10 }]
  assert.deepEqual(cluster(pts, 50).map((c) => c.length), [2, 1])
})
test('„Кой пречи“: един рутер = един ред с всичките му причини, на най-сериозния рафт', () => {
  const node = { id: '!a', title: 'A' }
  const b = buildBoard({ roles: [{ verdict: 'helps', node, share: 0.5, reach_with: 3, reach_without: 1 }], keystone: [{ verdict: 'key', node, lost: [1, 2], episodes: 4 }], beacons: [{ kind: 'node', verdict: 'silent', node, missed_now: 3, expected: 9 }] })
  assert.equal(Object.values(b).flat().length, 1)
  assert.equal(b.key[0].reasons.length, 3); assert.deepEqual(b.key[0].also.sort(), ['helps', 'silent'])
})
test('всяка причина в „Кой пречи“ има текст със същите променливи', () => {
  const src = readFileSync('src/core/airboard.ts', 'utf8')
  const keys = new Set([...src.matchAll(/'([a-z]_[a-z]+)'/g)].map((m) => m[1])); for (const k of ['w_hops', 'w_size', 'w_late', 'b_silent', 'b_loses']) keys.add(k)
  assert.ok(keys.size >= 15); for (const k of keys) for (const d of [bg, en] as any[]) assert.ok(d[`mo.air.${k}`], k)
})
test('меню „Наблюдение“: шест страници в един ред; старите адреси водят на новите места', () => {
  assert.deepEqual(ROUTES.filter((r) => r.group === 'monitoring' && r.nav).map((r) => (bg as any)[r.titleKey]), ['Обзор', 'Време и полезност', 'Кой пречи', 'Възли', 'Пакети', 'Карта'])
  assert.ok(!ROUTES.some((r) => r.id === 'health' || r.id === 'monitor-utility'))
  assert.match(readFileSync('src/core/routes.ts', 'utf8'), /'\/monitor\/utility': '\/monitor\/time', '\/health': '\/broker'/)
  assert.ok(resolvePath('/monitor/time'))
})
test('всяка страница от менюто има текст за „? Help“', () => {
  const own = new Set(['points', 'testnet', 'help'])
  for (const r of ROUTES.filter((x) => x.nav && !own.has(x.id))) for (const d of [bg, en] as any[]) assert.ok(d[`g.${r.id}.what`] || (r.parent && d[`g.${r.parent}.what`]), r.id)
})
