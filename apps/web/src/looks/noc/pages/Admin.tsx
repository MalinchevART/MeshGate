/* Администрация в стил NOC: потребители · сигурност · система; роли и права, сесии и одит са общи с Метро
 * (looks/_shared/admin). Една страница, шест раздела (маршрути admin-*). */
import { label } from '../../../core/label'
import SharedLoginPanel from '../../../components/SharedLoginPanel'
import KeyBagPanel from '../../../components/KeyBagPanel'
import CapacityPanel from '../../../components/CapacityPanel'
import SettingsPackPanel from '../../../components/SettingsPackPanel'
import { useEffect, useMemo, useState } from 'react'
import { Glyph, Tip, VizSwitch } from '../../../components/kit'
import { ExpiryRing, PolicyStrength, SessionLanes } from '../../_shared/admin/AdminParts'
import { useDo } from '../../_shared/admin/common'
import { outranks } from '../../_shared/admin/rights'
import { useUserActions } from '../../_shared/admin/UserActions'
import RightsScreen from '../../_shared/admin/RightsScreen'
import SessionsScreen from '../../_shared/admin/SessionsScreen'
import AuditScreen from '../../_shared/admin/AuditScreen'
import SystemSettings from '../../_shared/admin/SystemSettings'
import { ROUTES } from '../../../core/routes'
import UpgradePanel from '../../../components/UpgradePanel'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { can, covers } from '../../../core/perms'
import { useLive } from '../../../core/live'
import { Link } from '../../../core/router'
import { actName } from '../../../core/actions'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Card, Kpi, PageTitle } from '../kit'
import { useNoc } from '../store'
import { Spark, ago, clock, dayClock, num, short } from '../viz'
import NotifyHealth from '../../../components/NotifyHealth'
import BackupPanel from '../../../components/BackupPanel'
import PortsPanel from '../../../components/PortsPanel'
import { AnomalyThresholds, MapNamesPanel } from '../../../components/ServerSettings'
import { ChannelPskPanel, GeofencePanel, TemplatesPanel, ThresholdsPanel } from '../../../components/SystemExtras'
import { flashTo } from '../../../core/flash'
import { HelpQ } from '../../_shared/help'

const TABS = [['admin-users', '/admin/users', 'nav.admin_users'], ['admin-roles', '/admin/roles', 'nav.admin_roles'], ['admin-sessions', '/admin/sessions', 'nav.admin_sessions'],
  ['admin-audit', '/admin/audit', 'nav.admin_audit'], ['admin-security', '/admin/security', 'nav.admin_security'], ['admin-system', '/admin/system', 'nav.admin_system']] as const
const MODS = ['dashboard', 'bridges', 'gateways', 'zones', 'nodes', 'packets', 'map', 'filters', 'routing', 'automation', 'integrations', 'broker', 'admin'] as const
const ACTS = ['view', 'operate', 'configure', 'admin'] as const
const KINDS = ['human', 'service', 'suite_product', 'guest'] as const
const kindGlyph: Record<string, string> = { human: 'online', service: 'service', suite_product: 'service', guest: 'guest' }

const UI = { Panel: Card }

export default function NocAdmin(props: PageProps) {
  useLang()
  const { me, route } = props
  const id = route.id
  return (
    <>
      <PageTitle title={t('nav.group.admin')} sub={t('noc.adm.sub')} />
      <nav className="noc-tabs" aria-label={t('nav.group.admin')}>{TABS.filter(([rid]) => can(me.perms, ROUTES.find((r) => r.id === rid)?.module)).map(([rid, path, key]) => <Link key={rid} to={path} className={rid === id ? 'on' : ''} aria-current={rid === id ? 'page' : undefined}>{t(key)}</Link>)}</nav>
      {id === 'admin-users' && <Users me={me} />}{id === 'admin-roles' && <RightsScreen {...props} ui={UI} />}{id === 'admin-sessions' && <SessionsScreen {...props} ui={UI} />}
      {id === 'admin-audit' && <AuditScreen {...props} ui={UI} />}{id === 'admin-security' && <Security me={me} />}{id === 'admin-system' && <System me={me} />}
    </>
  )
}

