/* Мостове: списък = всеки мост е метро линия с 15 пункта; детайл = линията на цял ред, защитите в 3 изгледа, „какво губим“, изход към ефира, събития. */
import { TimeSlot } from '../TimeBar'
import { api } from '../../../api'
import { EntityChip, Glyph, Tip } from '../../../components/kit'
import { GwScore, useGwScores } from '../../../components/GwScore'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { navigate, useRoute } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import { useConfirm, useDo } from '../../_shared/admin/common'
import type { PageProps } from '../../types'
import GuardViz from '../GuardViz'
import { GuardEffects } from '../../../components/Effect'
import { useNetCtx } from '../net'
import { Barcode } from '../parts'
import { Empty, Fig, Kpi, LineDot, PageHead, Pill, SpPanel, lineColor, lineName, num, pct } from '../kit'
import { useEffect, useMemo, useState } from 'react'
import MetroMap, { orderLines } from '../MetroMap'
import { closeLine } from '../data'
import type { BrNode } from '../data'
import { hhmmss } from '../../_shared/fmt'
import BridgeCreate from '../../../components/BridgeCreate'
import { BridgeEdit, BridgeTable, GuardTable, Outages, TopicTest, useBridges } from '../../_shared/net/Bridges'
import SampleSlider from '../../../components/SampleSlider'
import { flashTo } from '../../../core/flash'
import { HelpQ } from '../../_shared/help'

export function SpBridges({ me }: PageProps) {
  useLang()
  const net = useNetCtx()
  const bridges = net.bridges.filter((b) => !b.direct)
  const add = useRoute().query.get('add') === '1'
  const [addOpen, setAddOpen] = useState(add)   // нов мост и когато вече има мостове (решение 15.11)
  const canAdd = can(me.perms, 'bridges', 'configure')   // зрителят не вижда „+ Нов мост“ и съветника (иначе би получил 403)
  useEffect(() => { if (add) setAddOpen(true) }, [add])
  const none = net.ready && !bridges.length
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp.bridges.kicker')} title={t('nav.bridges')} sub={t('sp.bridges.sub')}
                actions={canAdd ? <button type="button" className="sp-btn sp-btn--go" onClick={() => setAddOpen((v) => !v)}>{addOpen ? t('br.add_close') : `+ ${t('br.add')}`}</button> : undefined} />
      {none && <Empty>{t('sp.bridges.none')}</Empty>}
      {!net.ready && !bridges.length && <Empty>{t('sp.time.loading')}</Empty>}
      {canAdd && (addOpen || none) && <SpPanel title={t('br.add')} sub={t('brc.sub')} hint={t('brc.hint')}><BridgeCreate onCreated={() => setAddOpen(true)} /></SpPanel>}
      <OutOff />
      <div className="sp-bcards">
        {bridges.map((b) => <BridgeCard key={b.key} b={b} />)}
      </div>
      <TimeSlot />
      {bridges.length > 0 && <SpPanel title={t('nt.br.list')} sub={t('nt.br.sub')}><BridgeTable me={me} /></SpPanel>}
    </div>
  )
}

function OutOff() {
  const ob = useLive<{ outbound_off: boolean }>('/v1/net/outbound')
  return ob.data?.outbound_off ? <div className="nt-box nt-box--warn"><b>{t('nt.br.out_off')}</b><span>{t('nt.br.out_off_d')}</span></div> : null
}

function BridgeCard({ b }: { b: BrNode }) {
  const col = lineColor(b.key)
  const flow = b.stats.length ? b.stats[b.stats.length - 1].after : 1
  return (
    <article className="sp-bcard" style={{ ['--c' as any]: col }} onClick={() => navigate(`/bridges/${b.key}`)} tabIndex={0} role="link" onKeyDown={(e) => { if (e.key === 'Enter') navigate(`/bridges/${b.key}`) }}>
      <header><span className="sp-bcard__line" /><h2>{lineName(b)}</h2><Pill tone={b.health === 'up' ? 'ok' : 'bad'}>{t(`sp.health.${b.health}`)}</Pill><Pill>{t(`sp.dir.${b.direction || 'x'}`)}</Pill>
        {!b.enabled && <Pill tone="warn">{t('sp.health.disabled')}</Pill>}{b.spikes > 0 && <em className="sp-spiket">{t('sp.guard.spike')} ×{b.spikes}</em>}</header>
      <div className="sp-bcard__track"><span className="sp-bcard__thick" /><Barcode stats={b.stats} color={col} h={26} /><span className="sp-bcard__thin" style={{ height: `${Math.max(2, 14 * flow)}px` }} /><b>MG</b></div>
      <div className="sp-bcard__nums">
        <div><span>{t('sp.bridge.in')}</span><b>{num(b.received)}</b></div>
        <div><span>{t('sp.guard.stopped')}</span><b className={b.blocked ? 'danger' : ''}>{num(b.blocked)}</b></div>
        <div><span>{t('sp.bridge.left')}</span><b>{pct(flow)}</b></div>
        <div><span>{t('sp.metro.gws')}</span><b>{b.gateways}</b></div>
        <div><span>{t('sp.bridge.only')}</span><b>{b.only}</b></div>
        <div><span>{t('sp.bridge.guards')}</span><b>{b.stops}<small>/{b.stats.length || 15}</small></b></div>
      </div>
      {b.lastError && <p className="sp-bcard__err">⚠ {b.lastError}</p>}
    </article>
  )
}

