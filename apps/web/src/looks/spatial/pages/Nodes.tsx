/* Възли: списък (таблица / визитки) с отделен блок „непознати“; профил = планер на маршрути („по кой път го чуваме“) + „ако затворим линия“ + паспорт с доверие. */
import HistoryPanel from '../../../components/History'
import { label } from '../../../core/label'
import { airCards } from '../../_shared/air'
import { DeliveryChip, DeliveryPanel, useDeliveryMap } from '../../_shared/measure'
import { can } from '../../../core/perms'
import { useMemo, useState } from 'react'
import { CopyLink } from '../../../components/CopyLink'
import { EntityChip, Glyph, Tip, VizSwitch, NodeLabelText, NodeIdentity } from '../../../components/kit'
import { FilterButton } from '../../../components/FilterModal'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { DIRECT } from '../data'
import PacketRun from '../PacketRun'
import { Empty, Kpi, PageHead, Pill, SpPanel, ago, lineColor, num, pct } from '../kit'
import { peekLabel, peekText } from '../../../names'
import FleetPanel from '../../../components/FleetPanel'
import { api } from '../../../api'
import { inGroup, snrTone, snrVar } from '../../../core/mon'
import type { MonNode } from '../../../core/mon'
import { useDo } from '../../_shared/admin/common'
import { GroupPick, SnrBar, SnrLegend, Star, Who, behindTxt, useGroup, useNetwork } from '../../_shared/mon/common'
import '../../_shared/net/net.css'
import NodeActions from '../../_shared/nodes/NodeActions'
import { HelpQ } from '../../_shared/help'

const PAGE = 30
const toneOf = (n: MonNode) => (n.state === 'online' ? 'online' : n.state === 'idle' ? 'idle' : 'offline')
/** Пътят на възела като къс маршрут: гейтът, през който идва най-често, и сигналът му. */
function Way({ n, by }: { n: MonNode; by: Map<string, MonNode> }) {
  const v = n.via?.[0]
  if (!v) return <span className="sp-dim">{n.g ? t('mo.is_gw') : '—'}</span>
  return <><i className="sp-pdot" style={{ background: snrVar(snrTone(v.snr)) }} /> {by.get(v.gw)?.name ?? v.gw} <SnrBar v={v.snr} />{n.gws > 1 && <span className="sp-dim"> ⇄ {n.gws}</span>}</>
}

