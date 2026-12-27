import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { CAT_COUNT, entityColor, entityColorIndex, hash32 } from '../src/core/colors.ts'
import { aliasRedirect, legacyRedirect, matchPath, pathFor, resolvePath, ROUTES } from '../src/core/routes.ts'
import { buildNav, firstAllowed } from '../src/core/nav.ts'
import { can, MODULES, ACTIONS } from '../src/core/perms.ts'
import { GLYPHS } from '../src/core/glyphs.ts'
import { HELP } from '../src/core/help.ts'
import { bg } from '../src/i18n/bg.ts'
import { en } from '../src/i18n/en.ts'
import { translate, interpolate } from '../src/i18n/core.ts'

/* ---------- entityColor ---------- */
test('entityColor е детерминиран и в обхвата', () => {
  for (const id of ['!f1d00001', 'bridge-a', 'LongFast', '', 'я-кирилица']) {
    const a = entityColorIndex('gateway', id)
    assert.equal(a, entityColorIndex('gateway', id))
    assert.ok(a >= 1 && a <= CAT_COUNT)
    assert.equal(entityColor('gateway', id), `var(--cat-${a})`)
  }
})
test('hash32 е стабилен (фиксирани стойности — не се сменя между версии)', () => {
  assert.equal(hash32('gateway:!f1d00001'), 3381310042)
  assert.equal(hash32(''), 0x811c9dc5)
  assert.equal(hash32('a'), 0xe40c292c)
})
test('entityColor се разпределя по слотовете (≥ 9 от 12 на 200 ID-та)', () => {
  const seen = new Set<number>()
  for (let i = 0; i < 200; i++) seen.add(entityColorIndex('gateway', `!${(0xf1d00000 + i).toString(16)}`))
  assert.ok(seen.size >= 9, `само ${seen.size} слота`)
})
test('видът участва в цвета (един ID като гейт и като канал не е задължен да съвпада)', () => {
  let diff = 0
  for (let i = 0; i < 50; i++) if (entityColorIndex('gateway', `x${i}`) !== entityColorIndex('channel', `x${i}`)) diff++
  assert.ok(diff > 20)
})

/* ---------- маршрути ---------- */
test('matchPath и resolvePath', () => {
  assert.deepEqual(matchPath('/bridges/:id', '/bridges/abc'), { id: 'abc' })
  assert.equal(matchPath('/bridges/:id', '/bridges'), null)
  assert.deepEqual(matchPath('/nodes/:id', '/nodes/!abcd%201'), { id: '!abcd 1' })
  assert.equal(resolvePath('/bridges/x')?.route.id, 'bridge')
  assert.equal(resolvePath('/bridges')?.route.id, 'bridges')
  assert.equal(resolvePath('/gateways/!f1d00001')?.params.gw, '!f1d00001')
  assert.equal(resolvePath('/admin')?.route.id, 'admin-users')
  assert.equal(resolvePath('/dashboard/')?.route.id, 'dashboard')
  assert.equal(resolvePath('/nope'), null)
})
test('всички изисквани URL съществуват', () => {
  for (const p of ['/dashboard', '/bridges/x', '/gateways/x', '/zones', '/nodes/x', '/packets', '/map', '/filters', '/automation', '/integrations', '/broker', '/admin/users', '/admin/roles', '/admin/audit', '/me', '/help'])
    assert.ok(resolvePath(p), p)
})
test('идентификатори и пътища на маршрутите са уникални', () => {
  assert.equal(new Set(ROUTES.map((r) => r.id)).size, ROUTES.length)
  assert.equal(new Set(ROUTES.map((r) => r.path)).size, ROUTES.length)
})
test('старите ?p= връзки пренасочват и пазят параметрите', () => {
  assert.equal(legacyRedirect('?p=overview'), '/dashboard')
  assert.equal(legacyRedirect('?p=devices'), '/nodes')
  assert.equal(legacyRedirect('?p=monitor-time'), '/monitor/time')
  assert.equal(legacyRedirect('?p=integrations&gwbridge=b1'), '/integrations?gwbridge=b1')
  assert.equal(legacyRedirect('?p=notifications'), '/automation')
  assert.equal(legacyRedirect('?p=zzz'), null)
  assert.equal(legacyRedirect(''), null)
  // всяко старо id от досегашното меню има цел
  for (const id of ['overview', 'monitor', 'monitor-time', 'monitor-utility', 'devices', 'packets', 'map', 'broker', 'bridges', 'routing', 'notifications', 'n8n', 'integrations', 'system', 'profiles', 'plan', 'ui'])
    assert.ok(legacyRedirect(`?p=${id}`), id)
})
test('махнатите маршрути (plan, ui, system, profiles) пренасочват към новите', () => {
  for (const id of ['plan', 'ui', 'system', 'profiles']) assert.equal(ROUTES.find((r) => r.id === id), undefined, id)
  assert.equal(legacyRedirect('?p=system'), '/admin/system')
  assert.equal(legacyRedirect('?p=profiles'), '/admin/system')
  assert.equal(legacyRedirect('?p=plan'), '/dashboard')
  assert.equal(aliasRedirect('/system'), '/admin/system')
  assert.equal(aliasRedirect('/profiles/'), '/admin/system')
  assert.equal(aliasRedirect('/ui'), '/dashboard')
  assert.equal(aliasRedirect('/nodes'), null)
})
test('pathFor кодира параметрите', () => {
  assert.equal(pathFor('bridge', { id: 'a b' }), '/bridges/a%20b')
  assert.equal(pathFor('zones'), '/zones')
})

