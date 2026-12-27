/* Администрация: потребители, сигурност, система; роли и права, сесии и одит са общи с NOC (looks/_shared/admin). */
import { label } from '../../../core/label'
import SharedLoginPanel from '../../../components/SharedLoginPanel'
import KeyBagPanel from '../../../components/KeyBagPanel'
import CapacityPanel from '../../../components/CapacityPanel'
import BackupPanel from '../../../components/BackupPanel'
import PortsPanel from '../../../components/PortsPanel'
import { AnomalyThresholds, MapNamesPanel } from '../../../components/ServerSettings'
import SettingsPackPanel from '../../../components/SettingsPackPanel'
import { useEffect, useState } from 'react'
import { api } from '../../../api'
import { Glyph, Tip, VizSwitch } from '../../../components/kit'
import UpgradePanel from '../../../components/UpgradePanel'
import { useLive } from '../../../core/live'
import { useShell } from '../../shellContext'
import { can, covers } from '../../../core/perms'
import type { Perms } from '../../../core/perms'
import { Link, useRoute } from '../../../core/router'
import { actName } from '../../../core/actions'
import { fmtDateTime, t, useLang } from '../../../i18n'
import { useDo } from '../../_shared/admin/common'
import { outranks } from '../../_shared/admin/rights'
import { useUserActions } from '../../_shared/admin/UserActions'
import RightsScreen from '../../_shared/admin/RightsScreen'
import SessionsScreen from '../../_shared/admin/SessionsScreen'
import AuditScreen from '../../_shared/admin/AuditScreen'
import SystemSettings from '../../_shared/admin/SystemSettings'
import { ROUTES } from '../../../core/routes'
import type { PageProps } from '../../types'
import { Empty, Kpi, PageHead, Pill, SpPanel, ago, hhmm, num } from '../kit'
import { PolicyStrength, SessionLanes } from '../../_shared/admin/AdminParts'
import NotifyHealth from '../../../components/NotifyHealth'
import { ChannelPskPanel, GeofencePanel, TemplatesPanel, ThresholdsPanel } from '../../../components/SystemExtras'
import { HelpQ } from '../../_shared/help'

const TABS: [string, string, string][] = [['admin-users', '/admin/users', 'nav.admin_users'], ['admin-roles', '/admin/roles', 'nav.admin_roles'], ['admin-sessions', '/admin/sessions', 'nav.admin_sessions'], ['admin-audit', '/admin/audit', 'nav.admin_audit'], ['admin-security', '/admin/security', 'nav.admin_security'], ['admin-system', '/admin/system', 'nav.admin_system']]
function Head({ title, sub }: { title: string; sub: string }) {
  const { route } = useRoute()
  const { me } = useShell()
  return <><PageHead kicker={t('nav.group.admin')} title={title} sub={sub} />
    <nav className="sp-tabs" aria-label={t('nav.group.admin')}>{TABS.filter(([id]) => can(me.perms, ROUTES.find((r) => r.id === id)?.module)).map(([id, p, k]) => <Link key={id} to={p} className={route?.id === id ? 'on' : ''}>{t(k)}</Link>)}</nav></>
}
type User = { id: string; username: string; role: string; role_id: string; kind: string; disabled: boolean; expired: boolean; locked: boolean; last_login_at: string | null; sessions: number; expires_at: string | null; note: string }
type Role = { id: string; name: string; builtin: boolean; base: string; perms: Perms; description: string; users: number }
const KIND_G: Record<string, string> = { human: 'own', service: 'service', suite_product: 'external', guest: 'guest' }
const KINDS = ['human', 'service', 'suite_product', 'guest'] as const
const KIND_C: Record<string, string> = { human: 'var(--accent-primary)', service: 'var(--cat-3)', suite_product: 'var(--cat-2)', guest: 'var(--status-warning)' }

