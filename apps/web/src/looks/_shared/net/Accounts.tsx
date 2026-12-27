/* Акаунтите и връзките на едно място (Брокер): кой е, чий е, от къде е закачен, колко праща, какво ниво има. */
import { Fragment, useState } from 'react'
import { api } from '../../../api'
import { liveStore, useLive } from '../../../core/live'
import { accGroup } from '../../../core/net'
import type { AccGroup, Owner } from '../../../core/net'
import { can } from '../../../core/perms'
import { Link, navigate } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { useConfirm, useDo } from '../admin/common'
import { HelpQ } from '../help'
import { ago } from '../pano/util'
import { OwnerPick, OwnerTag, Secret, UpDown, n0 } from './parts'

export const ACC = '/v1/net/accounts'
type Conn = { client_id: string; ip: string | null; since: string | null; up: boolean; per_min: number | null; subs: number }
type Row = { id: string; username: string; label: string | null; owner: Owner | null; kind: string; product: string | null; created_at: string; topics: string[]; up: boolean; conns: Conn[]; per_min: number | null; since: string | null
  gateways: { id: string; name: string }[]; point: string | null; level: number | null; bound: string | null }
type Other = Conn & { username: string | null; service: boolean }
export type AccData = { rows: Row[]; other: Other[]; error: string | null; summary: { saved: number; up: number; down: number } }
export const useAccounts = () => useLive<AccData>(ACC, { interval: 8000 })
const prod = (p: string) => { const k = `nt.prod.${p}`, v = t(k); return v === k ? p : v }
const GROUPS: AccGroup[] = ['mine', 'friend', 'suite', 'unknown', 'public']

export function NewAccount({ onDone, gateway }: { onDone: () => void; gateway?: string }) {
  useLang()
  const run = useDo()
  const [owner, setOwner] = useState<Owner | null>(null)
  const [label, setLabel] = useState('')
  const [gw, setGw] = useState(gateway ?? '')
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<{ username: string; password: string; level: number; left_out: string[] } | null>(null)
  const go = async () => {
    setBusy(true)
    await run(async () => setMade(await api('/v1/net/accounts', { method: 'POST', body: JSON.stringify({ owner, label: label.trim(), gateway_id: gw.trim() || null }) })))
    setBusy(false); void liveStore.refresh(ACC); void liveStore.refresh('/v1/endpoints')
  }
  if (made) return <Secret user={made.username} password={made.password} onClose={onDone} note={`${t('nt.acc.made', { l: made.level })}${made.left_out?.length ? ` ${t('nt.acc.left', { c: made.left_out.join(', ') })}` : ''}`} />
  return (
    <div className="nt">
      <b>{t('nt.own.q')}</b><OwnerPick value={owner} onChange={setOwner} />
      <div className="nt-form">
        <label>{t('nt.acc.name')}<input className="nt-in" value={label} maxLength={60} onChange={(e) => setLabel(e.target.value)} placeholder={t('nt.acc.name_ph')} /><small>{t('nt.acc.name_h')}</small></label>
        <label>{t('nt.acc.gw')}<input className="nt-in" value={gw} maxLength={9} onChange={(e) => setGw(e.target.value)} placeholder="!a1b2c3d4" /><small>{t('nt.acc.gw_h')}</small></label>
      </div>
      <div className="nt-row"><button type="button" className="nt-btn nt-btn--go" disabled={!owner || !label.trim() || busy} onClick={() => void go()}>{t('nt.acc.make')}</button><button type="button" className="nt-btn" onClick={onDone}>{t('ui.cancel')}</button></div>
    </div>)
}

