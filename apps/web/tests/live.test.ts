import { test, mock } from 'node:test'
import assert from 'node:assert/strict'
import { LiveStore } from '../src/core/liveStore.ts'

const flush = () => new Promise((r) => setImmediate(r))

test('дедупликация: 3 абоната на един endpoint = една заявка', async () => {
  let calls = 0
  const s = new LiveStore(async () => { calls++; return { n: calls } })
  const off = [1, 2, 3].map(() => s.subscribe('/x', 0, () => {}))
  await flush()
  assert.equal(calls, 1)
  assert.deepEqual(s.getSnapshot('/x').data, { n: 1 })
  off.forEach((f) => f())
})

test('кеш: нов абонат веднага получава данните и не пуска нова заявка', async () => {
  let calls = 0
  const s = new LiveStore(async () => { calls++; return calls })
  const a = s.subscribe('/c', 0, () => {})
  await flush(); a()
  const b = s.subscribe('/c', 0, () => {})
  assert.equal(s.getSnapshot('/c').data, 1)
  await flush()
  assert.equal(calls, 1)
  b()
})

test('polling по най-малкия интервал + паузa при скрит таб', async () => {
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    let calls = 0, clock = 1000
    const s = new LiveStore(async () => { calls++; return calls }, () => clock)
    const off = [s.subscribe('/p', 1000, () => {}), s.subscribe('/p', 5000, () => {})]
    await flush()
    assert.equal(calls, 1)
    clock += 1000; mock.timers.tick(1000); await flush(); await flush()
    assert.equal(calls, 2)                      // тик на 1000, не на 5000
    s.setVisible(false)
    clock += 10_000; mock.timers.tick(10_000); await flush()
    assert.equal(calls, 2)                      // скрит таб: тишина
    s.setVisible(true)
    await flush()
    assert.equal(calls, 3)                      // връщане: веднага опресняване на остарялото
    off.forEach((f) => f())
    mock.timers.tick(10_000); await flush()
    assert.equal(calls, 3)                      // без абонати: няма таймери
  } finally { mock.timers.reset() }
})

test('грешка пази последните добри данни', async () => {
  let fail = false
  const s = new LiveStore(async () => { if (fail) throw new Error('boom'); return 'ok' })
  const off = s.subscribe('/e', 0, () => {})
  await flush()
  fail = true
  await s.refresh('/e')
  const snap = s.getSnapshot('/e')
  assert.equal(snap.data, 'ok')
  assert.equal(snap.error?.message, 'boom')
  off()
})

test('refresh след действие не връща заявка, тръгнала преди него (№16)', async () => {
  let calls = 0
  let release: (() => void) | null = null
  const s = new LiveStore(() => {
    const n = ++calls
    if (n === 1) return new Promise((r) => { release = () => r({ n: 1 }) })
    return Promise.resolve({ n })
  })
  const unsub = s.subscribe('/x', 0, () => {})
  const p = s.refresh('/x')                    // force, докато първата заявка още тече
  release!()
  await p
  assert.equal(calls, 2)
  assert.deepEqual(s.getSnapshot('/x').data, { n: 2 })
  unsub()
})