/** смела добавка 2: „Затвори линията“ като жива симулация — превключвателят е само на картата, мостът не се пипа */
function CloseSim({ b, lose }: { b: BrNode; lose: Impact['lose'] | undefined }) {
  useLang()
  const net = useNetCtx()
  const [closed, setClosed] = useState(false)
  const sim = useMemo(() => (closed ? closeLine(net, b.key) : net), [closed, net, b.key])
  const lost = sim.gateways.filter((g) => g.lost), rer = sim.gateways.filter((g) => g.rerouted)
  const order = useMemo(() => orderLines(net.bridges, net.gateways), [net.bridges, net.gateways])
  const pk = net.gateways.reduce((a, g) => a + (g.cells[b.key]?.p ?? 0), 0), pkLost = lost.reduce((a, g) => a + g.packets, 0)
  return (
    <SpPanel title={t('sp2.sim.title')} sub={t('sp2.sim.sub')} hint={t('sp2.sim.hint')} actions={
      <button type="button" className={`sp-toggle${closed ? ' off' : ''}`} aria-pressed={closed} onClick={() => setClosed(!closed)}><i />{closed ? t('sp2.sim.closed', { n: b.name }) : t('sp2.sim.open', { n: b.name })}</button>}>
      <div className="sp-close">
        <div className="sp-sim"><MetroMap net={sim} order={order} closed={closed ? b.key : null} selected={b.key} /></div>
        <div className="sp-simfig">
          {!closed ? <p className="sp-lead__ev">{t('sp2.sim.try', { n: b.name })}</p> : <>
            <Fig value={lost.length} label={t('sp2.sim.lost_g')} note={lost.slice(0, 4).map((g) => g.name).join(', ') || t('sp2.sim.none')} to={`/gateways?bridge=${encodeURIComponent(b.key)}&pk=lost&h=24`} color="var(--status-danger)" />
            <Fig value={rer.length} label={t('sp2.sim.rer_g')} note={t('sp2.sim.rer_n')} to={`/gateways?bridge=${encodeURIComponent(b.key)}&pk=rer&h=24`} color="var(--status-warning)" />
            <Fig value={pct(pk ? pkLost / Math.max(1, net.totals.ears) : 0, 1)} label={t('sp2.sim.lost_p')} note={t('sp2.sim.lost_p_n', { n: num(pkLost) })} to="/packets" color="var(--status-danger)" />
            {lose && <Fig value={lose.nodes} label={t('sp2.sim.lost_n')} note={t('sp2.sim.lost_n_n', { c: lose.channels })} to="/nodes" color="var(--cat-3)" />}
            <p className="sp-dim">{t('sp2.sim.note')}</p>
          </>}
        </div>
      </div>
    </SpPanel>
  )
}

type Impact = { lose: { packets: number; packets_pct: number; gateways: number; nodes: number; channels: number; gateway_list: { id?: string; gateway_id?: string; name?: string }[]; node_list: any[]; channel_list: any[] }; totals: { packets: number; via_this_bridge: number } }
type Ev = { ts: string; decision: string; topic: string; reason: string }

/** „Какво губим“: скелет → при липса на данни след 5 s честно „няма достатъчно данни“ (не виси на „Зареждам…“) */
function LoseBody({ lose, waiting }: { lose: Impact['lose'] | undefined; waiting: boolean }) {
  const [late, setLate] = useState(false)
  useEffect(() => { if (lose) return; const h = setTimeout(() => setLate(true), 5000); return () => clearTimeout(h) }, [lose])
  if (!lose) {
    if (waiting && !late) return <div className="sp-skel" aria-busy="true" aria-label={t('sp.time.loading')}><i /><i /><i /></div>
    return <p className="sp-dim">{t('sp.lose.nodata')}</p>
  }
  return (
    <>
            <>
              <div className="sp-lose" title={t('sp.lose.pct_h')}><b className={lose.packets ? 'danger' : 'ok'}>{pct(lose.packets_pct / 100, 1)}</b><span>{t('sp.lose.pkts', { n: num(lose.packets) })}</span></div>
              <p>{lose.gateways === 0 && lose.nodes === 0 ? <span className="ok">✔ {t('sp.lose.none')}</span> : <>{t('sp.lose.sum', { g: lose.gateways, n: lose.nodes, c: lose.channels })}</>}</p>
              {lose.gateway_list.length > 0 && <div className="sp-chips">{lose.gateway_list.slice(0, 8).map((g, i) => { const gid = g.gateway_id ?? g.id ?? String(i); return <EntityChip key={gid} kind="gateway" id={gid} name={g.name} /> })}</div>}
            </>
    </>
  )
}