function Edit({ r, onClose }: { r: Row; onClose: () => void }) {
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const [topics, setTopics] = useState((r.topics ?? []).join('\n'))
  const [label, setLabel] = useState(r.label ?? '')
  const [sec, setSec] = useState<{ username: string; password: string } | null>(null)
  const done = () => { void liveStore.refresh(ACC); void liveStore.refresh('/v1/endpoints') }
  const patch = async (b: object, ok: string) => { if (await run(() => api(`/v1/net/accounts/${r.id}`, { method: 'PATCH', body: JSON.stringify(b) }), ok)) done() }
  const newPass = async () => { if (await ask(t('nt.acc.pass_ask', { n: r.label ?? r.username }))) { await run(async () => setSec(await api(`/v1/net/accounts/${r.id}/password`, { method: 'POST' }))); done() } }
  const setOwner = async (o: Owner) => { if (o !== r.owner && (await ask(t('nt.acc.own_ask', { n: r.label ?? r.username, o: t(`nt.own.${o}`), d: t(`nt.own.${o}.d`) })))) await patch({ owner: o }, t('ui.saved')) }
  const del = async () => { if (await ask(t('nt.acc.del_ask', { n: r.label ?? r.username }))) { if (await run(() => api(`/v1/broker/credentials/${r.id}`, { method: 'DELETE' }), t('nt.acc.deleted'))) { done(); onClose() } } }
  const T = topics.split('\n').map((x) => x.trim()).filter(Boolean)
  return (
    <div className="nt nt-box">
      {sec && <Secret user={sec.username} password={sec.password} onClose={() => setSec(null)} />}
      {r.kind !== 'suite' && <><b>{t('nt.own.q')}</b><OwnerPick value={r.owner} onChange={(o) => void setOwner(o)} /></>}
      <div className="nt-form">
        <label>{t('nt.acc.name')}<input className="nt-in" value={label} maxLength={60} onChange={(e) => setLabel(e.target.value)} /></label>
        {r.kind !== 'suite' && <label>{t('nt.acc.topics')}<textarea className="nt-in" rows={Math.min(6, Math.max(2, T.length))} value={topics} onChange={(e) => setTopics(e.target.value)} /><small>{t('nt.acc.topics_h')}</small></label>}
      </div>
      <div className="nt-row">
        <button type="button" className="nt-btn nt-btn--go" disabled={label === (r.label ?? '') && T.join() === (r.topics ?? []).join()} onClick={() => void patch({ ...(label !== (r.label ?? '') ? { label } : {}), ...(T.join() !== (r.topics ?? []).join() ? { topics: T } : {}) }, t('ui.saved'))}>{t('ui.save')}</button>
        <button type="button" className="nt-btn" onClick={() => void newPass()}>{t('nt.acc.pass')}</button>
        {r.point && <Link to={`/points/${r.point}`} className="nt-btn">{t('nt.acc.point')}</Link>}
        <span className="nt-sp" /><button type="button" className="nt-btn nt-btn--stop" onClick={() => void del()}>{t('ui.delete')}</button>
      </div>{dialog}
    </div>)
}

