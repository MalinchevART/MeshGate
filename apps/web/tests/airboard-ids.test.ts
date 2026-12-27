import assert from 'node:assert/strict'
import { test } from 'node:test'
import { idsOf } from '../src/core/airboard.ts'
const S = (node: string | null, raw: unknown) => ({ id: 'x', node, title: '', gw: false, reasons: [{ raw }] }) as any
test('„Кой пречи“ с избрана група: броят гейтове не е списък и не чупи страницата', () => {
  assert.deepEqual(idsOf(S(null, { gateways: 4 })), [])
  assert.deepEqual(idsOf(S(null, { gateways: ['!a', { id: '!b' }, { gateway: '!c' }], plan: [{ node: '!d' }] })), ['!a', '!b', '!c', '!d'])
  assert.deepEqual(idsOf(S('!n', { gateways: 4 })), ['!n'])
})
