/* „Събития“ — ред най-долу в „Обзор“: батерия, замлъкване и зони само за наблюдаваните устройства (мои, предпочитани, от
 * MeshControl), плюс системните. „Потвърди“, „Заглуши“, „Върни“. Свит е, докато няма отворени. */
import { can } from '../../../core/perms'
import { useEffect, useState } from 'react'
import { api } from '../../../api'
import { critText } from '../../../components/ProfileAlerts'
import { eventPath, inTab } from '../../../core/health'
import type { CEvent, CTab } from '../../../core/health'
import { flashTo } from '../../../core/flash'
import { liveStore, useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import { useNodeTitle } from '../../../names'
import type { PageProps } from '../../types'
import { useDo } from '../admin/common'
import { HelpQ } from '../help'
import '../../../components/panels.css'

const CRIT = '/v1/critical-events?status=all&hours=168&limit=500'
const HOURS = [1, 4, 24, 168]
const TABS: CTab[] = ['open', 'quiet', 'resolved']

export default function EventsRow({ me }: { me: PageProps['me'] }) {
  useLang()
  const cq = useLive<{ events: CEvent[]; counts: Record<string, number> }>(CRIT, { interval: 10_000 })
  const run = useDo()
  const nameOf = useNodeTitle()
  const [tab, setTab] = useState<CTab>('open')
  const [quiet, setQuiet] = useState<string | null>(null)
  const act = can(me.perms, 'dashboard', 'operate')
  const ev = cq.data?.events ?? []
  const list = ev.filter((e) => inTab(e, tab))
  const cnt = (x: CTab) => (x === 'quiet' ? (cq.data?.counts.acked ?? 0) + (cq.data?.counts.silenced ?? 0) : cq.data?.counts[x] ?? 0)
  const [open, setOpen] = useState(() => typeof location !== 'undefined' && location.hash === '#events')
  useEffect(() => { if (location.hash === '#events') flashTo('events') }, [cq.data === undefined])
  async function call(e: CEvent, what: 'ack' | 'silence' | 'unsilence', hours?: number) {
    setQuiet(null)
    await run(() => api(`/v1/critical-events/${encodeURIComponent(e.event_key)}/${what}`, { method: 'POST', body: hours ? JSON.stringify({ hours }) : undefined }), t(`hlt.done.${what}`))
    await cq.refresh()
    void liveStore.refresh('/v1/critical-events?status=open&hours=168&limit=500')
  }
  return (
    <section className="mo-ev" id="events">
      <button type="button" className="mo-shelf__h" aria-expanded={open} onClick={() => setOpen(!open)}><i aria-hidden>{open ? '▾' : '▸'}</i><b>{t('mo.ev.title')}</b> · {cnt('open')}<span className="mo-dim">{t('mo.ev.sub')}</span></button>
      {open && <>
        <p className="mo-note">{t('mo.ev.what')}</p>
        <div className="mgp">
          <div className="mgp__chips" role="tablist">{TABS.map((x) => <button key={x} type="button" role="tab" aria-selected={tab === x} className={`mgp__chip${tab === x ? ' on' : ''}`} onClick={() => setTab(x)}>{t(`hlt.tab.${x}`)} · {cnt(x)}</button>)}</div>
          {cq.error && !cq.data ? <p className="mgp__bad" role="alert">{String(cq.error)}</p> : !cq.data ? <p className="mgp__hint">{t('noc.loading')}</p>
            : !list.length ? <p className="mgp__hint">{t(`hlt.none.${tab}`)}</p> : (
            <div className="mgp__scroll"><table className="mgp__table"><thead><tr><th>{t('hlt.what')}</th><th>{t('hlt.since')}</th><th>{t('hlt.last')}</th><th>{t('hlt.times')}<HelpQ text={t('hlt.times_h')} /></th><th /></tr></thead>
              <tbody>{list.map((e) => { const to = eventPath(e); const text = critText(e, nameOf); return (
                <tr key={e.event_key}>
                  <td><b className={e.severity === 'critical' ? 'mgp__bad' : ''}>{to ? <button type="button" className="mgp__link" onClick={() => navigate(to)}>{text}</button> : text}</b>
                    <div className="mgp__hint">{detail(e)}</div></td>
                  <td>{fmtDateTime(e.first_seen_at)}</td><td>{fmtDateTime(e.resolved_at ?? e.last_seen_at)}</td><td>{e.occurrences}</td>
                  <td><div className="mgp__row">{act && e.status !== 'resolved' && <>
                    {e.status === 'open' && <button type="button" className="mgp__btn" onClick={() => void call(e, 'ack')}>{t('hlt.ack')}</button>}
                    {e.status !== 'silenced' && <button type="button" className="mgp__btn" aria-expanded={quiet === e.event_key} onClick={() => setQuiet(quiet === e.event_key ? null : e.event_key)}>{t('hlt.silence')}</button>}
                    {e.status !== 'open' && <button type="button" className="mgp__btn" onClick={() => void call(e, 'unsilence')}>{t('hlt.back')}</button>}
                    {quiet === e.event_key && <span className="mgp__chips">{HOURS.map((n) => <button key={n} type="button" className="mgp__chip" onClick={() => void call(e, 'silence', n)}>{n < 48 ? t('hlt.hour', { n }) : t('hlt.day', { n: n / 24 })}</button>)}</span>}
                  </>}</div></td>
                </tr>) })}</tbody></table></div>)}
        </div>
      </>}
    </section>
  )
}

function detail(e: CEvent): string {
  const p = e.payload ?? {}, out: string[] = []
  if (e.kind === 'battery' && p.battery != null) out.push(t('hlt.d.battery', { n: p.battery }))
  if (e.kind === 'silence' && p.silent_hours != null) out.push(t('hlt.d.silence', { n: p.silent_hours }))
  if (e.kind === 'deadletter' && p.deadletter_24h != null) out.push(t('hlt.d.dead', { n: p.deadletter_24h }))
  if (e.kind === 'geofence' && p.zone) out.push(t('hlt.d.geo', { z: p.zone, d: p.distance_m ?? '?', r: p.radius_m ?? '?' }))
  if (e.status === 'acked') out.push(t('hlt.d.acked', { u: e.acked_by ?? '—' }))
  if (e.status === 'silenced' && e.silenced_until) out.push(t('hlt.d.silenced', { t: fmtDateTime(e.silenced_until), u: e.acked_by ?? '—' }))
  return out.join(' · ')
}
