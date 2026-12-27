import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fitView, keepIn, layoutTree, zoomAt } from '../src/core/nettree.ts'
import type { TCell } from '../src/core/nettree.ts'

const C: TCell = { gw: 130, gh: 60, nw: 124, nh: 30, dot: 10, dots: 2, top: 150, gap: 30, pad: 24 }
const mk = (nb: number, ng: number, nn: number) => {
  const bs = Array.from({ length: nb }, (_, b) => ({ id: `b${b}`, gws: Array.from({ length: ng }, (_, i) => `g${b}-${i}`) }))
  const all = bs.flatMap((b) => b.gws)
  return { bs, ns: Array.from({ length: nn }, (_, i) => ({ id: `n${i}`, via: Array.from({ length: 1 + (i % 4) }, (_, j) => all[(i * 7 + j * 3) % all.length]) })) }
}
for (const [nb, ng, nn, vw, vh] of [[1, 62, 181, 1690, 800], [2, 76, 400, 1690, 800], [2, 76, 400, 3600, 1800], [4, 9, 30, 1690, 800], [1, 1, 5, 1690, 800]] as const) {
  test(`дървото: ${nb} bridges × ${ng} гейта, ${nn} възела в ${vw}×${vh} — всичко се вижда и нищо не се застъпва`, () => {
    const { bs, ns } = mk(nb, ng, nn), L = layoutTree(bs, ns, C, vw, vh)
    assert.equal(L.gws.length, nb * ng)
    const solo = ns.filter((n) => new Set(n.via).size === 1)
    assert.equal(L.nodes.length + L.dots.length + L.more.reduce((a, m) => a + m.n, 0), nn)
    assert.ok(L.dots.length <= solo.length)
    const free = (P: { x: number; y: number }[], w: number) => { const row = new Map<number, number[]>(); P.forEach((p) => row.set(p.y, [...(row.get(p.y) ?? []), p.x])); for (const xs of row.values()) { xs.sort((a, b) => a - b); for (let i = 1; i < xs.length; i++) assert.ok(xs[i] - xs[i - 1] >= w - 8, `${xs[i] - xs[i - 1]}`) } }
    free(L.gws, C.gw); free(L.nodes, C.nw)
    for (const p of [...L.gws, ...L.nodes]) assert.ok(p.x >= 0 && p.x <= L.W && p.y <= L.H, 'извън рисунката')
    const f = fitView(L.W, L.H, vw, vh); assert.ok(L.W * f.k <= vw + 1 && L.H * f.k <= vh + 1, 'не се събира')
  })
}
test('гейт през два bridges се рисува веднъж; с „име на всички“ няма точки', () => {
  const L = layoutTree([{ id: 'a', gws: ['x', 'y'] }, { id: 'b', gws: ['y', 'z'] }], [{ id: 'n', via: ['x'] }, { id: 'm', via: ['няма'] }], C, 1000, 600, true)
  assert.deepEqual(L.gws.map((g) => g.id).sort(), ['x', 'y', 'z']); assert.deepEqual([L.nodes.length, L.dots.length], [1, 0])
})
test('приближаването държи точката под мишката и рисунката не се губи', () => {
  const v = zoomAt({ k: 1, x: 10, y: 20 }, 2, 110, 120, .5)
  assert.deepEqual([(110 - v.x) / v.k, (120 - v.y) / v.k], [100, 100])
  assert.equal(keepIn({ k: 1, x: 9999, y: 0 }, 500, 500, 800, 600).x, 720)
})