export function AccountsTable({ me }: { me: PageProps['me'] }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const q = useAccounts()
  const [open, setOpen] = useState<string | null>(null)
  const [add, setAdd] = useState(false)
  const adm = can(me.perms, 'accounts', 'configure'), op = can(me.perms, 'broker', 'operate')
  const d = q.data
  const kick = async (c: Conn, n: string) => { if (await ask(t('nt.acc.kick_ask', { n }))) if (await run(() => api(`/v1/broker/clients/${encodeURIComponent(c.client_id)}`, { method: 'DELETE' }), t('nt.acc.kicked'))) void q.refresh() }
  if (!d) return <div className="nt-empty">{q.error ? q.error.message : t('noc.loading')}</div>
  const guests = d.other.filter((o) => !o.service), svc = d.other.filter((o) => o.service)
  return (
    <div className="nt">
      <div className="nt-strip"><span><b>{d.summary.saved}</b> {t('nt.acc.saved')}</span><span className="nt-up"><b>{d.summary.up}</b> UP</span><span className="nt-down"><b>{d.summary.down}</b> DOWN</span>
        <span className="nt-sp" />{adm && !add && <button type="button" className="nt-btn nt-btn--go" onClick={() => setAdd(true)}>+ {t('nt.acc.new')}</button>}</div>
      {d.error && <div className="nt-box nt-box--bad">{t('nt.acc.broker_down')} <span className="nt-dim">{d.error}</span></div>}
      {add && <div className="nt-box"><NewAccount onDone={() => setAdd(false)} /></div>}
      {!d.rows.length && !guests.length ? <div className="nt-empty">{t('nt.acc.none')}</div> : (
        <div className="nt-scroll"><table className="nt-table"><thead><tr><th>{t('nt.c.name')}</th><th>{t('noc.state')}<HelpQ text={t('nt.c.state_h')} /></th><th>{t('nt.own.q')}<HelpQ text={t('nt.own.h')} /></th><th>{t('nt.c.level')}<HelpQ text={t('nt.c.level_h')} /></th><th>{t('nt.c.from')}<HelpQ text={t('nt.c.from_h')} /></th><th className="r">{t('nt.c.rate')}<HelpQ text={t('nt.c.rate_h')} /></th><th /></tr></thead>
          <tbody>{GROUPS.map((g) => { const L = d.rows.filter((r) => accGroup(r) === g); return L.length === 0 ? null : (
            <Fragment key={g}><tr className="grp"><td colSpan={7}>{t(`nt.ag.${g}`)} · {L.length}</td></tr>
              {L.map((r) => { const to = r.gateways[0] ? `/gateways/${encodeURIComponent(r.gateways[0].id)}` : r.point ? `/points/${r.point}` : null; return (
                <Fragment key={r.id}><tr className={`${to ? 'go' : ''}${open === r.id ? ' on' : ''}`} onClick={() => to && navigate(to)}>
                  <td><b>{r.label ?? r.gateways[0]?.name ?? (r.kind === 'suite' && r.product ? prod(r.product) : r.username)}</b>{r.gateways.length > 1 && <span className="nt-dim"> +{r.gateways.length - 1}</span>}<div className="nt-dim">{r.username}</div></td>
                  <td><UpDown up={r.up} dim={r.up && r.since ? ago(r.since) : undefined} /></td><td><OwnerTag o={r.owner ?? (r.kind === 'gateway' ? 'mine' : null)} /></td><td>{r.level ?? '—'}</td>
                  <td>{r.conns.length ? r.conns.map((c) => <div key={c.client_id}>{c.ip ?? '—'}<span className="nt-dim"> · {c.client_id}</span></div>) : '—'}</td><td className="r">{r.per_min == null ? '—' : r.per_min}</td>
                  <td className="r" onClick={(e) => e.stopPropagation()}><span className="nt-row" style={{ justifyContent: 'flex-end' }}>{op && r.conns[0] && <button type="button" className="nt-btn" onClick={() => void kick(r.conns[0], r.label ?? r.username)}>{t('noc.brk.kick')}</button>}{adm && <button type="button" className="nt-btn" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? null : r.id)}>{t('nt.edit')}</button>}</span></td></tr>
                  {open === r.id && <tr><td colSpan={7}><Edit key={r.id} r={r} onClose={() => setOpen(null)} /></td></tr>}</Fragment>) })}</Fragment>) })}
            {guests.length > 0 && <><tr className="grp"><td colSpan={7}>{t('nt.ag.guests')} · {guests.length}</td></tr>{guests.map((c) => <tr key={c.client_id}><td><b>{c.username ?? t('nt.acc.anon')}</b><div className="nt-dim">{c.client_id}</div></td><td><UpDown up={c.up} dim={c.since ? ago(c.since) : undefined} /></td><td><OwnerTag o={null} /></td><td>—</td><td>{c.ip ?? '—'}</td><td className="r">{c.per_min ?? '—'}</td><td className="r">{op && <button type="button" className="nt-btn" onClick={() => void kick(c, c.username ?? c.client_id)}>{t('noc.brk.kick')}</button>}</td></tr>)}</>}
          </tbody></table></div>)}
      {svc.length > 0 && <details><summary>{t('nt.acc.svc', { n: svc.length })}</summary><p className="nt-dim">{t('nt.acc.svc_h')}</p><table className="nt-table"><tbody>{svc.map((c) => <tr key={c.client_id}><td>{c.client_id}</td><td>{c.username ?? '—'}</td><td>{c.ip}</td><td><UpDown up={c.up} /></td></tr>)}</tbody></table></details>}
      <Denied />
      {dialog}
    </div>)
}

function Denied() {
  const q = useLive<{ username: string | null; ip: string | null; reason: string | null; n: number; last: string }[]>('/v1/net/denied', { interval: 30_000 })
  const L = q.data ?? []
  const why = (r: string | null) => { const k = `nt.den.${r}`, v = t(k); return v === k ? r ?? '—' : v }
  return (
    <details open={L.length > 0 && L.length <= 5}><summary>{t('nt.den.title')} · {n0(L.reduce((a, x) => a + x.n, 0))}</summary>
      {!L.length ? <p className="nt-dim">{t('nt.den.none')}</p> : <table className="nt-table"><thead><tr><th>{t('nt.user')}</th><th>IP</th><th>{t('noc.reason')}</th><th className="r">{t('nt.den.n')}</th><th>{t('noc.guards.last')}</th></tr></thead>
        <tbody>{L.map((x, i) => <tr key={i}><td><b>{x.username ?? t('nt.acc.anon')}</b></td><td>{x.ip ?? '—'}</td><td>{why(x.reason)}</td><td className="r">{x.n}</td><td title={fmtDateTime(x.last)}>{ago(x.last)}</td></tr>)}</tbody></table>}
    </details>)
}