/** гост: пръстен на оставащото време (до 7 дни = пълен) */
function Expiry({ at }: { at: string }) {
  const left = Date.parse(at) - Date.now(), r = 16, c = 2 * Math.PI * r, f = Math.max(0, Math.min(1, left / (7 * 86400e3)))
  const lbl = left <= 0 ? t('sp2.adm.expired') : left < 86400e3 ? t('sp2.adm.left_h', { n: Math.ceil(left / 3600e3) }) : t('sp2.adm.left_d', { n: Math.ceil(left / 86400e3) })
  return <span className="sp-exp" title={fmtDateTime(at)}><svg width="40" height="40" viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r={r} fill="none" stroke="var(--border-default)" strokeWidth="5" /><circle cx="20" cy="20" r={r} fill="none" stroke={left < 86400e3 ? 'var(--status-danger)' : 'var(--status-warning)'} strokeWidth="5" strokeDasharray={`${c * f} ${c}`} transform="rotate(-90 20 20)" /></svg><b>{lbl}</b></span>
}

function Users({ me }: { me: PageProps['me'] }) {
  const cfg = can(me.perms, 'accounts', 'configure')
  const users = useLive<User[]>('/v1/admin/users', { interval: 15_000 })
  const roles = useLive<Role[]>('/v1/admin/roles')
  const run = useDo(); const { actions: acts, dialogs } = useUserActions(me, () => void users.refresh())
  const [nu, setNu] = useState({ username: '', password: '', role_id: 'viewer', kind: 'human', expires: '' })
  // първоначалната роля е първата, която този човек може да даде (иначе полето показва една, а се праща друга)
  useEffect(() => {
    const ok = (roles.data ?? []).filter((r) => covers(me, r))
    if (ok.length && !ok.some((r) => r.id === nu.role_id)) setNu((x) => ({ ...x, role_id: ok[ok.length - 1].id }))
  }, [roles.data]) // eslint-disable-line react-hooks/exhaustive-deps
  const noLogin = nu.kind === 'service' || nu.kind === 'suite_product'   // само те получават генерирана парола (както в NOC)
  const all = users.data ?? []
  const [kf, setKf] = useState<string | null>(null)   // филтър „вид“ — идва от клик върху числата горе
  const list = kf ? all.filter((u) => u.kind === kf) : all
  const create = async (e: React.FormEvent) => { e.preventDefault(); if (await run(() => api('/v1/admin/users', { method: 'POST', body: JSON.stringify({ username: nu.username, role_id: nu.role_id, kind: nu.kind, password: nu.password || undefined,
      expires_at: nu.expires ? new Date(nu.expires).toISOString() : undefined }) }), t('sp.saved'))) { setNu({ ...nu, username: '', password: '', expires: '' }); void users.refresh() } }
  const mine = (u: User) => outranks(me.role, u.role)   // равен не пипа равен: само по-ниско стъпало (rights.ts)
  const patch = async (u: User, b: object) => { if (await run(() => api(`/v1/admin/users/${u.id}`, { method: 'PATCH', body: JSON.stringify(b) }), t('sp.saved'))) void users.refresh() }
  return (
    <div className="sp-page"><Head title={t('nav.admin_users')} sub={t('sp.adm.users_sub')} />
      <div className="sp-kpis sp-kpis--5"><Kpi label={t('sp.adm.u_total')} value={all.length} active={!kf} hint={t('sp.adm.filter_h')} onClick={() => setKf(null)} />{KINDS.map((k) => <Kpi key={k} label={t(`sp.adm.kind.${k}`)} value={all.filter((u) => u.kind === k).length} color={KIND_C[k]} note={t(`sp2.adm.kind_${k}`)} active={kf === k} hint={t('sp.adm.filter_h')} onClick={() => setKf(kf === k ? null : k)} />)}</div>
      <SpPanel title={t('sp.adm.users')} sub={t('sp2.adm.users_sub')}>
        <VizSwitch id="sp-adm-users" defaultView="kinds" views={[
          { id: 'kinds', label: t('sp2.adm.v_kinds'), render: () => (
            <div className="sp-groups sp-groups--4">{KINDS.filter((k) => !kf || kf === k).map((k) => { const us = all.filter((u) => u.kind === k); return (
              <article key={k} className="sp-group" style={{ ['--c' as any]: KIND_C[k] }}>
                <h3><b role="button" tabIndex={0} className="sp-link" title={t('sp.adm.filter_h')} onClick={() => setKf(kf === k ? null : k)}>{us.length}</b><Glyph id={KIND_G[k]} /> {t(`sp.adm.kind.${k}`)}</h3><p className="sp-dim">{t(`sp2.adm.kind_${k}`)}</p>
                {us.map((u) => <div key={u.id} className="sp-ucard"><span className="sp-user__av">{u.username.slice(0, 1).toUpperCase()}</span><span><b>{u.username}</b>{u.disabled && <Pill tone="bad">{t('sp.adm.disabled')}</Pill>}<em className="sp-dim">{(roles.data ?? []).find((r) => r.id === u.role_id)?.name ?? u.role} · {ago(u.last_login_at)}</em></span>{u.expires_at && <Expiry at={u.expires_at} />}{cfg && acts(u)}</div>)}
                {!us.length && <span className="sp-dim">{t('sp.none')}</span>}
              </article>) })}</div>) },
          { id: 'table', label: t('sp.viz.table'), render: () => (
        <div className="sp-scroll"><table className="sp-table"><thead><tr><th>{t('sp.adm.user')}</th><th>{t('sp.adm.kind')}<HelpQ text={t('h.admin-users.kind')} /></th><th>{t('sp.adm.role')}<HelpQ text={t('h.admin-users.role')} /></th><th>{t('sp.adm.last_login')}</th><th className="r">{t('nav.admin_sessions')}<HelpQ text={t('h.admin-users.sessions')} /></th><th /></tr></thead>
          <tbody>{list.map((u) => <tr key={u.id}><td><b>{u.username}</b> {u.locked && <Glyph id="locked" />} {u.disabled && <Pill tone="bad">{t('sp.adm.disabled')}</Pill>}</td><td><Glyph id={KIND_G[u.kind] ?? 'own'} /> {t(`sp.adm.kind.${u.kind}`)}</td>
            <td>{!cfg || u.id === me.id || !mine(u) ? <Tip text={t(!cfg ? 'adm.no_right' : u.id === me.id ? 'adm.self_role' : 'adm.above')}><span tabIndex={0}><Glyph id="locked" /> {(roles.data ?? []).find((r) => r.id === u.role_id)?.name ?? u.role}</span></Tip> : <select value={u.role_id} onChange={(e) => void patch(u, { role_id: e.target.value })} aria-label={t('sp.adm.role')}>{(roles.data ?? []).filter((r) => covers(me, r)).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select>}</td><td>{ago(u.last_login_at)}</td><td className="r">{u.sessions}</td>
            <td>{cfg && acts(u)}</td></tr>)}</tbody></table></div>) },
        ]} />
      </SpPanel>
      {cfg && <SpPanel title={t('sp.adm.new_user')}>
        <form className="sp-form" onSubmit={(e) => void create(e)}>
          <label>{t('sp.adm.user')}<input required minLength={3} value={nu.username} onChange={(e) => setNu({ ...nu, username: e.target.value })} /></label>
          <label>{t('sp.adm.password')}<input type="password" value={nu.password} required={!noLogin} onChange={(e) => setNu({ ...nu, password: e.target.value })} placeholder={noLogin ? t('sp.adm.pw_auto') : undefined} /></label>
          <label>{t('sp.adm.role')}<HelpQ text={t('h.admin-users.role')} /><select value={nu.role_id} onChange={(e) => setNu({ ...nu, role_id: e.target.value })}>{(roles.data ?? []).filter((r) => covers(me, r)).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
          <label>{t('sp.adm.kind')}<HelpQ text={t('h.admin-users.kind')} /><select value={nu.kind} onChange={(e) => setNu({ ...nu, kind: e.target.value })}>{['human', 'service', 'suite_product', 'guest'].map((k) => <option key={k} value={k}>{t(`sp.adm.kind.${k}`)}</option>)}</select></label>
          <label>{t('admin.users.expires')}{nu.kind === 'guest' && ' *'}<HelpQ text={t('h.admin-users.expires')} /><input type="datetime-local" value={nu.expires} required={nu.kind === 'guest'} onChange={(e) => setNu({ ...nu, expires: e.target.value })} /></label>
          <button className="sp-btn sp-btn--go" type="submit">{t('sp.adm.create')}</button>
        </form>
      </SpPanel>}{dialogs}
    </div>
  )
}

function Security({ me }: { me: PageProps['me'] }) {
  const ok = can(me.perms, 'admin', 'admin')
  const s = useLive<any>('/v1/admin/security'); const run = useDo(); const [d, setD] = useState<any>(null)
  useEffect(() => { if (s.data) setD(s.data) }, [s.updatedAt]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <div className="sp-page"><Head title={t('nav.admin_security')} sub={t('sp.adm.sec_sub')} /><Empty>{t('sp.time.loading')}</Empty></div>
  const save = async () => { const { min_length, require_upper, require_digit, require_symbol, max_failures, lock_minutes } = d; if (await run(() => api('/v1/admin/security', { method: 'PUT', body: JSON.stringify({ min_length, require_upper, require_digit, require_symbol, max_failures, lock_minutes }) }), t('sp.saved'))) void s.refresh() }
  const num2 = (k: string, l: string) => <label>{l}<input type="number" value={d[k]} disabled={!ok} onChange={(e) => setD({ ...d, [k]: +e.target.value })} /></label>
  const chk = (k: string, l: string) => <label className="sp-chk"><input type="checkbox" checked={d[k]} disabled={!ok} onChange={(e) => setD({ ...d, [k]: e.target.checked })} /> {l}</label>
  return (
    <div className="sp-page"><Head title={t('nav.admin_security')} sub={t('sp.adm.sec_sub')} />
      <PolicyStrength f={d} />
      <div className="sp-kpis sp-kpis--4"><Kpi label={t('sp.adm.locked')} value={d.locked_users} color={d.locked_users ? 'var(--status-danger)' : 'var(--status-success)'} to="/admin/users" hint={t('sp.adm.locked_h')} /><Kpi label={t('sp.adm.minlen')} value={d.min_length} hint={t('sp.adm.minlen_h')} /><Kpi label={t('sp.adm.maxfail')} value={d.max_failures} color="var(--status-warning)" hint={t('sp.adm.maxfail_h')} /><Kpi label="2FA" value={t('sp.adm.planned')} color="var(--text-muted)" hint={t('sp.adm.twofa_h')} /></div>
      <SpPanel title={<>{t('sp.adm.pw_policy')}<HelpQ text={t('h.admin-security.policy_sp')} /></>}><div className="sp-form">{num2('min_length', t('sp.adm.minlen'))}{num2('max_failures', t('sp.adm.maxfail'))}{num2('lock_minutes', t('sp.adm.lockmin'))}{chk('require_upper', t('sp.adm.upper'))}{chk('require_digit', t('sp.adm.digit'))}{chk('require_symbol', t('sp.adm.symbol'))}{ok && <button className="sp-btn sp-btn--go" onClick={() => void save()}>{t('sp.adm.save')}</button>}</div></SpPanel>
    </div>
  )
}

function System({ me }: { me: PageProps['me'] }) {
  const ok = can(me.perms, 'admin', 'configure'), adm = can(me.perms, 'admin', 'admin'), root = can(me.perms, 'admin', 'configure')   // root: сървърът иска право „настройва“ за системата
  const s = useLive<any>('/v1/admin/system'); const run = useDo()
  const bk = async () => { await run(() => api('/v1/admin/backup', { method: 'POST' }), t('sp.adm.backup_ok')) }
  const d = s.data
  if (!d) return <div className="sp-page"><Head title={t('nav.admin_system')} sub={t('sp.adm.sys_sub')} /><NotifyHealth /><Empty>{t('sp.time.loading')}</Empty></div>
  return (
    <div className="sp-page"><Head title={t('nav.admin_system')} sub={t('sp.adm.sys_sub')} />
      <div className="sp-kpis sp-kpis--4"><Kpi label={t('sp.adm.version')} value={d.version.version} note={d.version.commit} hint={t('h.admin-system.version')} /><Kpi label={t('sp.adm.license')} value={label('sys', d.license.edition)} note={label('sys', d.license.status)} color="var(--cat-3)" /><Kpi label={t('sp.adm.tz')} value={d.defaults.timezone} color="var(--cat-6)" /><Kpi label={t('sp.adm.backup')} value={label('sys', d.backup.mode)} note={d.backup.command} color="var(--cat-4)" onClick={adm ? () => void bk() : undefined} hint={t('h.admin-system.backup_kpi')} /></div>
      <SystemSettings data={d} canAct={ok} Panel={SpPanel} onSaved={() => void s.refresh()} />
      <SpPanel title={t('upg.title')} sub={t('upg.sub')}><UpgradePanel canAct={adm} /></SpPanel>
      <SpPanel title={t('cap.title')} sub={t('cap.sub')}><CapacityPanel canAct={ok} /></SpPanel>
      <SpPanel id="backup" title={t('admin.sys.backup')} sub={t('admin.sys.backup_hint')}><BackupPanel canAct={ok} canRun={adm} /></SpPanel>
      {root && <SpPanel id="anomaly-thresholds" title={t('srv.an_title')} sub={t('srv.an_sub')}><AnomalyThresholds /></SpPanel>}
      {root && <SpPanel id="map-names" title={t('srv.mn_title')} sub={t('srv.mn_sub')}><MapNamesPanel /></SpPanel>}
      <SpPanel id="ports" title={t('ports.title')} sub={t('ports.sub')}><PortsPanel canAct={ok} /></SpPanel>
      {root && <SpPanel title={t('kb.title')} sub={t('kb.sub')}><KeyBagPanel /></SpPanel>}
      <SpPanel title={t('sl.title')} sub={t('sl.sub')}><SharedLoginPanel canAct={can(me.perms, 'accounts', 'configure')} /></SpPanel>
      <SpPanel title={t('spk.title')} sub={t('spk.sub')}><SettingsPackPanel canAct={adm} /></SpPanel>
      <SpPanel title={t('sx.sec_thr')} sub={t('sx.sec_thr_sub')}><ThresholdsPanel canAct={root} /></SpPanel>
      <SpPanel title={t('sx.sec_geo')} sub={t('sx.sec_geo_sub')}><GeofencePanel canAct={root} /></SpPanel>
      <SpPanel title={t('sx.sec_psk')} sub={t('sx.sec_psk_sub')}><ChannelPskPanel canAct={root} /></SpPanel>
      <SpPanel title={t('sx.sec_tpl')} sub={t('sx.sec_tpl_sub')}><TemplatesPanel canAct={adm} /></SpPanel>
    </div>
  )
}

const UI = { Panel: SpPanel }

export default function SpAdmin(props: PageProps) {
  useLang()
  const id = props.route.id
  if (id === 'admin-roles') return <div className="sp-page"><Head title={t('nav.admin_roles')} sub={t('adx.sub_roles')} /><RightsScreen {...props} ui={UI} /></div>
  if (id === 'admin-sessions') return <div className="sp-page"><Head title={t('nav.admin_sessions')} sub={t('adx.sub_sessions')} /><SessionsScreen {...props} ui={UI} /></div>
  if (id === 'admin-audit') return <div className="sp-page"><Head title={t('nav.admin_audit')} sub={t('adx.sub_audit')} /><AuditScreen {...props} ui={UI} /></div>
  if (id === 'admin-security') return <Security me={props.me} />
  if (id === 'admin-system') return <System me={props.me} />
  return <Users me={props.me} />
}
