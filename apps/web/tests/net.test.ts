import { test } from 'node:test'
import assert from 'node:assert/strict'
import { accGroup, branches, pathOf } from '../src/core/net.ts'
import type { MonNet, MonNode } from '../src/core/mon.ts'

const g = (id: string, bridges: string[], direct = false, health = 'up'): MonNode => ({ id, name: id, state: 'online', gws: 0, n24: 5, g: { health, last: '', behind: 1, only: 0, packets: 5, recent: 1, usual: 1, bridges, direct } } as any)
const n = (id: string, ...gw: string[]): MonNode => ({ id, name: id, state: 'online', gws: gw.length, n24: 3, via: gw.map((x) => ({ gw: x, n: 1, direct: 1, snr: 3 })) } as any)
const net: MonNet = { ts: '', watched: 0, groups: {}, bridges: [{ id: 'B1', name: 'BG', enabled: true, direction: 'inbound', health: 'up', error: null, n24: 9, last: null }, { id: 'B2', name: 'X', enabled: false, direction: 'inbound', health: 'off', error: null, n24: 0, last: null }],
  nodes: [g('G1', ['B1']), g('G2', ['B1'], true), g('G3', [], true), n('a', 'G1'), n('b', 'G1', 'G2', 'G3')] }
const by = new Map(net.nodes.map((x) => [x.id, x]))

test('дървото: гейт през bridge и направо стои в двата клона, изключен празен bridge не се рисува', () => {
  const B = branches(net)
  assert.deepEqual(B.map((b) => [b.id, b.gws.map((x) => x.n.id).sort()]), [['B1', ['G1', 'G2']], ['direct', ['G2', 'G3']]])
  assert.equal(B[0].gws.find((x) => x.n.id === 'G1')!.heard, 2)
})
test('радио зад MeshControl стои само в неговия сектор, а не като „директно“', () => {
  const m = { ...g('M1', [], true), suite: true } as MonNode; m.g!.sid = 'S1'
  const N2: MonNet = { ...net, suites: [{ id: 'S1', product: 'meshcontrol', name: 'Вкъщи', last: null, up: true }], nodes: [...net.nodes, m, n('c', 'M1', 'G1')] }
  const B = branches(N2)
  assert.deepEqual(B.map((b) => [b.id, b.suite ?? '', b.gws.map((x) => x.n.id).sort()]), [['S1', 'meshcontrol', ['M1']], ['B1', '', ['G1', 'G2']], ['direct', '', ['G2', 'G3']]])
  const p = pathOf('c', new Map(N2.nodes.map((x) => [x.id, x])), B)
  assert.deepEqual([...p.bridges].sort(), ['B1', 'S1'])
})
test('клик на възел осветява всичките му пътища до ядрото', () => {
  const p = pathOf('b', by)
  assert.deepEqual([[...p.gws].sort(), [...p.bridges].sort()], [['G1', 'G2', 'G3'], ['B1', 'direct']])
  assert.equal(pathOf(null, by).gws.size, 0)
})
test('клик на гейт или bridge осветява и всичко зад него', () => {
  const B = branches(net)
  assert.deepEqual([...pathOf('G1', by, B).nodes].sort(), ['a', 'b']); assert.deepEqual([...pathOf('G1', by, B).bridges], ['B1'])
  const q = pathOf('B1', by, B); assert.deepEqual([[...q.gws].sort(), [...q.nodes].sort()], [['G1', 'G2'], ['a', 'b']])
})
test('групите на акаунтите', () => {
  assert.deepEqual([accGroup({ owner: null, kind: 'suite' }), accGroup({ owner: null, kind: 'gateway' }), accGroup({ owner: null, kind: 'client' }), accGroup({ owner: 'friend', kind: 'client' })], ['suite', 'mine', 'unknown', 'friend'])
})
