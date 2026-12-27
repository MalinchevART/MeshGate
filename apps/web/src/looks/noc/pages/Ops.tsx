/* Оперативни екрани на NOC: Инцидент · Аномалия · n8n · Grafana. Малък шрифт, водещ показател, всяко число — подсказка и действие.
 * Логиката е в _shared/ops/incident.ts (общa с Метро); тук е само разметката в стила на облика. */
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
import { Card, Kpi, PageTitle } from '../kit'
import { HelpQ } from '../../_shared/help'
import { ago, num } from '../viz'
import { flashTo } from '../../../core/flash'

const dur = (from: string, to?: string | null): string => {
  const m = Math.max(0, Math.round(((to ? Date.parse(to) : Date.now()) - Date.parse(from)) / 60000))
  return m < 90 ? t('ops.inc.min', { n: m }) : m < 2880 ? t('ops.inc.hours', { n: Math.round(m / 60) }) : t('ops.inc.days', { n: Math.round(m / 1440) })
}

/* ---------- Инцидент ---------- */
export function NocIncident({ me }: PageProps) {
  useLang()
  const inc = useIncident()
  const { ask, dialog } = useConfirm()
  const canAct = can(me.perms, 'dashboard', 'operate')
  const [title, setTitle] = useState(''), [look, setLook] = useState(60), [note, setNote] = useState(''), [summary, setSummary] = useState('')
  const { cur, active, list, notes } = inc
  const noteCount = notes.filter((n) => n.kind === 'note').length
  return (
    <div className="mon">
      {dialog}
      <PageTitle title={t('inc.title')} sub={t('ops.inc.sub')} />
      {inc.err && <div className="noc-empty" role="alert" style={{ color: 'var(--status-danger)' }}>{inc.err}</div>}
      <section className={`noc-card mon-lead mon-lead--text${active ? ' mon-lead--alert' : ''}`}>
        <div className="mon-lead__n">
          <span className="mon-lead__l">{t('inc.state')}</span>
          {active ? (
            <>
              <Tip text={t('ops.inc.active_h')} more="/incident"><button type="button" className="mon-verdict" onClick={() => inc.setSel(active.id)}>● {active.title}</button></Tip>
              <span className="noc-dim">{t('inc.since')} {fmtDateTime(active.started_at)} · {dur(active.started_at)}</span>
              <span className="noc-dim">{t('inc.frozen')}</span>
            </>
          ) : <span className="mon-verdict go">{t('inc.none')}</span>}
        </div>
        <div className="mon-lead__c">
          {!active && canAct && (
            <div className="noc-form">
              <label>{t('ops.inc.what')}<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t('inc.title_ph')} /></label>
              <label>{t('inc.lookback')}<HelpQ text={t('h.incident.lookback')} /><span className="noc-seg" role="group">{[0, 30, 60, 180, 720, 1440].map((m) => <button key={m} type="button" className={look === m ? 'on' : ''} onClick={() => setLook(m)}>{m === 0 ? t('ops.inc.none_back') : m >= 60 ? `${m / 60} ${t('noc.h')}` : `${m} ${t('ops.inc.m')}`}</button>)}</span></label>
              <button type="button" className="noc-act noc-act--danger" onClick={() => void inc.start(title, look).then(() => setTitle(''))}>⚠ {t('inc.start')}</button>
            </div>)}
          {active && canAct && (
            <div className="noc-form">
              <label>{t('inc.summary')}<HelpQ text={t('h.incident.summary')} /><input value={summary} onChange={(e) => setSummary(e.target.value)} placeholder={t('inc.summary_ph')} /></label>
              <button type="button" className="noc-act noc-act--danger" onClick={async () => { inc.setSel(active.id); if (await ask(t('inc.end_confirm'))) { await inc.end(summary); setSummary('') } }}>{t('inc.end')}</button>
            </div>)}
          <p className="noc-dim">{t('inc.explain')}</p>
        </div>
      </section>
      <div className="noc-kpis noc-kpis--4 mon-kpis">
        <Kpi label={t('ops.inc.k_total')} value={list.length} hint={t('ops.inc.k_total_h')} onClick={list.length ? () => flashTo('inc-history', { behavior: 'smooth' }) : undefined} />
        <Kpi label={t('ops.inc.k_open')} value={list.filter((x) => !x.ended_at).length} color="var(--status-danger)" hint={t('ops.inc.k_open_h')} onClick={active ? () => inc.setSel(active.id) : undefined} />
        <Kpi label={t('ops.inc.k_window')} value={cur ? dur(cur.window_from, cur.ended_at) : '—'} color="var(--status-info)" hint={t('ops.inc.k_window_h')} />
        <Kpi label={t('ops.inc.k_notes')} value={cur ? noteCount : '—'} color="var(--cat-3)" hint={t('ops.inc.k_notes_h')} />
      </div>
      <div className="noc-grid noc-g12">
        <Card title={t('inc.history')} id="inc-history" hint={t('ops.inc.hist_h')}>
          {!list.length ? <div className="noc-empty">{inc.loaded ? t('inc.empty') : '…'}</div> : (
            <ul className="mon-list">{list.map((i) => <li key={i.id}><button type="button" className={i.id === inc.sel ? 'on' : ''} onClick={() => inc.setSel(i.id)}>{!i.ended_at && <span style={{ color: 'var(--status-danger)' }}>● </span>}{i.title}<span className="noc-dim">{fmtDateTime(i.started_at)} · {dur(i.started_at, i.ended_at)}</span></button></li>)}</ul>)}
        </Card>
        <Card title={cur ? cur.title : t('inc.notebook')} hint={t('h.incident.notebook')} sub={cur && `${t('inc.window')}: ${fmtDateTime(cur.window_from)} → ${cur.ended_at ? fmtDateTime(cur.ended_at) : t('inc.now')}`}
          actions={cur && <><button type="button" className="noc-act" onClick={() => void inc.pack('json')}>⬇ JSON</button><button type="button" className="noc-act" onClick={() => void inc.pack('txt')}>⬇ {t('ops.inc.text')}</button></>}>
          {!cur ? <div className="noc-empty">{t('inc.empty')}</div> : (
            <>
              <p className="noc-dim">{t('ops.inc.pack_h')}</p>
              <VizSwitch id="noc-inc-notes" defaultView="timeline" views={[
                { id: 'timeline', label: t('ops.viz.timeline'), render: () => !notes.length ? <div className="noc-empty">{t('ops.inc.no_notes')}</div> : <ol className="mon-tl">{notes.map((n) => <li key={n.id} className={n.kind !== 'note' ? 'sys' : ''}><time>{fmtDateTime(n.ts)}</time><span className="noc-dim">{n.author ?? '—'}</span><p>{n.kind !== 'note' ? <i>{n.text}</i> : n.text}</p></li>)}</ol> },
                { id: 'table', label: t('noc.viz.table'), render: () => <table className="noc-table"><thead><tr><th>{t('noc.time')}</th><th>{t('ops.inc.author')}</th><th>{t('ops.inc.note')}</th></tr></thead><tbody>{notes.map((n) => <tr key={n.id}><td>{fmtDateTime(n.ts)}</td><td>{n.author ?? '—'}</td><td>{n.text}</td></tr>)}</tbody></table> },
              ]} />
              {canAct && !cur.ended_at && (
                <div className="noc-form" style={{ marginTop: 10 }}>
                  <label style={{ flex: 1 }}>{t('inc.note_ph')}<input value={note} onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && note.trim()) { void inc.addNote(note); setNote('') } }} /></label>
                  <button type="button" className="noc-act noc-act--primary" disabled={!note.trim()} onClick={() => { void inc.addNote(note); setNote('') }}>{t('inc.add_note')}</button>
                </div>)}
              {cur.summary && <p><b>{t('inc.summary')}:</b> {cur.summary}</p>}
            </>)}
        </Card>
      </div>
    </div>
  )
}

