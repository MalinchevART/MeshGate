/* Обход на живия интерфейс 04.12.2026 — бутоните, които изглеждаха мъртви:
 * 1) колоната „директно“ в топлинната карта и клетките ѝ не правеха нищо (фокус „undefined“);
 * 2) карти-числа, които само превъртат до раздел — ако разделът вече се вижда, нищо не мърда.
 *    Сега всички минават през flashTo: превърта И осветява раздела за миг. */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { flashTo } from '../src/core/flash.ts'

function walk(dir: string, out: string[] = []): string[] {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.tsx?$/.test(n)) out.push(p)
  }
  return out
}

test('топлинна карта: „директно“ има свой фокус (не undefined)', () => {
  const src = readFileSync('src/looks/noc/Heat.tsx', 'utf8')
  assert.equal(/nocToggleFocus\('bridge',\s*b\.direct\s*\?\s*undefined/.test(src), false)
})

test('няма голо превъртане до раздел без осветяване', () => {
  const bad = walk('src').filter((f) => /getElementById\([^)]*\)\?\.scrollIntoView/.test(readFileSync(f, 'utf8')))
  assert.deepEqual(bad, [])
})

test('flashTo превърта и слага mg-flash; липсващ раздел — без грешка', () => {
  const calls: string[] = []
  const cls = new Set<string>()
  const el = {
    scrollIntoView: (o: unknown) => calls.push('scroll ' + JSON.stringify(o)),
    classList: { add: (c: string) => cls.add(c), remove: (c: string) => cls.delete(c) },
    offsetWidth: 1,
  }
  ;(globalThis as any).document = { getElementById: (id: string) => (id === 'x' ? el : null) }
  ;(globalThis as any).window = { setTimeout: () => 0 }
  flashTo('x')
  assert.equal(calls.length, 1)
  assert.ok(cls.has('mg-flash'))
  flashTo('няма-го')
  assert.equal(calls.length, 1)
})