/** Възли в Метро: непознатите са „мъгла“ най-горе, после таблица или визитки. Данните са същите като в NOC. */
export function SpNodes({ me, query }: PageProps) {
  useLang()
  const { net, by, refresh } = useNetwork()
  const G = useGroup(), run = useDo()
  const dlv = useDeliveryMap('24h')
  const [q, setQ] = useState(query.get('q') ?? ''), [f, setF] = useState<'all' | 'online' | 'idle' | 'offline' | 'unknown'>('all'), [n, setN] = useState(PAGE), [gw, setGw] = useState(query.get('gw') ?? '')
  const all = net?.nodes ?? [], op = can(me.perms, 'nodes', 'operate')
  const rows = useMemo(() => { const s = q.trim().toLowerCase(); return all.filter((d) => (f === 'all' || (f === 'unknown' ? !d.named : d.state === f)) && inGroup(d, G.g, G.picked, by) && (!gw || d.id === gw || (d.via ?? []).some((v) => v.gw === gw)) && (!s || `${d.name} ${d.short ?? ''} ${d.id} ${d.ch ?? ''} ${d.hw ?? ''}`.toLowerCase().includes(s))).sort((a, b) => (b.last ?? '').localeCompare(a.last ?? '')) }, [all, by, q, f, gw, G.g, G.picked])
  const vis = rows.slice(0, n), cnt = (k: MonNode['state']) => all.filter((d) => d.state === k).length
  const fog = all.filter((d) => !d.named && d.n24 > 0).sort((a, b) => b.n24 - a.n24), gws = all.filter((d) => d.g && d.g.behind > 0).sort((a, b) => a.name.localeCompare(b.name))
  const more = rows.length - vis.length
  const moreBtn = more > 0 && <p className="sp-morebar"><button type="button" className="sp-btn" onClick={() => setN((x) => x + PAGE)}>{t('sp.gw.show_more', { n: Math.min(PAGE, more), m: more })}</button></p>
  const mute = async (d: MonNode) => { if (await run(() => api(`/v1/devices/${d.uuid}/${d.muted ? 'unmute' : 'mute'}`, { method: 'POST' }), t(d.muted ? 'nact.unmuted' : 'nact.muted', { n: d.name }))) void refresh() }
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp.nodes.kicker')} title={t('nav.nodes')} sub={t('sp.nodes.sub')} />
      <div className="sp-kpis sp-kpis--5">
        <Kpi label={t('sp.nodes.total')} value={all.length} onClick={() => setF('all')} active={f === 'all'} hint={t('h.nodes.total')} />
        {(['online', 'idle', 'offline'] as const).map((k) => <Kpi key={k} label={t(`mo.st.${k}`)} value={cnt(k)} color={k === 'online' ? 'var(--status-success)' : k === 'idle' ? 'var(--status-warning)' : 'var(--text-muted)'} onClick={() => setF(f === k ? 'all' : k)} active={f === k} hint={t('mo.c.state_h')} />)}
        <Kpi label={t('sp.nodes.unknown')} value={all.filter((d) => !d.named).length} color="var(--status-danger)" hint={t('sp.nodes.unknown_h')} onClick={() => setF(f === 'unknown' ? 'all' : 'unknown')} active={f === 'unknown'} />
      </div>
      {fog.length > 0 && (
        <SpPanel title={t('sp.nodes.unk_title')} sub={t('sp.nodes.unk_sub')} className="sp-panel--fog" hint={t('sp.nodes.unknown_h')}>
          <div className="sp-fog">{fog.slice(0, 8).map((u) => (
            <button key={u.id} type="button" className="sp-fogcard" onClick={() => navigate(`/nodes/${encodeURIComponent(u.id)}`)}><b className="sp-q2">?</b>{u.name}<small>{num(u.n24)} {t('noc.packets')} · {u.gws} {t('sp.metro.gws')}</small>{u.why && <small>{t(`mo.why.${u.why}`)}</small>}</button>))}</div>
        </SpPanel>)}
      <SpPanel title={t('sp.nodes.list')} sub={t('mo.nodes.n', { n: rows.length, m: all.length })} actions={<input className="sp-input" type="search" value={q} onChange={(e) => { setQ(e.target.value); setN(PAGE) }} placeholder={t('sp.nodes.search')} aria-label={t('sp.nodes.search')} />}>
        <div className="nt-row"><GroupPick {...G} net={net} /><label className="mo-sel">{t('mo.behind_gw')}<select value={gw} onChange={(e) => setGw(e.target.value)}><option value="">{t('mo.any_gw')}</option>{gws.map((x) => <option key={x.id} value={x.id}>{x.name} ({x.g!.behind})</option>)}</select></label></div>
        <SnrLegend />
        {rows.length === 0 ? <Empty>{net ? t('sp.none') : t('sp.time.loading')}</Empty> : (
          <VizSwitch id="sp-nodes" defaultView="table" views={[
            { id: 'table', label: t('sp.viz.table'), render: () => (
              <><div className="sp-scroll"><table className="sp-table"><thead><tr><th /><th>{t('sp.nodes.node')}</th><th>{t('sp.nodes.status')}<HelpQ text={t('mo.c.state_h')} /></th><th>{t('mo.c.via')}<HelpQ text={t('mo.c.via_h')} /></th><th>{t('mo.c.ch')}</th><th>{t('mo.c.batt')}</th><th className="r">{t('noc.packets')} 24 {t('noc.h')}</th><th className="r">{t('ms.delivery.col')}<HelpQ text={t('ms.delivery.tip')} /></th><th /></tr></thead>
                <tbody>{vis.map((d) => <tr key={d.id} className="sp-go" onClick={() => navigate(`/nodes/${encodeURIComponent(d.id)}`)}><td onClick={(e) => e.stopPropagation()}><Star n={d} can={op} onDone={refresh} /></td><td><Who n={d} id={d.id} link={false} />{d.g && <span className="sp-dim"> {behindTxt(d.g)}</span>}</td><td><Glyph id={toneOf(d)} /> {t(`mo.st.${d.state}`)} <span className="sp-dim">{ago(d.last)}</span>{d.muted && <Glyph id="muted" />}</td><td><Way n={d} by={by} /></td><td>{d.ch ? `#${d.ch}` : '—'}</td><td>{d.batt == null ? '—' : d.batt > 100 ? t('mo.power') : `${Math.round(d.batt)}%`}</td><td className="r">{num(d.g?.packets || d.n24)}</td><td className="r"><DeliveryChip item={dlv.get(d.id)} /></td>
                  <td onClick={(e) => e.stopPropagation()}>{op && d.uuid && <button type="button" className="sp-btn sp-btn--sm" onClick={() => void mute(d)}>{t(d.muted ? 'nact.unmute' : 'nact.mute')}</button>} <FilterButton context={{ from: d.id }} me={me} label="⛔" small /></td></tr>)}</tbody></table></div>{moreBtn}</>) },
            { id: 'cards', label: t('sp.viz.cards'), render: () => (
              <><div className="sp-ncards">{vis.map((d) => <button type="button" key={d.id} className={`sp-ncard sp-ncard--${toneOf(d)}`} onClick={() => navigate(`/nodes/${encodeURIComponent(d.id)}`)}><span className="sp-ncard__b">{d.short ?? '?'}</span><b>{d.name}</b><span className="sp-dim"><Glyph id={toneOf(d)} /> {ago(d.last)}</span><span><Way n={d} by={by} /></span></button>)}</div>{moreBtn}</>) },
          ]} />)}
      </SpPanel>
      <SpPanel title={t('fleet.title')} sub={t('fleet.sub')} hint={t('h.nodes.fleet')}><FleetPanel /></SpPanel>
    </div>)
}

