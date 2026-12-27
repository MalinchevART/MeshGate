import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadServerPairs, serverData, serverText } from '../src/i18n/serverText.ts'
import { SERVER_EN } from '../src/i18n/server.en.ts'

loadServerPairs(SERVER_EN)

test('всеки текст от сървъра има английски превод без кирилица', () => {
  const left = SERVER_EN.filter(([bg, en]) => /[а-яА-Я]/.test(en) && !bg.includes('#2fa-план'))
  assert.deepEqual(left, [])
})
test('местата за стойности са същите', () => {
  const holes = (s: string) => (s.match(/\{\w*\}/g) ?? []).sort().join()
  for (const [bg, en] of SERVER_EN) assert.equal(holes(bg), holes(en), bg)
})
test('шаблон със стойности, и вътрешната стойност се превежда', () => {
  assert.equal(serverText('Нова точка: Борово (външен мост) — прегледай нивото ѝ'), 'New point: Борово (external bridge); review its level')
  assert.equal(serverText('преди 5 мин'), '5 min ago')
  assert.equal(serverText('трябва да е поне 3'), 'must be at least 3')
})
test('дълъг текст, сглобен от парчета', () => {
  assert.equal(serverText('Възел Борово наводнява мрежата: 56 пакета за 5 мин (≈672/ч при обичайни ≈0.4/ч, z=9).'), 'Node Борово is flooding the network: 56 packets in 5 min (≈672/h against the usual ≈0.4/h, z=9).')
  assert.equal(serverText('За твоята мрежа hop_limit 1 носи 100,0 % от слушателите (гейтовете). Приблизително.'), 'For your network hop_limit 1 brings 100,0 % of the listeners (gateways). Approximate.')
  assert.equal(serverText('Фабрично · ниво 4 · опознаване: само слуша (нищо не влиза) (гейтове)'), 'Factory · level 4 · learning: only listens (nothing enters) (gateways)')
})
test('код отпред и без код', () => {
  assert.equal(serverText('conflict: ролята съществува'), 'conflict: the role exists')
  assert.equal(serverText('ролята съществува'), 'the role exists')
})
test('имена и текстове от мрежата не се пипат', () => {
  const d = serverData({ name: 'карта', long_name: 'Гейт', payload: { text: 'мост' }, reason: 'мост' })
  assert.equal(d.name, 'карта'); assert.equal(d.long_name, 'Гейт'); assert.equal(d.payload.text, 'мост')
  assert.equal(serverText('Непознат текст, който го няма'), 'Непознат текст, който го няма')
})
test('бързо при хиляди имена', () => {
  const rows = Array.from({ length: 3000 }, (_, i) => ({ label: `Възел на Иван ${i}` }))
  const a = performance.now(); serverData(rows)
  assert.ok(performance.now() - a < 1500)
})
