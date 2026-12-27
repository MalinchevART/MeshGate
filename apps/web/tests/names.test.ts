/* Етикет на възел (core/names.ts): приоритет на източниците и „име, когато го знаем, иначе
 * самото ID“ (измислени имена няма) + grep, че в src/looks няма пряко печатане на ID. */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { labelFor, pickName, shortIdOf, NODE_ID_RE, idsToNames } from '../src/core/names.ts'

const ID = '!a1b23d5a'

test('безименен възел: показва се самото ID, без измислени имена', () => {
  const a = labelFor(ID, undefined, 'bg')
  assert.equal(a.origin, 'unnamed'); assert.equal(a.temporary, false)
  assert.equal(a.title, ID); assert.equal(a.badge, '?'); assert.equal(shortIdOf(ID), '3d5a')
})

test('приоритет: прякор > собствено име > старо от сървъра > фабрично/празно = ID', () => {
  const e = { short: 'ХС', long: 'Хълм север', quality: 'ok', alias: 'Дядо' }
  assert.equal(labelFor(ID, e, 'bg').origin, 'alias')
  assert.equal(labelFor(ID, e, 'bg').mark, '✎')
  assert.equal(labelFor(ID, { ...e, alias: null }, 'bg').origin, 'nodeinfo')
  assert.equal(labelFor(ID, { ...e, alias: null }, 'bg').title, 'Хълм север')
  // фабрично име = няма име
  const d = labelFor(ID, { short: '3d5a', long: 'Meshtastic 3d5a', quality: 'default', alias: null }, 'bg')
  assert.equal(d.origin, 'unnamed'); assert.equal(d.title, ID)
})

test('готов етикет от сървъра: знак и бележка', () => {
  const m = labelFor(ID, { short: null, long: null, origin: 'mapreport', title: 'Връх', mark: '≈' }, 'bg')
  assert.equal(m.origin, 'mapreport'); assert.equal(m.mark, '≈'); assert.equal(m.title, 'Връх')
  const o = labelFor(ID, { short: null, long: null, origin: 'old', title: 'Хълм', old_days: 40 }, 'bg')
  assert.equal(o.mark, '🕓'); assert.equal(o.note, 'от преди 40 дни')
  assert.equal(labelFor(ID, { short: null, long: null, origin: 'old', title: 'Hill', old_days: 2 }, 'en').note, 'from 2 days ago')
})

test('pickName: истинското име печели; подаденото не може да е голо ID или фабрично', () => {
  const tmp = labelFor(ID, undefined, 'bg')
  assert.equal(pickName(tmp, 'Витоша', ID).text, 'Витоша')
  assert.equal(pickName(tmp, ID, ID).text, tmp.title)
  assert.equal(pickName(tmp, 'Meshtastic 3d5a', ID).text, tmp.title)
  assert.equal(pickName(tmp, '!11223344', ID).text, tmp.title)
  const real = labelFor(ID, { short: 'ХС', long: 'Хълм', quality: 'ok' }, 'bg')
  assert.equal(pickName(real, 'Друго', ID).text, 'Хълм')
})

test('не-възелски ID (гейт-тема) не се измисля', () => {
  assert.equal(NODE_ID_RE.test('!a1b23d5a'), true)
  assert.equal(labelFor('gw-1', undefined, 'bg').origin, 'none')
})

// ---------- grep: навсякъде име ----------
function walk(dir: string, out: string[] = []): string[] {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.tsx$/.test(n)) out.push(p)
  }
  return out
}
// ID-поле като ТЕКСТ-дете в JSX: `>{d.external_id}`, ` {x.node}` … (атрибути `id={…}` не мачват — пред „{“ стои „=“)
const BARE_CHILD = /(^|[>\s(])\{\s*[\w.?!]+\.(external_id|node_id|node|gateway_id|gw|from_id|subject)\s*\}/
const ALLOW = /\/\/ names-ok|\{\/\* names-ok \*\/\}/

test('src/looks: няма пряко печатане на ID като текст без резолвер', () => {
  const bad: string[] = []
  for (const f of walk('src/looks')) {
    readFileSync(f, 'utf8').split('\n').forEach((line, i) => {
      if (BARE_CHILD.test(line) && !ALLOW.test(line)) bad.push(`${f}:${i + 1}: ${line.trim().slice(0, 140)}`)
    })
  }
  assert.deepEqual(bad, [])
})

test('src/looks: няма <span …mono>{ID}</span> с ID поле', () => {
  const bad: string[] = []
  for (const f of walk('src/looks')) {
    readFileSync(f, 'utf8').split('\n').forEach((line, i) => {
      if (/mono[^>]*>\s*\{\s*[\w.?]+\.(external_id|node_id|node|gateway_id)\s*\}\s*</.test(line) && !ALLOW.test(line)) bad.push(`${f}:${i + 1}`)
    })
  }
  assert.deepEqual(bad, [])
})

// ---------- всеки произход има текст (иначе в профила се вижда суров ключ `name.origin.…`) ----------
test('i18n: за всеки NameOrigin има name.origin.* и name.origin_h.* на двата езика', async () => {
  const { bg } = await import('../src/i18n/bg.ts')
  const { en } = await import('../src/i18n/en.ts')
  const src = readFileSync(join(import.meta.dirname, '../src/core/names.ts'), 'utf8')
  const m = /export type NameOrigin = ([^\n]+)/.exec(src)
  assert.ok(m)
  const origins = [...m![1].matchAll(/'([a-z]+)'/g)].map((x) => x[1])
  assert.ok(origins.length >= 6)
  for (const o of origins) for (const d of [bg, en] as Record<string, string>[]) {
    assert.ok(d[`name.origin.${o}`], `липсва name.origin.${o}`)
    assert.ok(d[`name.origin_h.${o}`], `липсва name.origin_h.${o}`)
  }
})

test('idsToNames: „Име (!id)“ не става „Име (Име)“, а голо ID става име', () => {
  const t = (id: string) => (id === '!4627815f' ? 'Демо възел node2000' : id)
  assert.equal(idsToNames('Възел Демо възел node2000 (!4627815f) наводнява', t), 'Възел Демо възел node2000 наводнява')
  assert.equal(idsToNames('Нов възел: !4627815f през !11111111', t), 'Нов възел: Демо възел node2000 през !11111111')
  assert.equal(idsToNames('Нов възел: !22222222 (!22222222)', t), 'Нов възел: !22222222')
  assert.equal(idsToNames('мост (EU-Public) падна', t), 'мост (EU-Public) падна')
  assert.equal(idsToNames(null, t), '')
})