type Path = { gateway_id: string; gateway_name: string; bridge_id: string | null; bridge: string; zone: string; packets: number; copies: number; hops: Record<string, number>; best_snr: number | null; median_snr: number | null; first_ts: string; last_ts: string; only_here: number; only_here_share: number }
type Paths = { node: string; hours: number; packets: number; paths: Path[] }
type Attr = { attr: string; value: any; source: string; confidence: number; seen_count: number; ts: string }
type Prof = { node: string; status: string; name: { title: string; badge: string; quality: string; long_name: string | null; short_name: string | null }; missing: string[]; attributes: Attr[]; names_history: { long_name: string; short_name: string; valid_from: string; source: string }[] }

function Conf({ v }: { v: number }) {
  const r = 11, c = 2 * Math.PI * r
  return <svg width="28" height="28" viewBox="0 0 28 28" aria-label={pct(v)}><circle cx="14" cy="14" r={r} fill="none" stroke="var(--border-default)" strokeWidth="4" /><circle cx="14" cy="14" r={r} fill="none" stroke={v > 0.75 ? 'var(--status-success)' : v > 0.45 ? 'var(--status-warning)' : 'var(--status-danger)'} strokeWidth="4" strokeDasharray={`${c * v} ${c}`} transform="rotate(-90 14 14)" /></svg>
}