/* ---------- Аномалия ---------- */
export function NocAnomaly({ me, params }: PageProps) {
  useLang()
  const nodeText = useNodeText()
  const { a, err, act } = useAnomalyOne(params.id)
  const canAct = can(me.perms, 'dashboard', 'operate')
  const cp = a?.culprit, cpPath = culpritPath(cp ?? null)
  const tone = a ? (a.status === 'open' ? 'var(--status-warning)' : 'var(--status-success)') : 'var(--text-muted)'
  return (
    <div className="mon">
      <PageTitle title={t('anom.title', { id: params.id })} sub={a ? kindName(a.kind) : undefined} actions={<Link to="/monitor" className="noc-act">← {t('nav.monitor')}</Link>} />
      {err && <div className="noc-empty" role="alert">{err} · <Link to="/dashboard">{t('nav.dashboard')}</Link></div>}
      {!a && !err && <div className="noc-empty">…</div>}
      {a && (
        <>
          <section className="noc-card mon-lead mon-lead--text">
            <div className="mon-lead__n">
              <span className="mon-lead__l">{kindName(a.kind)} · <span style={{ color: tone }}>{t(`anom.s.${a.status}`)}</span></span>
              <Tip text={t('ops.an.why_h')}><span tabIndex={0} className="mon-verdict">{cleanWhy(nodeText(a.explain))}</span></Tip>
              {cp && cpPath && <span className="noc-dim">{t('anom.culprit')}<HelpQ text={t('h.anomaly.culprit')} />: {cp.type === 'port' ? <Link to={cpPath}>{t('att.port_n', { n: cp.id })}</Link> : <EntityChip kind={cp.type} id={cp.id} name={cp.name ?? undefined} />}</span>}
            </div>
            <div className="mon-lead__c">
              <div className="noc-kpis noc-kpis--4 mon-kpis">
                <Kpi label={t('ops.an.score')} value={num(Math.round(a.score))} color="var(--status-danger)" hint={t('ops.an.score_h')} />
                <Kpi label={t('anom.occ')} value={a.occurrences} color="var(--cat-3)" hint={t('ops.an.occ_h')} onClick={cpPath ? () => navigate(cpPath) : undefined} />
                <Kpi label={t('anom.first')} value={ago(a.first_ts)} color="var(--status-info)" note={fmtDateTime(a.first_ts)} hint={t('ops.an.first_h')} onClick={() => navigate(`/packets?${cp?.type === 'gateway' ? 'node' : 'from'}=${encodeURIComponent(a.subject)}`)} />
                <Kpi label={t('anom.last')} value={ago(a.last_ts)} color="var(--cat-4)" note={a.ack_by ? `${t('anom.ack_by')}: ${a.ack_by}` : fmtDateTime(a.last_ts)} hint={t('ops.an.last_h')} />
              </div>
              <div className="mon-actions">
                <CopyLink path={`/anomalies/${a.id}`} className="noc-act" />
                {canAct && <Link to={`/automation/n8n?kind=${encodeURIComponent(`anomaly.${a.kind}`)}&anomaly=${a.id}`} className="noc-act">⚙ {t('n8t.anomaly_btn')}</Link>}
                <Link to={`/stage?incident=${a.id}`} className="noc-act">▶ {t('stage.replay_inc')}</Link>
                {canAct && a.status === 'open' && <button type="button" className="noc-act noc-act--primary" onClick={() => void act('ack')}>✓ {t('anom.ack')}</button>}
                {canAct && a.status !== 'resolved' && <button type="button" className="noc-act" onClick={() => void act('resolve')}>{t('anom.resolve')}</button>}
              </div>
            </div>
          </section>
          <Card title={t('ops.an.details')} hint={t('h.anomaly.details')}>
            <VizSwitch id="noc-anom-details" defaultView="rows" views={[
              { id: 'rows', label: t('ops.viz.rows'), render: () => <table className="noc-table"><tbody>{Object.entries(a.details).map(([k, v]) => <tr key={k}><td className="noc-dim">{k}</td><td className="noc-mono">{nodeText(typeof v === 'object' ? JSON.stringify(v) : String(v))}</td></tr>)}{!Object.keys(a.details).length && <tr><td className="noc-dim">{t('ops.an.no_details')}</td></tr>}</tbody></table> },
              { id: 'json', label: 'JSON', render: () => <pre className="noc-pre">{nodeText(JSON.stringify(a.details, null, 2))}</pre> },
            ]} />
          </Card>
          {a.kind === 'misconfig_gw' && <Card title={t('ops.an.owner')}><div className="ops-skin"><OwnerReport id={a.id} /></div></Card>}
        </>)}
    </div>
  )
}