/* ---------- права и меню ---------- */
test('can() гледа точно даденото право', () => {
  assert.equal(can({ filters: ['view'] }, 'filters', 'view'), true)
  assert.equal(can({ filters: ['view'] }, 'filters', 'operate'), false)
  assert.equal(can({}, undefined), true)
  assert.equal(can({ filters: ['view', 'configure'] }, 'filters', 'operate'), false)   // 6 = вижда и настройва, без да управлява
})
test('менюто следва правата; админ секцията е скрита без admin', () => {
  const viewer = Object.fromEntries(MODULES.filter((m) => !['admin', 'accounts', 'sessions', 'audit'].includes(m)).map((m) => [m, ['view']]))
  const nav = buildNav(viewer)
  assert.ok(!nav.some((s) => s.group === 'admin'))
  assert.ok(nav.some((s) => s.group === 'overview'))
  const all = Object.fromEntries(MODULES.map((m) => [m, [...ACTIONS]]))
  assert.ok(buildNav(all).some((s) => s.group === 'admin'))
  assert.equal(buildNav({}).length, 0)
  assert.equal(firstAllowed({}), '/me')
  assert.equal(firstAllowed(viewer), '/dashboard')
})

/* ---------- i18n ---------- */
test('bg и en имат еднакви ключове и няма празни стойности', () => {
  const kb = Object.keys(bg).sort(), ke = Object.keys(en).sort()
  assert.deepEqual(kb, ke)
  for (const k of kb) { assert.ok((bg as any)[k].trim(), `bg ${k}`); assert.ok((en as any)[k].trim(), `en ${k}`) }
})
test('променливите {x} са еднакви в двата езика', () => {
  for (const k of Object.keys(bg)) {
    const v = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',')
    assert.equal(v((bg as any)[k]), v((en as any)[k]), k)
  }
})
test('в английския речник няма кирилица (освен собствени имена), в българския има', () => {
  for (const [k, v] of Object.entries(en)) assert.ok(!/[А-Яа-я]/.test(v), `en ${k}: ${v}`)
})
test('шел, админ и профил: всички ключове, които зависят от изброими стойности, съществуват', () => {
  const need: string[] = []
  for (const r of ROUTES) need.push(r.titleKey, ...(r.nav ? [`hlp.p.${r.id}`] : []))
  for (const g of ['overview', 'monitoring', 'network', 'automation', 'integrations', 'admin', 'tools']) need.push(`nav.group.${g}`)
  for (const m of MODULES) need.push(`admin.mod.${m}`, `admin.mod.${m}_hint`)
  for (const a of ACTIONS) need.push(`admin.act.${a}`, `admin.act.${a}_hint`)
  for (const k of ['human', 'service', 'suite_product', 'guest']) need.push(`admin.kind.${k}`, `admin.kind.${k}_hint`)
  for (const k of ['normal', 'large', 'xl']) need.push(`me.size.${k}`)
  for (const k of ['critical', 'anomalies', 'digest', 'sound']) need.push(`me.notify.${k}`)
  for (const r of ['min_length', 'require_upper', 'require_digit', 'require_symbol']) need.push(`pw.rule.${r}`)
  for (const k of ['gateway', 'bridge', 'channel', 'zone', 'node', 'filter']) need.push(`kit.kind.${k}`)
  for (const h of HELP) need.push(h.titleKey, h.bodyKey, `help.${h.id}.det`)
  const retention = [...readFileSync(new URL('../../api/app/routes/admin.py', import.meta.url), 'utf8').matchAll(/^\s{4}"(\w+_days)": "retention_/gm)].map((m) => m[1])
  assert.ok(retention.length >= 18)
  for (const k of retention) need.push(`admin.ret.${k}`)
  const missing = need.filter((k) => !(k in bg) || !(k in en))
  assert.deepEqual(missing, [])
})
test('речникът на знаците е двуезичен и пълен', () => {
  for (const [id, g] of Object.entries(GLYPHS)) { assert.ok(g.g && g.bg && g.en, id); assert.ok(!/[А-Яа-я]/.test(g.en), id) }
})
test('translate: подмяна на променливи, падане към bg и към ключа', () => {
  assert.equal(translate('en', 'pw.rule.min_length', { n: 12 }), 'at least 12 characters')
  assert.equal(translate('bg', 'pw.rule.min_length', { n: 12 }), 'поне 12 знака')
  assert.equal(translate('en', 'няма.такъв.ключ'), 'няма.такъв.ключ')
  assert.equal(interpolate('{a}-{b}', { a: 1 }), '1-{b}')
})

test('меню: програма без отметка не се вижда', () => {
  const all = { automation: ['view'], integrations: ['view'] }
  const ids = (m?: string[]) => buildNav(all, m).flatMap((s) => s.items.map((r) => r.id))
  assert.ok(!ids([]).includes('grafana') && !ids([]).includes('n8n') && !ids([]).includes('int-ha'))
  assert.ok(ids(['ha']).includes('int-ha') && !ids(['ha']).includes('n8n'))
  assert.ok(ids().includes('grafana'))
})