type U = { id: string; username: string; role: string; role_id: string; kind: string; disabled: boolean; expires_at: string | null; expired: boolean; must_change_password: boolean; locked: boolean; last_login_at: string | null; note: string; sessions: number }
type Role = { id: string; name: string; builtin: boolean; base: string; perms: Record<string, string[]>; description: string; users: number }

function Users({ me }: { me: PageProps['me'] }) {
  const users = useLive<U[]>('/v1/admin/users', { interval: 15_000 })
  const roles = useLive<Role[]>('/v1/admin/roles')
  const run = useDo()
  const cfg = can(me.perms, 'accounts', 'configure')
  const [open, setOpen] = useState(false)
  const [kf, setKf] = useState<string | null>(null)   // филтър „вид“ — идва от клик върху числата горе
  const [f, setF] = useState({ username: '', password: '', role_id: 'viewer', kind: 'human', expires: '', note: '' })
  // първоначалната роля е първата, която този човек може да даде (иначе полето показва една, а се праща друга)
  useEffect(() => {
    const ok = (roles.data ?? []).filter((r) => covers(me, r))
    if (ok.length && !ok.some((r) => r.id === f.role_id)) setF((x) => ({ ...x, role_id: ok[ok.length - 1].id }))
  }, [roles.data]) // eslint-disable-line react-hooks/exhaustive-deps
  const noLogin = f.kind === 'service' || f.kind === 'suite_product'
  const patch = async (u: U, body: object) => { if (await run(() => api(`/v1/admin/users/${u.id}`, { method: 'PATCH', body: JSON.stringify(body) }), t('ui.saved'))) void users.refresh() }
  const L = users.data ?? []
  const V = kf ? L.filter((u) => u.kind === kf) : L
  const byKind = KINDS.map((k) => ({ k, n: L.filter((u) => u.kind === k).length }))
  const stateTag = (u: U) => (u.disabled ? <span className="noc-tag">{t('admin.users.st_disabled')}</span> : u.locked ? <span className="noc-tag noc-tag--danger"><Glyph id="locked" /> {t('admin.users.st_locked')}</span> : u.expired ? <span className="noc-tag noc-tag--warn">{t('admin.users.st_expired')}</span> : <span className="noc-tag noc-tag--ok">● {t('admin.users.st_active')}</span>)
  const mine = (u: U) => outranks(me.role, u.role)   // равен не пипа равен: само по-ниско стъпало (rights.ts)
  const roleSel = (u: U) => (cfg && (u.id === me.id || !mine(u)) ? <Tip text={t(u.id === me.id ? 'adm.self_role' : 'adm.above')}><span tabIndex={0}><Glyph id="locked" /> {roles.data?.find((r) => r.id === u.role_id)?.name ?? u.role_id}</span></Tip> : cfg ? <select value={u.role_id} onChange={(e) => patch(u, { role_id: e.target.value })} aria-label={t('admin.users.role')}>{(roles.data ?? []).filter((r) => covers(me, r)).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select> : roles.data?.find((r) => r.id === u.role_id)?.name)
  const { actions: acts, dialogs } = useUserActions(me, () => void users.refresh())
  const kindCol: Record<string, string> = { human: 'var(--accent-primary)', service: 'var(--status-info)', suite_product: 'var(--cat-3)', guest: 'var(--status-warning)' }
  async function create(e: React.FormEvent) {
    e.preventDefault()
    if (await run(() => api('/v1/admin/users', { method: 'POST', body: JSON.stringify({ username: f.username, password: noLogin && !f.password ? null : f.password, role_id: f.role_id, kind: f.kind, expires_at: f.expires ? new Date(f.expires).toISOString() : null, must_change_password: false, note: f.note }) }), t('admin.users.created'))) { setF({ ...f, username: '', password: '', note: '' }); void users.refresh() }
  }
  return (
    <>
      <div className="noc-kpis noc-kpis--4">
        {byKind.map(({ k, n }) => <Kpi key={k} label={<><Glyph id={kindGlyph[k]} /> {t(`admin.kind.${k}`)}</>} value={n} hint={t(`admin.kind.${k}_hint`)} onClick={() => { setKf(kf === k ? null : k); flashTo('noc-adm-list', { behavior: 'smooth', block: 'start' }) }} />)}
      </div>
      <Card id="noc-adm-list" title={t('admin.users.list')} sub={kf ? t('nt.filtered_kind', { k: t(`admin.kind.${kf}`), n: V.length, m: L.length }) : t('admin.users.count', { n: L.length })} actions={<>{kf && <button type="button" className="noc-act" onClick={() => setKf(null)}>✕ {t('nt.clear_filter')}</button>}{cfg && <button type="button" className="noc-act noc-act--primary" onClick={() => setOpen((v) => !v)}>{open ? '✕' : '+'} {t('admin.users.new')}</button>}</>}>
        {open && cfg && (
          <form className="noc-form" onSubmit={create}>
            <label>{t('admin.users.username')}<input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} autoComplete="off" /></label>
            <label>{t('admin.users.kind')}<HelpQ text={t('h.admin-users.kind')} /><select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{KINDS.map((k) => <option key={k} value={k}>{t(`admin.kind.${k}`)}</option>)}</select></label>
            <label>{t('admin.users.role')}<HelpQ text={t('h.admin-users.role')} /><select value={f.role_id} onChange={(e) => setF({ ...f, role_id: e.target.value })}>{(roles.data ?? []).filter((r) => covers(me, r)).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
            {!noLogin && <label>{t('admin.users.password')}<input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} autoComplete="new-password" /></label>}
            <label>{t('admin.users.expires')}{f.kind === 'guest' && ' *'}<HelpQ text={t('h.admin-users.expires')} /><input type="datetime-local" value={f.expires} onChange={(e) => setF({ ...f, expires: e.target.value })} /></label>
            <label>{t('admin.users.note')}<input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></label>
            <button className="noc-act noc-act--primary" disabled={!f.username || (!noLogin && !f.password) || (f.kind === 'guest' && !f.expires)}>{t('ui.create')}</button>
          </form>)}
        <VizSwitch id="noc-adm-users" views={[
          { id: 'kinds', label: t('nx2.adm.v_kinds'), render: () => (
            <div className="adm-kinds">{KINDS.filter((k) => !kf || kf === k).map((k) => { const G = L.filter((u) => u.kind === k); return (
              <section key={k} className="adm-kind" style={{ ['--c' as any]: kindCol[k] }}>
                <header><Glyph id={kindGlyph[k]} /><h3>{t(`admin.kind.${k}`)}</h3><b role="button" tabIndex={0} className="noc-fig" title={t('sp.adm.filter_h')} onClick={() => setKf(kf === k ? null : k)}>{G.length}</b></header>
                <p>{t(`admin.kind.${k}_hint`)}</p>
                {!G.length && <span className="adm-dim">—</span>}
                {G.map((u) => (
                  <article key={u.id} className="adm-ucard">
                    <div className="adm-ucard__h"><b>{u.username}</b>{u.id === me.id && <span className="noc-tag">{t('admin.sessions.you')}</span>}{stateTag(u)}</div>
                    {k === 'guest' && <ExpiryRing expiresAt={u.expires_at} expired={u.expired} />}
                    <div className="adm-dim">{u.last_login_at ? `${t('admin.users.last_login')}: ${ago(u.last_login_at)}` : t('nx2.adm.never')} · {t('admin.users.sessions')}: {u.sessions}</div>
                    {u.note && <div className="adm-dim">{u.note}</div>}
                    {roleSel(u)}{cfg && acts(u)}
                  </article>))}
              </section>) })}</div>) },
          { id: 'table', label: t('noc.viz.table'), render: () => (
        <div className="noc-scroll"><table className="noc-table"><thead><tr><th>{t('admin.users.username')}</th><th>{t('admin.users.kind')}<HelpQ text={t('h.admin-users.kind')} /></th><th>{t('admin.users.role')}<HelpQ text={t('h.admin-users.role')} /></th><th>{t('admin.users.status')}<HelpQ text={t('h.admin-users.status')} /></th><th>{t('admin.users.last_login')}</th><th className="r">{t('admin.users.sessions')}<HelpQ text={t('h.admin-users.sessions')} /></th><th>{t('admin.actions')}</th></tr></thead>
          <tbody>{V.map((u) => (
            <tr key={u.id}>
              <td><b>{u.username}</b>{u.id === me.id && <> <span className="noc-tag">{t('admin.sessions.you')}</span></>}{u.must_change_password && <> <span className="noc-tag noc-tag--warn">{t('admin.users.must_change')}</span></>}{u.note && <div className="noc-dim">{u.note}</div>}</td>
              <td><Glyph id={kindGlyph[u.kind] ?? 'online'} /> {t(`admin.kind.${u.kind}`)}</td>
              <td>{roleSel(u)}</td>
              <td>{stateTag(u)}{u.expires_at && <div className="noc-dim">{fmtDateTime(u.expires_at)}</div>}</td>
              <td>{u.last_login_at ? ago(u.last_login_at) : '—'}</td><td className="r">{u.sessions}</td>
              <td>{cfg && acts(u)}</td>
            </tr>))}</tbody></table></div>) },
        ]} />
      </Card>
      {dialogs}
    </>
  )
}

