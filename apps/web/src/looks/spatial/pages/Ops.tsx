/* Оперативни екрани на Метро: Инцидент · Аномалия · n8n · Grafana. Инцидентът е „линия“ със спирки-бележки (като времевата линия на мониторинга),
 * всяко число носи подсказка и действие. Логиката е в _shared/ops/incident.ts (общa с NOC). */
import N8nConnect from '../../_shared/ops/N8nConnect'
import CleanStreamPanel from '../../../components/CleanStreamPanel'
import { useState } from 'react'
import { EntityChip, Tip, VizSwitch } from '../../../components/kit'
import { CopyLink } from '../../../components/CopyLink'
import N8nTemplates from '../../../components/N8nTemplates'
import { N8nSettings } from '../../../components/ServerSettings'
import OwnerReport from '../../../components/OwnerReport'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link, navigate } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import { useNodeText } from '../../../names'
import { useConfirm } from '../../_shared/admin/common'
import type { PageProps } from '../../types'
import { cleanWhy } from '../../_shared/text'
import { culpritPath, kindName, makeN8nMqtt, makeN8nToken, useAnomalyOne, useIncident } from '../../_shared/ops/incident'
import type { GrafanaStatus, N8nStatus, Secret } from '../../_shared/ops/incident'
import { Empty, Kpi, PageHead, Pill, SpPanel, ago, num } from '../kit'
import { flashTo } from '../../../core/flash'
import { HelpQ } from '../../_shared/help'

const dur = (from: string, to?: string | null): string => {
  const m = Math.max(0, Math.round(((to ? Date.parse(to) : Date.now()) - Date.parse(from)) / 60000))
  return m < 90 ? t('ops.inc.min', { n: m }) : m < 2880 ? t('ops.inc.hours', { n: Math.round(m / 60) }) : t('ops.inc.days', { n: Math.round(m / 1440) })
}

