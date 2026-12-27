// План 0.1.0, 1.3: „Кога важи“, непознат порт
import test from 'node:test'
import assert from 'node:assert/strict'
import { WHEN_PRESETS, fromCron, toCron } from '../src/core/when.ts'

test('дни и часове ↔ израз: всеки час и през полунощ', () => {
  const days = [1, 3, 7]
  for (let from = 0; from < 24; from++) for (let to = 1; to <= 24; to++) {
    if (from % 24 === to % 24) continue
    assert.deepEqual(fromCron(toCron({ days, from, to })), { days, from, to }, `${from}-${to}`)
  }
  assert.equal(toCron({ days: [1, 2, 3, 4, 5, 6, 7], from: 0, to: 24 }), '')            // винаги = без прозорец
  assert.equal(toCron({ days: [1, 2, 3, 4, 5], from: 22, to: 6 }), '* 22-23 * * 1-5; * 0-5 * * 2-6')
  assert.equal(toCron({ days: [5], from: 22, to: 6 }), '* 22-23 * * 5; * 0-5 * * 6')       // петък вечер → събота сутрин
  assert.equal(fromCron('* 22-23,0-5 * * 5'), null)                                        // друго значение → показва се като текст
  for (const p of WHEN_PRESETS) assert.ok(fromCron(p.v), p.v)                             // готовите се отварят и като свои
})

test('сложен израз не се разваля: остава като текст', () => {
  for (const c of ['*/5 * * * *', '* * 1 * *', '* 8-10,14-16 * * *', 'x']) assert.equal(fromCron(c), null, c)
})
