import assert from 'node:assert/strict'
import { test } from 'node:test'
import { changed, leaves, levelOf, outranks, toggleBit } from '../src/looks/_shared/admin/rights.ts'

test('отметките дават нива 0–7 и всяко право включва „вижда“', () => {
  assert.equal(toggleBit(0, 2, true), 6)      // настройва → и вижда
  assert.equal(toggleBit(6, 1, true), 7)
  assert.equal(toggleBit(7, 4, false), 0)     // без „вижда“ няма нищо
  assert.equal(toggleBit(5, 1, false), 4)     // махнато „управлява“ оставя „вижда“
  assert.equal(levelOf(['view', 'configure']), 6)
  assert.equal(levelOf([]), 0)
})
test('стълбата: само по-ниско стъпало', () => {
  assert.ok(outranks('admin', 'operator') && outranks('operator', 'viewer'))
  assert.ok(!outranks('admin', 'admin') && !outranks('operator', 'admin') && !outranks('viewer', 'viewer'))
})
test('одитът показва само наистина сменените стойности', () => {
  assert.deepEqual(leaves({ a: 1, b: { c: 2, d: [1] } }, { a: 1, b: { c: 3, d: [1] } }), [{ path: 'b.c', before: 2, after: 3 }])
  assert.deepEqual(leaves({}, { x: 'нов' }), [{ path: 'x', before: undefined, after: 'нов' }])
  assert.deepEqual(changed({ map: 4 }, { map: 4, zones: 0, nodes: 5 }), ['nodes'])
})