export function SpBridge({ me, params, query }: PageProps) {
  useLang()
  const net = useNetCtx()
  const id = params.id
  const b = net.bridges.find((x) => x.key === id)
  const impact = useLive<Impact>(`/v1/analytics/bridge-impact/${encodeURIComponent(id)}`, { interval: 30_000 })
  const events = useLive<Ev[]>(`/v1/bridges/${encodeURIComponent(id)}/events?limit=10`, { interval: 8000 })
  const flows = net.flows.filter((f) => f.src === `bridge:${id}` || f.src === 'bridge:*' || f.dst === `bridge:${id}`)
  const run = useDo()
  const [edit, setEdit] = useState(false)
  const full = useBridges().data?.find((x) => x.id === id)
  const { ask, dialog } = useConfirm()
  const scores = useGwScores()   // хук — преди ранния return (иначе „Rendered more hooks“ щом мостът се появи)
  if (!b) return <div className="sp-page"><Empty>{net.ready ? t('sp.bridge.notfound') : t('sp.time.loading')}</Empty></div>
  const col = lineColor(b.key)
  const flow = b.stats.length ? b.stats[b.stats.length - 1].after : 1
  const members = net.gateways.filter((g) => (g.cells[b.key]?.p ?? 0) > 0)
  const toAir = flows.filter((f) => f.dst === 'air')
  const toggle = async () => {
    // входящ/двупосочен мост внася външни данни — API-то иска изрично потвърждение (confirm_risky) след „Да“
    if (!b.enabled && (b.direction === 'inbound' || b.direction === 'bidirectional') && !(await ask(t('bridge.risky_ask')))) return
    if (await run(() => api(`/v1/bridges/${b.key}/${b.enabled ? 'disable' : 'enable'}`, { method: 'POST', body: b.enabled ? undefined : JSON.stringify({ confirm_risky: true }) }), t('sp.saved'))) void 0 }
  const lose = impact.data?.lose
  const bsc = scores[b.key]
  return (
    <div className="sp-page">
      <PageHead kicker={<><LineDot k={b.key} name={t('sp.bridge.kicker_d')} /></>} title={<span style={{ borderBottom: `6px solid ${col}` }}>{lineName(b)}</span>}
        sub={`${t(`sp.dir.${b.direction || 'x'}`)} · ${t(`sp.health.${b.health}`)}${b.regionFilter ? ` · ${t('sp.bridge.region')}: ${b.regionFilter}` : ''}${b.role ? ` · ${b.role}` : ''}`}
        actions={<><Tip text={t('gws.hint')}><span style={{ marginRight: 10 }}>{t('gws.label')} <GwScore score={bsc?.score} info={bsc?.score_info} /></span></Tip>{can(me.perms, 'bridges', 'configure') && <button type="button" className={`sp-btn${b.enabled ? ' sp-btn--danger' : ' sp-btn--go'}`} onClick={() => void toggle()}>{b.enabled ? t('sp.bridge.disable') : t('sp.bridge.enable')}</button>}<button type="button" className="sp-btn" onClick={() => navigate('/bridges')}>← {t('nav.bridges')}</button></>} />
      {b.lastError && <div className="sp-verdict sp-verdict--bad">⚠ {b.lastError}</div>}
      <div className="sp-kpis sp-kpis--5">
        <Kpi label={t('sp.bridge.in')} value={num(b.received)} note={net.live ? t('sp2.win24') : t('sp.kpi.that_hour')} color={col} hint={t('sp.bridge.in_h')} onClick={() => flashTo('sp-br-guards', { behavior: 'smooth' })} />
        <Kpi label={t('sp.guard.stopped')} value={num(b.blocked)} color="var(--status-danger)" note={pct(b.received ? b.blocked / b.received : 0, 1)} hint={t('sp.bridge.blocked_h')} onClick={() => flashTo('sp-br-guards', { behavior: 'smooth' })} />
        <Kpi label={t('sp.bridge.left')} value={pct(flow)} color="var(--status-success)" note={t('sp.bridge.left_h')} hint={t('sp.bridge.left_hint')} />
        <Kpi label={t('sp.bridge.guards')} value={<>{b.stops}<small>/{b.stats.length || 15}</small></>} note={t('sp.metro.guards_sum', { s: b.stops, c: b.counts, o: b.offs })} color="var(--status-info)" hint={t('sp.bridge.guards_h')} onClick={() => flashTo('sp-br-guards', { behavior: 'smooth' })} />
        <Kpi label={t('sp.metro.gws')} value={b.gateways} note={t('sp.bridge.only_n', { n: b.only })} color="var(--cat-3)" hint={t('h.bridge.gws_sp')} to={`/gateways?bridge=${encodeURIComponent(b.key)}&h=24`} />
      </div>
      <SpPanel id="sp-br-guards" title={t('sp.bridge.guards_title')} sub={t('sp.bridge.guards_sub')} hint={t('sp.guards.hint')}>
        <GuardViz me={me} b={b} initial={query.get('g')} />
        <GuardEffects bridgeId={b.key} />
        <SampleSlider bridgeId={b.key} canOperate={can(me.perms, 'bridges', 'operate')} />
      </SpPanel>
      <TimeSlot />
      <SpPanel title={t('nt.gd.view')} sub={t('nt.gd.view_sub')}><GuardTable id={b.key} me={me} /></SpPanel>
      <SpPanel title={t('nt.out.title')} sub={t('nt.out.sub')}><Outages id={b.key} /></SpPanel>
      <CloseSim b={b} lose={lose} />
      <div className="sp-cols">
        <SpPanel title={t('sp.lose.title')} sub={t('sp.lose.sub')} className="sp-c6" hint={t('sp.lose.hint')}>
          <LoseBody lose={lose} waiting={impact.loading || !impact.error && !impact.data} />
        </SpPanel>
        <SpPanel title={t('sp.air.title')} sub={t('sp.air.sub')} className="sp-c6" hint={t('sp.air.hint')}>
          {toAir.length === 0 ? <p className="sp-dim"><Glyph id="guard_on" /> {t('sp.air.closed')}</p> : (
            <ul className="sp-airs">{toAir.map((f) => <li key={f.src}><Glyph id={f.deny > 0 ? 'stopped' : 'outbound'} /> {t('sp.air.row', { a: num(f.allow), d: num(f.deny), m: num(f.monitor) })}</li>)}</ul>
          )}
          <p className="sp-dim">{t('sp.air.policy')} <button type="button" className="sp-btn sp-btn--sm" onClick={() => navigate('/zones')}>{t('nav.zones')} →</button></p>
        </SpPanel>
      </div>
      <div className="sp-cols">
        <SpPanel title={<>{t('sp.bridge.stations')}<HelpQ text={t('h.bridge.stations_sp')} /></>} sub={t('sp.bridge.stations_sub', { n: members.length })} className="sp-c6">
          {members.length === 0 ? <Empty>{t('sp.bridge.no_gws')}</Empty> : (
            <div className="sp-chips">{members.slice(0, 14).map((g) => <EntityChip key={g.id} kind="gateway" id={g.id} name={g.name} detail={<>{num(g.cells[b.key].p)} {t('sp.time.ears')}{g.lines.length > 1 ? ` · ⇄ ${g.lines.length}` : ''}</>} />)}{members.length > 14 && <button type="button" className="sp-btn sp-btn--sm" onClick={() => navigate('/gateways')}>{t('sp.more_n', { n: members.length - 14 })}</button>}</div>
          )}
        </SpPanel>
        <SpPanel title={<>{t('sp.bridge.events')}<HelpQ text={t('h.bridge.events')} /></>} sub={t('sp.bridge.events_sub')} className="sp-c6">
          {(events.data ?? []).length === 0 ? <Empty>{t('sp.none')}</Empty> : (
            <ul className="sp-evs">{(events.data ?? []).map((e, i) => <li key={i}><span className="mono">{hhmmss(e.ts)}</span><b>{e.decision}</b><span className="sp-dim">{e.reason}</span></li>)}</ul>
          )}
          <Tip text={fmtDateTime(new Date().toISOString())}><span /></Tip>
        </SpPanel>
      </div>
      {can(me.perms, 'bridges', 'configure') && <><SpPanel title={t('nt.edit')}>{edit && full ? <BridgeEdit b={full} onClose={() => setEdit(false)} /> : <button type="button" className="sp-btn" disabled={!full} onClick={() => setEdit(true)}>{t('nt.edit')}</button>}</SpPanel><SpPanel title={t('brc.test')} sub={t('nt.br.test_sub')}><TopicTest id={b.key} name={b.name} onDelete /></SpPanel></>}
    {dialog}</div>
  )
}