/* ---------- n8n ---------- */
export function NocN8n({ me }: PageProps) {
  useLang()
  const st = useLive<N8nStatus>('/v1/integrations/n8n/status', { interval: 10_000 })
  const isAdmin = can(me.perms, 'automation', 'configure'), acc = can(me.perms, 'accounts', 'configure'), s = st.data
  const label = !s ? '…' : s.state === 'ok' ? `${t('ops.n8n.running')}${s.version ? ` · v${s.version}` : ''}` : s.state === 'unreachable' ? t('ops.n8n.unreachable') : t('ops.n8n.stopped')
  const col = !s ? 'var(--text-muted)' : s.state === 'ok' ? 'var(--status-success)' : s.state === 'unreachable' ? 'var(--status-danger)' : 'var(--text-muted)'
  return (
    <div className="mon">
      <PageTitle title={t('ops.n8n.title')} sub={t('ops.n8n.sub')} actions={<Link to="/automation" className="noc-act">← {t('nav.automation')}</Link>} />
      {st.error && <div className="noc-empty" role="alert" style={{ color: 'var(--status-danger)' }}>{String(st.error)}</div>}
      <section className="noc-card mon-lead mon-lead--text">
        <div className="mon-lead__n"><span className="mon-lead__l">{t('ops.n8n.state')}</span><Tip text={t('ops.n8n.state_h')}><span tabIndex={0} className="mon-verdict" style={{ borderLeftColor: col }}>{label}</span></Tip></div>
        <div className="mon-lead__c">
          {s?.state === 'ok' ? <a className="noc-act noc-act--primary" href={s.url} target="_blank" rel="noopener noreferrer">{t('ops.n8n.open')} ↗</a>
            : s && <p>{t('ops.n8n.howto')} <code>meshgate.cmd</code> → <b>16</b>, {t('ops.n8n.or')} <code>docker compose --profile n8n up -d n8n</code>. {t('ops.n8n.first')}</p>}
        </div>
      </section>
      <div className="noc-grid noc-g2">
        <Card title={t('ops.n8n.link')} sub={t('ops.n8n.link_sub')}><N8nConnect acc={acc} /></Card>
        <Card title={t('n8t.title')} sub={t('n8t.sub')} hint={t('h.n8n.templates')}>
          {can(me.perms, 'automation', 'operate') ? <div className="ops-skin"><N8nTemplates /></div> : <div className="noc-empty">{t('n8t.operator_only')}</div>}
        </Card>
      </div>
      <Card title={t('ihx.clean')} sub={t('ihx.clean.d')}><CleanStreamPanel canAct={can(me.perms, 'integrations', 'configure')} canCred={acc} /></Card>
      {isAdmin && <Card title={t('srv.n8_title')} sub={t('srv.n8_sub')}><N8nSettings /></Card>}
    </div>
  )
}

