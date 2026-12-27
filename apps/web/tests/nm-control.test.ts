/* N&M Control: екранът е вътре в програмата (не отваря празна страница), в двата облика; чистата логика на адреса. */
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import test from 'node:test'
import { bg } from '../src/i18n/bg.ts'
import { headKey, portOf, shownAddress } from '../src/looks/_shared/nmcontrol/model.ts'
import { ROUTES } from '../src/core/routes.ts'

const root = new URL('../src/', import.meta.url)
const src = (p: string) => readFileSync(new URL(p, root), 'utf8')
const walk = (d: string): string[] => readdirSync(new URL(d, root)).flatMap((f) => statSync(new URL(d + f, root)).isDirectory() ? walk(`${d}${f}/`) : [d + f])

test('никоя връзка не води към /center/: там без отделната услуга е 404', () => {
  assert.deepEqual(walk('').filter((f) => /\.tsx?$/.test(f) && /['"`]\/center\//.test(src(f))), [])
})
test('маршрутът има страница и връзка в менюто и в двата облика', () => {
  assert.ok(ROUTES.some((r) => r.id === 'nm-control' && r.path === '/nm-control'))
  for (const [l, sh] of [['noc', 'NocShell'], ['spatial', 'SpatialShell']]) {
    assert.ok(src(`looks/${l}/index.ts`).includes("'nm-control':"), l)
    assert.ok(src(`looks/${l}/${sh}.tsx`).includes('to="/nm-control"'), l)
  }
})
test('порт', () => {
  assert.deepEqual(['', ' 80 ', '65535', '0', '65536', '8a', '-1'].map(portOf), [null, 80, 65535, false, false, false, false])
})
test('показаният адрес', () => {
  assert.equal(shownAddress({ host: '10.0.0.5', port: 80, tls: false }), 'http://10.0.0.5:80')
  assert.equal(shownAddress({ host: 'fd00::5', port: 443, tls: true }), 'https://[fd00::5]:443')
  assert.equal(shownAddress({ host: 'https://x:8443/center/', port: 80, tls: false }), 'https://x:8443/center/')
})
test('всеки код на причина от сървъра има заглавие и текст', () => {
  const py = readFileSync(new URL('../../api/app/center/control.py', root), 'utf8')
  const codes = new Set([...py.matchAll(/"code": "(\w+)"|return "(\w+)"|AddressError\("(\w+)"/g)].map((m) => m[1] ?? m[2] ?? m[3]).concat('timeout', 'bad_port'))
  codes.delete('ok')
  assert.ok(codes.size >= 8, [...codes].join())
  for (const c of codes) { assert.ok(`nmc.e.${c}` in bg, c); assert.ok(headKey(c) in bg, c) }
})