function Security({ me }: { me: PageProps['me'] }) {
  const sec = useLive<any>('/v1/admin/security')
  const run = useDo()
  const [f, setF] = useState<any>(null)
  useEffect(() => { if (sec.data) setF(sec.data) }, [sec.data])
  if (!f) return <div className="noc-empty">{t('noc.loading')}</div>
  const ok = can(me.perms, 'admin', 'admin')
  const num2 = (k: string, label: string, hint?: string) => <label>{label}<input type="number" min={0} value={f[k]} disabled={!ok} onChange={(e) => setF({ ...f, [k]: Number(e.target.value) })} />{hint && <span className="noc-dim">{hint}</span>}</label>
  const chk = (k: string, label: string) => <label className="noc-check"><input type="checkbox" checked={!!f[k]} disabled={!ok} onChange={(e) => setF({ ...f, [k]: e.target.checked })} /> {label}</label>
  return (
    <>
      <PolicyStrength f={f} />
      <div className="noc-kpis noc-kpis--4"><Kpi label={t('admin.sec.locked_now', { n: '' }).replace(/[:\s]+$/, '')} value={sec.data.locked_users} color={sec.data.locked_users ? 'var(--status-danger)' : 'var(--status-success)'} to="/admin/users" hint={t('sp.adm.locked_h')} /><Kpi label={t('admin.sec.twofa')} value={label('sys', sec.data.two_factor?.status)} color="var(--status-warning)" note={t('admin.sec.twofa_plan')} hint={t('sp.adm.twofa_h')} /><Kpi label={t('admin.sec.ip_limit', { n: '' }).replace(/\s{2,}/g, ' ')} value={sec.data.login_rate_per_min_per_ip} to="/admin/audit" hint={t('h.admin-security.ip_limit')} /></div>
      <div className="noc-grid noc-g2">
        <Card title={t('admin.sec.password_policy')} hint={t('h.admin-security.policy')}><div className="noc-form noc-form--col">{num2('min_length', t('admin.sec.min_length'))}{chk('require_upper', `${t('val.pw.upper')} (A–Z)`)}{chk('require_digit', `${t('val.pw.digit')} (0–9)`)}{chk('require_symbol', `${t('val.pw.symbol')} (#$%)`)}</div></Card>
        <Card title={t('admin.sec.lockout')} sub={t('admin.sec.lockout_hint')} hint={t('h.admin-security.lockout')}><div className="noc-form noc-form--col">{num2('max_failures', t('admin.sec.max_failures'), t('admin.sec.zero_off'))}{num2('lock_minutes', t('admin.sec.lock_minutes'))}</div></Card>
      </div>
      {ok && <div><button type="button" className="noc-act noc-act--primary" onClick={async () => { if (await run(() => api('/v1/admin/security', { method: 'PUT', body: JSON.stringify({ min_length: f.min_length, require_upper: f.require_upper, require_digit: f.require_digit, require_symbol: f.require_symbol, max_failures: f.max_failures, lock_minutes: f.lock_minutes }) }), t('ui.saved'))) void sec.refresh() }}>{t('ui.save')}</button></div>}
    </>
  )
}

