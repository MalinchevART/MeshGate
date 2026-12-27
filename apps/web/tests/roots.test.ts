import assert from 'node:assert/strict'
import { test } from 'node:test'
import { frontRow, layoutRoots } from '../src/core/roots.ts'

const P = [{ id: 'a', x: 100, w: 110 }, { id: 'b', x: 400, w: 330 }]
test('възелът е веднъж, под гейта, който го чува най-много; чутите от 2+ са най-горе', () => {
  const r = layoutRoots(P, [{ id: 'n1', n: 90, via: [{ gw: 'a', n: 90 }] }, { id: 'n2', n: 5, via: [{ gw: 'b', n: 1 }, { gw: 'a', n: 4 }] }, { id: 'x', n: 1, via: [{ gw: 'z', n: 1 }] }], 0, 100, 20)
  assert.deepEqual(r.items.map((i) => [i.id, i.pk, i.many]), [['n2', 'a', true], ['n1', 'a', false]])
  assert.equal(r.items[0].y < r.items[1].y, true)
})
test('каквото не се побира, се брои, и нищо не се застъпва', () => {
  const N = Array.from({ length: 40 }, (_, i) => ({ id: `n${i}`, n: i, via: [{ gw: i < 20 ? 'a' : 'b', n: 1 }] })), r = layoutRoots(P, N, 0, 100, 20)
  assert.equal(r.items.length + r.more.reduce((a, m) => a + m.n, 0), 40)
  assert.equal(new Set(r.items.map((i) => `${i.x}|${i.y}`)).size, r.items.length)
  assert.ok(r.items.filter((i) => i.pk === 'b').length > r.items.filter((i) => i.pk === 'a').length)   // по-широкият има повече колони
})
test('нито един гейт не се губи: отпред + отзад = всички; извиканият е отпред', () => {
  const g = (z: string, n: number) => ({ z, list: Array.from({ length: n }, (_, i) => ({ id: `${z}${i}` })) })
  for (const [open, call] of [[null, null], ['external', null], [null, 'external90']] as const) {
    const r = frontRow([g('own', 4), g('external', 100), g('unknown', 6)], 15, open, call), n = (L: { list: unknown[] }[]) => L.reduce((a, x) => a + x.list.length, 0)
    assert.equal(n(r.front) + n(r.back), 110); assert.ok(n(r.front) <= 15)
    if (!open) assert.equal(r.front[0].list.length, 4)
    if (call) assert.ok(r.front[1].list.some((x) => x.id === call))
  }
})
