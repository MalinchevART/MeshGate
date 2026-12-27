// Прегледът за бъгове: №22 (стар сокет), №25 (кешът на живите данни), F09 (изтекла сесия) — по един тест
import test from 'node:test'
import assert from 'node:assert/strict'
import { LiveStore } from '../src/core/liveStore.ts'

class FakeWs {
  static all: FakeWs[] = []
  onopen: any; onclose: any; onmessage: any; onerror: any
  constructor() { FakeWs.all.push(this) }
  close() {}
}
;(globalThis as any).WebSocket = FakeWs
;(globalThis as any).location = { protocol: 'http:', host: 'x' }
const { wsHub } = await import('../src/core/wsHub.ts')

test('№22: затварянето на стар сокет не пуска втори; F09: при изтекла сесия (4401) не се свързва отново', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let off = wsHub.subscribe(() => {})
  const a = FakeWs.all[0]
  a.onopen(); off(); t.mock.timers.tick(5001)
  off = wsHub.subscribe(() => {})
  const b = FakeWs.all[1]
  b.onopen(); assert.equal(wsHub.state, 'live')
  a.onclose({ code: 1000 }); assert.equal(wsHub.state, 'live')
  t.mock.timers.tick(20000); assert.equal(FakeWs.all.length, 2)
  b.onclose({ code: 1006 }); t.mock.timers.tick(20000); assert.equal(FakeWs.all.length, 3)
  FakeWs.all[2].onclose({ code: 4401 }); t.mock.timers.tick(600000); assert.equal(FakeWs.all.length, 3)
  off()
})

test('№25: запис без абонати се маха от паметта', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const s = new LiveStore(async () => 1)
  const off = s.subscribe('/a', 0, () => {})
  await s.refresh('/a'); off()
  t.mock.timers.tick(60001)
  assert.equal((s as any).entries.size, 0)
})