/* ---------- Инцидент ---------- */
export function SpIncident({ me }: PageProps) {
  useLang()
  const inc = useIncident()
  const { ask, dialog } = useConfirm()
  const canAct = can(me.perms, 'dashboard', 'operate')
  const [title, setTitle] = useState(''), [look, setLook] = useState(60), [note, setNote] = useState(''), [summary, setSummary] = useState('')
  const { cur, active, list, notes } = inc
  return (
    <div className="sp-page">
      {dialog}
      <PageHead kicker={t('sp2.mon.kicker')} title={t('inc.title')} sub={t('ops.inc.sub')} actions={<Link to="/monitor" className="sp-btn">← {t('nav.monitor')}</Link>} />
      {inc.err && <Empty>{inc.err}</Empty>}
      <SpPanel title={t('inc.state')} className={active ? 'sp-panel--alert' : ''}>
        {active ? (
          <div className="sp-form">
            <Tip text={t('ops.inc.active_h')}><button type="button" className="sp-btn sp-btn--danger" onClick={() => inc.setSel(active.id)}>● {active.title}</button></Tip>
            <span className="sp-dim">{t('inc.since')} {fmtDateTime(active.started_at)} · {dur(active.started_at)} · {t('inc.frozen')}</span>
            {canAct && <>
              <label>{t('inc.summary')}<HelpQ text={t('h.incident.summary')} /><input value={summary} onChange={(e) => setSummary(e.target.value)} placeholder={t('inc.summary_ph')} /></label>
              <button type="button" className="sp-btn sp-btn--danger" onClick={async () => { inc.setSel(active.id); if (await ask(t('inc.end_confirm'))) { await inc.end(summary); setSummary('') } }}>{t('inc.end')}</button></>}
          </div>
        ) : canAct ? (
          <div className="sp-form">
            <label>{t('ops.inc.what')}<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t('inc.title_ph')} /></label>
            <label>{t('inc.lookback')}<HelpQ text={t('h.incident.lookback')} /><select value={look} onChange={(e) => setLook(+e.target.value)}>{[0, 30, 60, 180, 720, 1440].map((m) => <option key={m} value={m}>{t('inc.min', { n: m })}</option>)}</select></label>
            <button type="button" className="sp-btn sp-btn--danger" onClick={() => void inc.start(title, look).then(() => setTitle(''))}>⚠ {t('inc.start')}</button>
          </div>
        ) : <span className="sp-dim">{t('inc.none')}</span>}
        <p className="sp-dim">{t('inc.explain')}</p>
      </SpPanel>
      <div className="sp-kpis sp-kpis--4">
        <Kpi label={t('ops.inc.k_total')} value={list.length} hint={t('ops.inc.k_total_h')} onClick={list.length ? () => flashTo('sp-inc-history', { behavior: 'smooth' }) : undefined} />
        <Kpi label={t('ops.inc.k_open')} value={list.filter((x) => !x.ended_at).length} color="var(--status-danger)" hint={t('ops.inc.k_open_h')} onClick={active ? () => inc.setSel(active.id) : undefined} />
        <Kpi label={t('ops.inc.k_window')} value={cur ? dur(cur.window_from, cur.ended_at) : '—'} color="var(--status-info)" hint={t('ops.inc.k_window_h')} />
        <Kpi label={t('ops.inc.k_notes')} value={cur ? notes.filter((n) => n.kind === 'note').length : '—'} color="var(--cat-3)" hint={t('ops.inc.k_notes_h')} />
      </div>
      <div className="sp-cols">
        <SpPanel title={t('inc.history')} hint={t('ops.inc.hist_h')} className="sp-c4" id="sp-inc-history">
          {!list.length ? <Empty>{inc.loaded ? t('inc.empty') : '…'}</Empty> : (
            <ul className="sp-incl">{list.map((i) => <li key={i.id}><button type="button" className={`sp-btn${i.id === inc.sel ? ' on' : ''}`} onClick={() => inc.setSel(i.id)}>{!i.ended_at && '● '}{i.title}<span className="sp-dim">{fmtDateTime(i.started_at)} · {dur(i.started_at, i.ended_at)}</span></button></li>)}</ul>)}
        </SpPanel>
        <SpPanel title={cur ? cur.title : t('inc.notebook')} hint={t('h.incident.notebook')} sub={cur && `${t('inc.window')}: ${fmtDateTime(cur.window_from)} → ${cur.ended_at ? fmtDateTime(cur.ended_at) : t('inc.now')}`} className="sp-c8"
          actions={cur && <><button type="button" className="sp-btn sp-btn--sm" onClick={() => void inc.pack('json')}>⬇ JSON</button><button type="button" className="sp-btn sp-btn--sm" onClick={() => void inc.pack('txt')}>⬇ {t('ops.inc.text')}</button></>}>
          {!cur ? <Empty>{t('inc.empty')}</Empty> : (
            <>
              <p className="sp-dim">{t('ops.inc.pack_h')}</p>
              <VizSwitch id="sp-inc-notes" defaultView="line" views={[
                { id: 'line', label: t('ops.viz.timeline'), render: () => !notes.length ? <Empty>{t('ops.inc.no_notes')}</Empty> : <ol className="sp-tl2">{notes.map((n) => <li key={n.id} className={n.kind !== 'note' ? 'res' : ''}><div className="sp-tl2__h"><b>{fmtDateTime(n.ts)}</b><span className="sp-dim">{n.author ?? '—'}</span></div><span>{n.kind !== 'note' ? <i>{n.text}</i> : n.text}</span></li>)}</ol> },
                { id: 'table', label: t('sp.viz.table'), render: () => <table className="sp-table"><thead><tr><th>{t('noc.time')}</th><th>{t('ops.inc.author')}</th><th>{t('ops.inc.note')}</th></tr></thead><tbody>{notes.map((n) => <tr key={n.id}><td>{fmtDateTime(n.ts)}</td><td>{n.author ?? '—'}</td><td>{n.text}</td></tr>)}</tbody></table> },
              ]} />
              {canAct && !cur.ended_at && (
                <div className="sp-form" style={{ marginTop: 12 }}>
                  <label style={{ flex: 1 }}>{t('inc.note_ph')}<input value={note} onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && note.trim()) { void inc.addNote(note); setNote('') } }} /></label>
                  <button type="button" className="sp-btn sp-btn--go" disabled={!note.trim()} onClick={() => { void inc.addNote(note); setNote('') }}>{t('inc.add_note')}</button>
                </div>)}
              {cur.summary && <p><b>{t('inc.summary')}:</b> {cur.summary}</p>}
            </>)}
        </SpPanel>
      </div>
    </div>
  )
}