/* ---------- Grafana ---------- */
export function NocGrafana(_p: PageProps) {
  useLang()
  const st = useLive<GrafanaStatus>('/v1/integrations/grafana/status', { interval: 10_000 })
  const s = st.data
  const label = !s ? '…' : s.state === 'ok' ? `${t('grafana.running')}${s.version ? ` · v${s.version}` : ''}` : t('grafana.stopped')
  return (
    <div className="mon">
      <PageTitle title={t('grafana.title')} sub={t('grafana.sub')} actions={<Link to="/automation" className="noc-act">← {t('nav.automation')}</Link>} />
      {st.error && <div className="noc-empty" role="alert" style={{ color: 'var(--status-danger)' }}>{String(st.error)}</div>}
      <section className="noc-card mon-lead mon-lead--text">
        <div className="mon-lead__n"><span className="mon-lead__l">{t('grafana.state')}</span><Tip text={t('ops.gf.state_h')}><span tabIndex={0} className="mon-verdict" style={{ borderLeftColor: s?.state === 'ok' ? 'var(--status-success)' : 'var(--text-muted)' }}>{label}</span></Tip></div>
        <div className="mon-lead__c">
          {s?.state === 'ok' ? <><a className="noc-act noc-act--primary" href={s.url} target="_blank" rel="noopener noreferrer">{t('grafana.open')} ↗</a><p>{t('grafana.login')}</p></>
            : s && <p>{t('grafana.howto')} <code>meshgate.cmd</code> → <b>20</b> ({t('grafana.menu')}), {t('grafana.or')} <code>docker compose --profile grafana up -d prometheus grafana</code>. {t('grafana.after')}</p>}
        </div>
      </section>
      <Card title={t('ihx.clean')}><p>{t('ihx.clean.gf')}</p></Card>
    </div>
  )
}
