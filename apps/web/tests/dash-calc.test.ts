import { test } from 'node:test'
import assert from 'node:assert/strict'
import { byMonth, compare, shareLimits } from '../src/looks/_shared/dash/calc.ts'
test('границите на „Дял спряно“ са едни и същи: поне 20 %, при повече данни — по обичайното', () => {
  assert.deepEqual(shareLimits({ n: 5, hi: 80 }), { warn: 20, bad: 35 }); assert.deepEqual(shareLimits({ n: 60, hi: 42.4 }), { warn: 42, bad: 57 }); assert.deepEqual(shareLimits({ n: 60, hi: 3 }), { warn: 20, bad: 35 })
})
test('сравнението е само по дните с данни от двата периода, без днешния', () => {
  assert.equal(compare(Array(30).fill(110), Array(30).fill(100)), 10); assert.equal(compare(Array(30).fill(110), [...Array(25).fill(null), 100, 100, 100, 100, 100]), null); assert.equal(compare([1], null), null)
  assert.equal(compare([...Array(29).fill(100), 1], Array(30).fill(100)), 0)
})
test('годината се събира по месеци', () => { assert.deepEqual(byMonth([{ t: '2026-11-30T00', packets: 2 }, { t: '2026-12-01T00', packets: 3 }, { t: '2026-12-02T00', packets: 4 }]).map((x) => x.packets), [2, 7]) })

test('история: тенденцията пропуска празните дни, седмицата тръгва от понеделник, днешният ден не се брои', async () => {
  const { trend, week2week, weekdays } = await import('../src/looks/_shared/dash/calc.ts')
  assert.deepEqual(trend([10, 0, 20, 30], 7), [null, null, null, 20])
  assert.deepEqual(weekdays([{ t: '2026-12-21T00:00:00Z', packets: 8 }, { t: '2026-12-22T00:00:00Z', packets: 0 }, { t: '2026-12-23T00:00:00Z', packets: 99 }]), [8, 0, 0, 0, 0, 0, 0])
  assert.equal(week2week([...Array(7).fill(10), ...Array(7).fill(15), 1]), 50)
})