export function SpNode({ me, params }: PageProps) {
  useLang()
  const id = params.id
  const eid = encodeURIComponent(id)
  const paths = useLive<Paths>(`/v1/nodes/${eid}/paths?hours=24`, { interval: 20_000 })
  const prof = useLive<Prof>(`/v1/nodes/${eid}/profile`, { interval: 30_000 })
  const [closed, setClosed] = useState<string[]>([])
  const [allR, setAllR] = useState(false)
  const ps = [...(paths.data?.paths ?? [])].sort((a, b) => b.copies - a.copies)
  const totalCopies = Math.max(1, ps.reduce((a, p) => a + p.copies, 0))
  const lines = [...new Map(ps.map((p) => [p.bridge_id ?? DIRECT, p.bridge_id ? p.bridge : t('sp.direct')])).entries()]
  const left = ps.filter((p) => !closed.includes(p.bridge_id ?? DIRECT))
  const leftCopies = left.reduce((a, p) => a + p.copies, 0)
  const nm = prof.data?.name
  const unknown = prof.data?.status === 'unknown'
  const best = ps[0]
  const hopOf = (p: Path) => { const e = Object.keys(p.hops).map(Number).filter(Number.isFinite); return e.length ? Math.min(...e) : null }
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp.node.kicker')} title={<>{unknown && <b className="sp-q2">?</b>} <NodeLabelText id={id} /></>}
        sub={<><NodeIdentity id={id} canEdit={can(me.perms, 'nodes', 'operate')} /> · {t(`sp.node.st_${prof.data?.status ?? 'unknown'}`)}{prof.data?.missing.length ? ` · ${t('sp.nodes.missing')}: ${prof.data.missing.map((m) => label('attr', m)).join(', ')}` : ''}</>}
        actions={<><CopyLink path={`/nodes/${encodeURIComponent(id)}`} className="sp-btn" /><NodeActions id={id} me={me} cls="sp-btn" label={`⛔ ${t('sp.filter')}`} /><button type="button" className="sp-btn" onClick={() => navigate(`/packets?from=${eid}`)}>{t('nav.packets')} →</button><button type="button" className="sp-btn" onClick={() => navigate('/nodes')}>← {t('nav.nodes')}</button></>} />
      <SpPanel id="node-history" title={t('hist.title')} sub={t('hist.sub')} hint={t('hist.hint')}><HistoryPanel scope={{ kind: 'node', id }} /></SpPanel>
      <SpPanel title={t('ms.delivery.title')} sub={t('ms.delivery.sub')}><DeliveryPanel id={id} /></SpPanel>
      {airCards(id).map((c) => <SpPanel key={c.key} id={`air-${c.key}`} title={c.title} sub={c.sub}>{c.body}</SpPanel>)}
      <SpPanel title={t('sp.node.planner')} sub={t('sp.node.planner_sub')} hint={t('sp.node.planner_h')}>
        {unknown && <div className="sp-verdict sp-verdict--bad">? {t('sp.node.unknown_banner')}</div>}
        {ps.length === 0 ? <Empty>{paths.data ? t('sp.node.no_paths') : t('sp.time.loading')}</Empty> : (
          <>
            <div className="sp-whatif"><span><b>{t('sp.node.whatif')}</b> {t('sp.node.whatif_d')}</span>
              {lines.map(([k, n]) => <button key={k} type="button" className={`sp-fchip${closed.includes(k) ? ' on' : ''}`} style={{ ['--c' as any]: lineColor(k) }} aria-pressed={closed.includes(k)} onClick={() => setClosed((c) => (c.includes(k) ? c.filter((x) => x !== k) : [...c, k]))}>{closed.includes(k) ? '⛔' : '●'} {n}</button>)}
              {closed.length > 0 && <span className={left.length ? 'warn' : 'danger'}><b>{left.length ? t('sp.node.whatif_left', { m: left.length, n: ps.length, p: pct(leftCopies / totalCopies) }) : t('sp.node.whatif_gone')}</b></span>}</div>
            <div className="sp-plans">
              {(allR ? ps : ps.slice(0, 6)).map((p, i) => {
                const k = p.bridge_id ?? DIRECT, col = lineColor(k), share = p.copies / totalCopies, off = closed.includes(k), hop = hopOf(p)
                return (
                  <article key={`${p.gateway_id}|${k}|${p.zone}`} className={`sp-plan${off ? ' off' : ''}${i === 0 ? ' best' : ''}`} style={{ ['--c' as any]: col }}>
                    <header><b>{t('sp.node.route', { n: i + 1 })}</b>{i === 0 && <Pill tone="ok">★ {t('sp.node.best')}</Pill>}{p.only_here_share > 0.5 && <Tip text={t('sp.node.only_h')}><span className="sp-ixmark" tabIndex={0}>◆ {t('sp.node.only')}</span></Tip>}<span className="sp-plan__share" tabIndex={0} title={t('sp.node.share_h')}>{pct(share)}</span></header>
                    <div className="sp-strip">
                      <span className="sp-strip__st">{nm?.badge ?? '?'}</span>
                      <span className="sp-strip__hops" title={t('sp.node.hops_h')}>{hop == null ? '—' : hop === 0 ? t('sp.node.direct_hop') : '▪'.repeat(Math.min(hop, 7))}</span>
                      <span className="sp-strip__bar" style={{ height: `${5 + share * 16}px` }} />
                      <EntityChip kind="gateway" id={p.gateway_id} name={p.gateway_name} />
                      <span className="sp-strip__bar" style={{ height: `${5 + share * 16}px` }} />
                      <span className="sp-strip__line" onClick={() => navigate(p.bridge_id ? `/bridges/${p.bridge_id}` : '/gateways?bridge=direct')}>{p.bridge_id ? p.bridge : t('sp.direct')}</span>
                      <span className="sp-strip__bar" style={{ height: `${5 + share * 16}px` }} />
                      <span className="sp-strip__mg">MeshGate</span>
                    </div>
                    <p className="sp-dim">{num(p.copies)} {t('sp.node.copies')} · {t('sp.node.snr')}: {p.best_snr != null ? `${p.best_snr} dB` : '—'} · {t('sp.node.last')}: {ago(p.last_ts)} · {t(`sp.zone.${p.zone === 'own' ? 'own' : 'external'}`)}</p>
                  </article>
                )
              })}
            </div>
            {ps.length > 6 && <p className="sp-morebar"><button type="button" className="sp-btn" onClick={() => setAllR(!allR)}>{allR ? t('sp2.node.less') : t('sp.more_n', { n: ps.length - 6 })}</button></p>}
            {best && <p className="sp-dim">{t('sp.node.best_why', { g: best.gateway_name || peekLabel(best.gateway_id).title, p: pct(best.copies / totalCopies) })}</p>}
          </>
        )}
      </SpPanel>
      {ps.length > 0 && (
        <SpPanel title={t('sp2.node.run')} sub={t('sp2.node.run_sub')} hint={t('sp2.node.run_h')}>
          <PacketRun origin={{ id, name: peekLabel(id).title }} ears={ps.filter((p) => !closed.includes(p.bridge_id ?? DIRECT)).slice(0, 10).map((p, i) => ({ gw: p.gateway_id, gwName: p.gateway_name || peekLabel(p.gateway_id).title, line: p.bridge_id ?? DIRECT, lineName: p.bridge_id ? (p.bridge || peekText(p.bridge_id)) : t('sp.direct'), delayMs: i * 140, copies: p.copies, hops: hopOf(p), snr: p.best_snr, weight: p.copies / totalCopies }))} />
        </SpPanel>
      )}
      <div className="sp-cols">
        <SpPanel title={t('sp.node.passport')} sub={t('sp.node.passport_sub')} className="sp-c7" hint={t('sp.node.passport_h')}>
          {!prof.data ? <p className="sp-dim">{t('sp.time.loading')}</p> : (
            <ul className="sp-attrs">{prof.data.attributes.filter((a, i, arr) => arr.findIndex((x) => x.attr === a.attr) === i).slice(0, 12).map((a) => (
              <li key={a.attr}><Conf v={a.confidence} /><b>{a.attr}</b><span className="mono sp-attrs__v">{typeof a.value === 'object' ? peekText(JSON.stringify(a.value)).slice(0, 70) : String(a.value)}</span><span className="sp-dim">{a.source} · ×{a.seen_count}</span></li>))}</ul>
          )}
        </SpPanel>
        <SpPanel title={t('sp.node.names')} sub={t('sp.node.names_sub')} className="sp-c5" hint={t('h.node.names')}>
          {(prof.data?.names_history ?? []).length === 0 ? <Empty>{t('sp.none')}</Empty> : <ul className="sp-evs">{prof.data!.names_history.slice(0, 8).map((h, i) => <li key={i}><span className="mono">{fmtDateTime(h.valid_from)}</span><b>{h.long_name}</b><span className="sp-dim">{h.short_name} · {h.source}</span></li>)}</ul>}
        </SpPanel>
      </div>
    </div>
  )
}