/* ---------- Аномалия ---------- */
export function SpAnomaly({ me, params }: PageProps) {
  useLang()
  const nodeText = useNodeText()
  const { a, err, act } = useAnomalyOne(params.id)
  const canAct = can(me.perms, 'dashboard', 'operate')
  const cp = a?.culprit, cpPath = culpritPath(cp ?? null)
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp2.mon.kicker')} title={t('anom.title', { id: params.id })} sub={a ? kindName(a.kind) : undefined} actions={<Link to="/monitor" className="sp-btn">← {t('nav.monitor')}</Link>} />
      {err && <Empty>{err} · <Link to="/dashboard" className="sp-link">{t('nav.dashboard')}</Link></Empty>}
      {!a && !err && <Empty>…</Empty>}
      {a && (
        <>
          <SpPanel title={cleanWhy(nodeText(a.explain))} hint={t('ops.an.why_h')} sub={<Pill tone={a.status === 'open' ? 'warn' : 'ok'}>{t(`anom.s.${a.status}`)}</Pill>}>
            {cp && cpPath && <p>{t('anom.culprit')}<HelpQ text={t('h.anomaly.culprit')} />: {cp.type === 'port' ? <Link to={cpPath}>{t('att.port_n', { n: cp.id })}</Link> : <EntityChip kind={cp.type} id={cp.id} name={cp.name ?? undefined} />}</p>}
            <div className="sp-chips">
              <CopyLink path={`/anomalies/${a.id}`} className="sp-btn" />
              {canAct && <Link to={`/automation/n8n?kind=${encodeURIComponent(`anomaly.${a.kind}`)}&anomaly=${a.id}`} className="sp-btn">⚙ {t('n8t.anomaly_btn')}</Link>}
              <Link to={`/stage?incident=${a.id}`} className="sp-btn">▶ {t('stage.replay_inc')}</Link>
                {canAct && a.status === 'open' && <button type="button" className="sp-btn sp-btn--go" onClick={() => void act('ack')}>✓ {t('anom.ack')}</button>}
              {canAct && a.status !== 'resolved' && <button type="button" className="sp-btn" onClick={() => void act('resolve')}>{t('anom.resolve')}</button>}
            </div>
          </SpPanel>
          <div className="sp-kpis sp-kpis--4">
            <Kpi label={t('ops.an.score')} value={num(Math.round(a.score))} color="var(--status-danger)" hint={t('ops.an.score_h')} />
            <Kpi label={t('anom.occ')} value={a.occurrences} color="var(--cat-3)" hint={t('ops.an.occ_h')} onClick={cpPath ? () => navigate(cpPath) : undefined} />
            <Kpi label={t('anom.first')} value={ago(a.first_ts)} color="var(--status-info)" note={fmtDateTime(a.first_ts)} hint={t('ops.an.first_h')} onClick={() => navigate(`/packets?${cp?.type === 'gateway' ? 'node' : 'from'}=${encodeURIComponent(a.subject)}`)} />
            <Kpi label={t('anom.last')} value={ago(a.last_ts)} color="var(--cat-4)" note={a.ack_by ? `${t('anom.ack_by')}: ${a.ack_by}` : fmtDateTime(a.last_ts)} hint={t('ops.an.last_h')} />
          </div>
          <SpPanel title={t('ops.an.details')} hint={t('h.anomaly.details')}>
            <VizSwitch id="sp-anom-details" defaultView="rows" views={[
              { id: 'rows', label: t('ops.viz.rows'), render: () => <table className="sp-table"><tbody>{Object.entries(a.details).map(([k, v]) => <tr key={k}><td className="sp-dim">{k}</td><td className="mono">{nodeText(typeof v === 'object' ? JSON.stringify(v) : String(v))}</td></tr>)}{!Object.keys(a.details).length && <tr><td className="sp-dim">{t('ops.an.no_details')}</td></tr>}</tbody></table> },
              { id: 'json', label: 'JSON', render: () => <pre className="mono sp-pre">{nodeText(JSON.stringify(a.details, null, 2))}</pre> },
            ]} />
          </SpPanel>
          {a.kind === 'misconfig_gw' && <SpPanel title={t('ops.an.owner')}><div className="sp-skin"><OwnerReport id={a.id} /></div></SpPanel>}
        </>)}
    </div>
  )
}

