/* Сесии (NOC и Метро): кой е влязъл, колко са, кой работи в момента — по роли; прекъсване и блокиране по стълбата. */
import { api } from '../../../api'
import { Glyph } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import type { ItUi } from '../integrations/IntegrationsScreen'
import { ago } from '../pano/util'
import { SessionLanes } from './AdminParts'
import { shortAgent } from './agent'
import { useConfirm, useDo } from './common'
import { useWhy } from './why'
import './screens.css'

type S = { id: string; user_id: string; username: string; role: string; created_at: string; last_seen_at: string; expires_at: string; ip: string; user_agent: string; online: boolean; current: boolean; can_stop: boolean; can_block: boolean }
type B = { id: string; username: string; role: string; reason: string | null; can_unblock: boolean }
const ROLES = ['admin', 'operator', 'viewer'] as const

export default function SessionsScreen({ me, ui }: PageProps & { ui: Pick<ItUi, 'Panel'> }) {
  useLang()
  const { Panel } = ui
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const { askWhy, whyDialog } = useWhy()
  const ss = useLive<S[]>('/v1/admin/sessions', { interval: 10_000 })
  const bl = useLive<B[]>('/v1/admin/sessions/blocked', { interval: 20_000 })
  const act = can(me.perms, 'sessions', 'operate')
  const L = ss.data ?? [], on = L.filter((s) => s.online), blocked = bl.data ?? []
  const refresh = () => { void ss.refresh(); void bl.refresh() }
  const names = (l: S[]) => [...new Set(l.map((s) => s.username))]
  const post = (id: string, body: object) => api(`/v1/admin/sessions/block/${id}`, { method: 'POST', body: JSON.stringify(body) })

  async function stop(s: S) { if (await ask(t('adx.s_stop_q', { u: s.username, ip: s.ip })) && await run(() => api(`/v1/admin/sessions/${s.id}`, { method: 'DELETE' }), t('admin.sessions.revoked'))) refresh() }
  async function block(s: S) {
    const reason = await askWhy(t('adx.block_t', { u: s.username }), <p>{t('adx.block_x')}</p>)
    if (reason && await run(() => post(s.user_id, { reason }), t('adx.blocked'))) refresh()
  }

  return (
    <div className="adx">
      <div className="adx-kpis">
        <div><b>{L.length}</b><span>{t('adx.s_open')}</span></div>
        <div className="ok"><b>{on.length}</b><span>{t('adx.s_now')}</span><small>{names(on).join(', ') || '—'}</small></div>
        {ROLES.map((r) => <div key={r}><b>{L.filter((s) => s.role === r).length}</b><span>{t(`adx.role.${r}`)}</span></div>)}
        <div className={blocked.length ? 'bad' : ''}><b>{blocked.length}</b><span>{t('adx.s_blocked')}</span></div>
      </div>
      <p className="adx-dim">{t(act ? `adx.s_rule_${me.role}` : 'adx.s_rule_none')}</p>
      {ROLES.map((r) => { const G = L.filter((s) => s.role === r); return (
        <Panel key={r} title={`${t(`adx.roles.${r}`)} · ${G.length}`}>
          {!G.length ? <p className="adx-dim">{t('adx.s_nobody')}</p> : (
            <div className="adx-scroll"><table className="adx-tbl"><thead><tr><th>{t('admin.users.username')}</th><th>{t('adx.s_state')}</th><th>{t('adx.s_from')}</th><th>{t('admin.sessions.started')}</th><th>{t('admin.sessions.last_seen')}</th><th>{t('admin.sessions.expires')}</th><th /></tr></thead>
              <tbody>{G.map((s) => (
                <tr key={s.id} className={s.current ? 'me' : ''}>
                  <td><b>{s.username}</b>{s.current && <span className="adx-tag">{t('adx.s_mine')}</span>}</td>
                  <td className={s.online ? 'adx-ok' : 'adx-dim'}>{s.online ? `● ${t('adx.s_works')}` : `○ ${t('adx.s_idle')}`}</td>
                  <td><span className="adx-mono">{s.ip}</span> <span className="adx-dim">{shortAgent(s.user_agent)}</span></td>
                  <td>{fmtDateTime(s.created_at)}</td><td>{t('nmc.ago', { x: ago(s.last_seen_at) })}</td><td>{fmtDateTime(s.expires_at)}</td>
                  <td><div className="adx-acts">
                    {s.can_stop && <button type="button" className="ui-btn ui-btn--sm" onClick={() => void stop(s)}>{t('adx.s_stop')}</button>}
                    {s.can_block && <button type="button" className="ui-btn ui-btn--sm ui-btn--danger" onClick={() => void block(s)}>{t('adx.b_block')}</button>}
                    {!s.can_stop && !s.current && <span className="adx-dim"><Glyph id="locked" /> {t('adx.peer')}</span>}
                  </div></td>
                </tr>))}</tbody></table></div>)}
        </Panel>) })}
      {!!blocked.length && <Panel title={t('adx.s_blocked')}>
        <table className="adx-tbl"><tbody>{blocked.map((b) => <tr key={b.id}><td><b>{b.username}</b></td><td>{t(`adx.role.${b.role}`)}</td><td className="adx-dim">{b.reason ?? '—'}</td>
          <td><div className="adx-acts">{b.can_unblock && <button type="button" className="ui-btn ui-btn--sm" onClick={async () => { if (await run(() => post(b.id, { blocked: false }), t('adx.unblocked'))) refresh() }}>{t('adx.b_unblock')}</button>}</div></td></tr>)}</tbody></table></Panel>}
      {!!L.length && <Panel title={t('adx.s_day')}><SessionLanes list={L} /></Panel>}
      {dialog}{whyDialog}
    </div>)
}