function System({ me }: { me: PageProps['me'] }) {
  const sys = useLive<any>('/v1/admin/system')
  if (!sys.data) return <div className="noc-empty">{t('noc.loading')}</div>
  const s = sys.data; const ok = can(me.perms, 'admin', 'configure'), root = can(me.perms, 'admin', 'configure')   // root: сървърът иска право „настройва“ за системата
  return (
    <>
      <NotifyHealth />
      <div className="noc-kpis noc-kpis--4">
        <Kpi label={t('admin.sys.version_no')} value={s.version.version} note={s.version.commit} hint={t('h.admin-system.version')} />
        <Kpi label={t('admin.sys.license')} value={s.license.edition === 'pro' ? 'Pro' : 'Standard'} color="var(--status-info)" note={t('admin.sys.license_placeholder')} hint={t('admin.sys.license_hint')} />
        <Kpi label={t('noc.adm.python')} value={s.version.python} color="var(--text-muted)" />
      </div>
      <SystemSettings data={s} canAct={ok} Panel={Card} onSaved={() => void sys.refresh()} />
      <Card title={t('upg.title')} sub={t('upg.sub')}><UpgradePanel canAct={can(me.perms, 'admin', 'admin')} /></Card>
      <Card title={t('cap.title')} sub={t('cap.sub')}><CapacityPanel canAct={can(me.perms, 'admin', 'configure')} /></Card>
      {root && <Card title={t('kb.title')} sub={t('kb.sub')}><KeyBagPanel /></Card>}
      <Card title={t('sl.title')} sub={t('sl.sub')}><SharedLoginPanel canAct={can(me.perms, 'accounts', 'configure')} /></Card>
      <Card title={t('spk.title')} sub={t('spk.sub')}><SettingsPackPanel canAct={can(me.perms, 'admin', 'admin')} /></Card>
      <Card title={t('sx.sec_thr')} sub={t('sx.sec_thr_sub')}><ThresholdsPanel canAct={root} /></Card>
      <Card title={t('sx.sec_geo')} sub={t('sx.sec_geo_sub')}><GeofencePanel canAct={root} /></Card>
      <Card title={t('sx.sec_psk')} sub={t('sx.sec_psk_sub')}><ChannelPskPanel canAct={root} /></Card>
      {root && <Card id="anomaly-thresholds" title={t('srv.an_title')} sub={t('srv.an_sub')}><AnomalyThresholds /></Card>}
      {root && <Card id="map-names" title={t('srv.mn_title')} sub={t('srv.mn_sub')}><MapNamesPanel /></Card>}
      <Card id="ports" title={t('ports.title')} sub={t('ports.sub')}><PortsPanel canAct={ok} /></Card>
      <Card title={t('sx.sec_tpl')} sub={t('sx.sec_tpl_sub')}><TemplatesPanel canAct={can(me.perms, 'admin', 'admin')} /></Card>
      <Card id="backup" title={t('admin.sys.backup')} sub={t('admin.sys.backup_hint')}>
        <BackupPanel canAct={ok} canRun={can(me.perms, 'admin', 'admin')} />
      </Card>
    </>
  )
}
