// План 0.1.0, 1.2: нов мост, MQTT потребител, здраве и критични събития, връзките на съветниците
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { bridgeBody, bridgeNameOk, topicPrefix } from '../src/core/bridgeForm.ts'
import { gatewayId, mqttUserOk, topicList } from '../src/core/mqttUsers.ts'
import { eventPath, inTab } from '../src/core/health.ts'
import { resolvePath } from '../src/core/routes.ts'

const F = { name: 'friend', preset: 'peer' as const, direction: 'inbound' as const, host: ' mqtt://mqtt.example.org/ ', port: 1883, user: ' ', password: '', topic: ' msh/EU_868/# ', internal: false, rate: 0 }

test('нов мост: формата дава тялото, което сървърът приема', () => {
  const b = bridgeBody(F)
  assert.equal(b.remote_host, 'mqtt.example.org')
  assert.equal(b.remote_username, null)
  assert.equal(b.rate_limit_per_min, 600)
  assert.deepEqual(b.topic_map, [{ from_prefix: 'msh/EU_868', to_prefix: 'msh/EU_868' }])
  assert.deepEqual(b.rules, [])                                             // само внася → навън нищо
  assert.deepEqual(bridgeBody({ ...F, direction: 'outbound' }).rules.map((r) => r.topic_pattern), ['msh/EU_868/#'])
  assert.equal(topicPrefix('msh/EU_868/BG/'), 'msh/EU_868/BG')
  assert.ok(bridgeNameOk('sofia-1') && !bridgeNameOk('София') && !bridgeNameOk('a b'))
})

test('MQTT потребител: номер на възел, запазени имена, теми', () => {
  assert.equal(gatewayId(' A1B2C3D4 '), '!a1b2c3d4')
  assert.equal(gatewayId('!a1b2c3'), null)
  assert.ok(mqttUserOk('gw-sofia') && !mqttUserOk('meshgate-ingest') && !mqttUserOk('nm-x') && !mqttUserOk('гейт'))
  assert.deepEqual(topicList('a/#\n b , a/#\n'), ['a/#', 'b'])
})

test('критични събития: разделите не губят събитие и всяко води до причината си', () => {
  const e = (status: any, kind = 'battery', payload = {}) => ({ status, kind, payload } as any)
  for (const s of ['open', 'acked', 'silenced', 'resolved']) assert.equal((['open', 'quiet', 'resolved'] as const).filter((x) => inTab(e(s), x)).length, 1)
  assert.equal(eventPath(e('open', 'battery', { node: '!a1b2c3d4' })), '/nodes/!a1b2c3d4')
})

test('всяка връзка на съветниците води до съществуваща страница', () => {
  const src = readFileSync('src/components/WizardPanel.tsx', 'utf8')
  const go = [...src.slice(src.indexOf('const GO'), src.indexOf('type Res')).matchAll(/: '(\/[^']+)'/g)].map((m) => m[1])
  assert.ok(go.length >= 11)
  for (const p of go) assert.ok(resolvePath(p.split(/[?#]/)[0]), p)
})
