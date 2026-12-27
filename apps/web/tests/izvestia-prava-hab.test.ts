/* 22.12.2026 — три „мъртви“ неща: отметките „Известия“ в профила, правата в Метро → Администрация, светлините в Интеграции → Хъб. */
import { DEFS, PLACES, placesOf } from '../src/looks/_shared/integrations/catalog.ts'
import { resolvePath } from '../src/core/routes.ts'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { digestDue, freshAlerts } from '../src/core/alerts.ts'
import { covers } from '../src/core/perms.ts'

const src = (f: string) => readFileSync(`src/${f}`, 'utf8')

test('при вход старото не изскача; новото и повторно отвореното — да', () => {
  const a = { id: 'battery:!1', since: '10:00' }, b = { id: 'silence:!2', since: '10:05' }
  let r = freshAlerts(null, [a])
  assert.deepEqual(r.fresh, [])
  r = freshAlerts(r.seen, [a, b])
  assert.deepEqual(r.fresh, [b])
  r = freshAlerts(r.seen, [b])                       // a е решено
  r = freshAlerts(r.seen, [b, { ...a, since: '11:00' }])
  assert.equal(r.fresh.length, 1)
})

test('дневната справка е веднъж на календарен ден', () => {
  const d = new Date(2026, 11, 22, 8, 0)
  assert.equal(digestDue(null, d), '2026-12-22')
  assert.equal(digestDue('2026-12-22', d), null)
  assert.equal(digestDue('2026-12-22', new Date(2026, 11, 23, 0, 1)), '2026-12-23')
})

test('четирите отметки се четат някъде извън профила', () => {
  const s = src('components/ProfileAlerts.tsx')
  for (const k of ['critical', 'anomalies', 'digest', 'sound']) assert.ok(s.includes(`n.${k}`), k)
  assert.ok(src('App.tsx').includes('<ProfileAlerts me={me} />'))
})

test('Метро → Администрация: нито един панел не е отключен безусловно', () => {
  const s = src('looks/spatial/pages/Admin.tsx')
  assert.equal(/\bcanAct\s*(\/>|canRun)/.test(s), false)
  assert.equal((s.match(/can\(me\.perms, 'admin'/g) ?? []).length >= 4, true)
})

test('и двата облика: собствената роля не се предлага за смяна', () => {
  for (const l of ['noc', 'spatial']) assert.ok(/u\.id === me\.id \? <Tip|u\.id === me\.id\s*\?/.test(src(`looks/${l}/pages/Admin.tsx`)), l)
})

test('хъбът и съветниците светят само по състоянието от сървъра', () => {
  for (const f of ['Hub', 'Setup']) assert.equal(/state: '(ok|wait)'/.test(src(`looks/_shared/integrations/${f}.tsx`)), false, f)
  const api = readFileSync('../api/app/routes/integr_overview.py', 'utf8')
  for (const d of DEFS) assert.ok(api.includes(`add("${d.id}"`) || ['meshcontrol', 'mesheye', 'vigito'].includes(d.id), d.id)   // трите идват от PRODUCTS
  for (const d of DEFS) assert.ok(resolvePath(d.add.split(/[?#]/)[0]) && resolvePath(d.to.split(/[?#]/)[0]), `${d.id}: води в нищото`)
})
test('местата в хъба: счупено или непознато се пропуска', () => {
  const p = placesOf({ ha: [0.5, 2], n8n: [0.2, 0.3], junk: [0, 0], core: [0, 1] })
  assert.deepEqual([p.ha, p.n8n, p.core, 'junk' in p], [PLACES.ha, [0.2, 0.3], [0.03, 0.97], false])
})

test('помощта на страницата не изяжда първото щракване: затваря се при click, не при pointerdown', () => {
  const s = src('looks/_shared/help.tsx')
  assert.equal(/addEventListener\('(pointerdown|mousedown)'/.test(s), false)
  assert.ok(s.includes("addEventListener('click', close, true)"))
})

test('covers: никой не дава и не управлява роля с повече права от своите', () => {
  const me = { role: 'operator', perms: { admin: ['view', 'operate', 'configure'], bridges: ['view'] } }
  assert.equal(covers(me, { base: 'viewer', perms: { bridges: ['view'] } }), true)
  assert.equal(covers(me, { base: 'operator', perms: { admin: ['view', 'operate', 'configure', 'admin'] } }), false)
  assert.equal(covers(me, { base: 'admin', perms: {} }), false)
  assert.equal(covers(me, undefined), false)
})

test('бутоните питат за същото право като сървъра', () => {
  const api = readFileSync('../api/app/routes/admin.py', 'utf8')
  for (const [f, d] of [['create_role', 'acc'], ['update_role', 'acc'], ['delete_role', 'acc'], ['put_rights', 'acc'], ['put_security', 'adm']]) assert.ok(new RegExp(`async def ${f}\\([^)]*?Depends\\(${d}`, 's').test(api), f)
  for (const l of ['noc', 'spatial']) {
    const s = src(`looks/${l}/pages/Admin.tsx`)
    assert.ok(/function Security[\s\S]{0,400}const ok = can\(me\.perms, 'admin', 'admin'\)/.test(s), l)
    for (const p of ['ThresholdsPanel', 'GeofencePanel', 'ChannelPskPanel']) assert.ok(s.includes(`<${p} canAct={root} />`), `${l} ${p}`)
    assert.ok(/root && <(Card|SpPanel) title=\{t\('kb\.title'\)\}/.test(s), l)
  }
})