/* ---------- n8n ---------- */
export function SpN8n({ me }: PageProps) {
  useLang()
  const st = useLive<N8nStatus>('/v1/integrations/n8n/status', { interval: 10_000 })
  const isAdmin = can(me.perms, 'automation', 'configure'), acc = can(me.perms, 'accounts', 'configure'), s = st.data
  const label = !s ? '…' : s.state === 'ok' ? `${t('ops.n8n.running')}${s.version ? ` · v${s.version}` : ''}` : s.state === 'unreachable' ? t('ops.n8n.unreachable') : t('ops.n8n.stopped')
  return (
    <div className="sp-page">
      <PageHead kicker={t('nav.group.automation')} title={t('ops.n8n.title')} sub={t('ops.n8n.sub')} actions={<Link to="/automation" className="sp-btn">← {t('nav.automation')}</Link>} />
      {st.error && <Empty>{String(st.error)}</Empty>}
      <SpPanel title={t('ops.n8n.state')} hint={t('ops.n8n.state_h')}>
        <div className="sp-form"><Pill tone={s?.state === 'ok' ? 'ok' : s?.state === 'unreachable' ? 'bad' : ''}>{label}</Pill>
          {s?.state === 'ok' && <a className="sp-btn sp-btn--go" href={s.url} target="_blank" rel="noopener noreferrer">{t('ops.n8n.open')} ↗</a>}</div>
        {s && s.state !== 'ok' && <p>{t('ops.n8n.howto')} <code>meshgate.cmd</code> → <b>16</b>, {t('ops.n8n.or')} <code>docker compose --profile n8n up -d n8n</code>. {t('ops.n8n.first')}</p>}
      </SpPanel>
      <div className="sp-cols">
        <SpPanel title={t('ops.n8n.link')} sub={t('ops.n8n.link_sub')} className="sp-c6"><N8nConnect acc={acc} /></SpPanel>
        <SpPanel title={<>{t('n8t.title')}<HelpQ text={t('h.n8n.templates')} /></>} sub={t('n8t.sub')} className="sp-c6">
          {can(me.perms, 'automation', 'operate') ? <div className="sp-skin"><N8nTemplates /></div> : <Empty>{t('n8t.operator_only')}</Empty>}
        </SpPanel>
      </div>
      <SpPanel title={t('ihx.clean')} sub={t('ihx.clean.d')}><CleanStreamPanel canAct={can(me.perms, 'integrations', 'configure')} canCred={acc} /></SpPanel>
      {isAdmin && <SpPanel title={t('srv.n8_title')} sub={t('srv.n8_sub')}><N8nSettings /></SpPanel>}
    </div>
  )
}

/* ---------- Grafana ---------- */
export function SpGrafana(_p: PageProps) {
  useLang()
  const st = useLive<GrafanaStatus>('/v1/integrations/grafana/status', { interval: 10_000 })
  const s = st.data
  const label = !s ? '…' : s.state === 'ok' ? `${t('grafana.running')}${s.version ? ` · v${s.version}` : ''}` : t('grafana.stopped')
  return (
    <div className="sp-page">
      <PageHead kicker={t('nav.group.automation')} title={t('grafana.title')} sub={t('grafana.sub')} actions={<Link to="/automation" className="sp-btn">← {t('nav.automation')}</Link>} />
      {st.error && <Empty>{String(st.error)}</Empty>}
      <SpPanel title={t('grafana.state')} hint={t('ops.gf.state_h')}>
        <div className="sp-form"><Pill tone={s?.state === 'ok' ? 'ok' : ''}>{label}</Pill>
          {s?.state === 'ok' && <a className="sp-btn sp-btn--go" href={s.url} target="_blank" rel="noopener noreferrer">{t('grafana.open')} ↗</a>}</div>
        {s?.state === 'ok' ? <p>{t('grafana.login')}</p> : s && <p>{t('grafana.howto')} <code>meshgate.cmd</code> → <b>20</b> ({t('grafana.menu')}), {t('grafana.or')} <code>docker compose --profile grafana up -d prometheus grafana</code>. {t('grafana.after')}</p>}
      </SpPanel>
      <SpPanel title={t('ihx.clean')}><p>{t('ihx.clean.gf')}</p></SpPanel>
    </div>
  )
}
