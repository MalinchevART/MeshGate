/* Гейтове: единният екран (общ с Метро) + зони/сравнение; профил на гейт. */
import { HearingPanel } from '../../_shared/measure'
import { EntityChip, Glyph, NodeIdentity } from '../../../components/kit'
import GatewayMode from '../../../components/GatewayMode'
import HistoryPanel from '../../../components/History'
import { GatewayImpactButton } from '../../../components/GatewayImpact'
import { CopyLink } from '../../../components/CopyLink'
import { FilterButton } from '../../../components/FilterModal'
import { QuarantineButton } from '../../../components/Quarantine'
import { can } from '../../../core/perms'
import { entityColor } from '../../../core/colors'
import { useLive } from '../../../core/live'
import { Link, navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import type { ReactNode } from 'react'
import { Card, Kpi, PageTitle } from '../kit'
import NetTreeNoc from '../NetTreeNoc'
import { GatewaysPage } from '../../_shared/net/Gateways'
import '../net.css'
import { nocToggleFocus, useNoc } from '../store'
import { Horizon, num, pct, short, useSize } from '../viz'
import { HelpQ } from '../../_shared/help'

const trustGlyph = (g: { trust: string }) => (g.trust === 'trusted' ? 'trusted' : g.trust === 'observed' ? 'watched' : 'unknown')

const MoreHead = ({ sub, actions }: { sub?: ReactNode; actions?: ReactNode }) => <div className="nt-row"><span className="nt-dim">{sub}</span><span className="nt-sp" />{actions}</div>
/** „Гейтове“: таблицата и дървото на мрежата; изборът на гейт филтрира и останалите панели. */
export function NocGateways({ me }: PageProps) {
  const s = useNoc()
  return <GatewaysPage me={me} ui={{ Panel: Card, Head: PageTitle, MoreHead }} variant="noc" className="noc-col" Draw={NetTreeNoc} onSelect={(id) => { if (s.focus.gateway !== id) nocToggleFocus('gateway', id) }} />
}

type GwProfile = { gateway_id: string; name: string; badge: string; trust: string; kind: string; last_heard: string | null; first_seen: string | null; node_num: number | null; credential_id: string | null; notes: string | null
  bridges: { bridge_id: string; bridge: string; packets: number; unique_pkts: number; first_wins: number; dup_copies: number; first_win_pct: number | null }[]
  total: { packets: number; unique_pkts: number; first_win_pct: number | null; dup_copies: number }; uniqueness: number
  channels: { channel: string; packets: number }[]; portnums: { portnum: number; packets: number }[]
  trend_24h: { hour: string; packets: number; unique_pkts: number; dup_copies: number }[]; mode: string; zone: string }

export function NocGateway({ me, params }: PageProps) {
  useLang()
  const gw = params.gw
  const [ref, sz] = useSize<HTMLDivElement>(120)
  const g = useLive<GwProfile>(`/v1/gateways/${encodeURIComponent(gw)}?hours=24`, { interval: 15_000 })
  const d = g.data
  if (g.error && !d) return <div className="noc-empty noc-err">{g.error.message} <Link to="/gateways">{t('nav.gateways')}</Link></div>
  const tr = d?.trend_24h ?? []
  const maxPort = Math.max(1, ...(d?.portnums ?? []).map((p) => p.packets))
  return (
    <>
      <div className="noc-bhead" style={{ ['--c' as any]: entityColor('gateway', gw) }}>
        <Link to="/gateways" className="noc-link">← {t('nav.gateways')}</Link>
        <h1><i />{d?.name ?? gw}</h1>
        {d && <><span><Glyph id={trustGlyph(d)} /> {t(`noc.trust.${d.trust}`)}</span><span className="noc-tag">{t('noc.zone')}: {d.zone}</span><NodeIdentity id={gw} canEdit={false} /></>}
        <span className="noc-sp" />
        <GatewayImpactButton gatewayId={gw} className="noc-act" /><CopyLink path={`/gateways/${encodeURIComponent(gw)}`} className="noc-act" />
        <FilterButton context={{ gateway_id: gw }} me={me} label={`⛔ ${t('noc.filter')}`} />
        <QuarantineButton gw={gw} name={d?.name} trust={d?.trust} canAct={can(me.perms, 'gateways', 'configure')} cls="noc-act" />
      </div>
      <div className="noc-kpis noc-kpis--4">
        <Kpi label={t('noc.packets')} value={short(d?.total.packets)} hint={t('noc.gw.p_hint')} onClick={() => navigate(`/packets?node=${encodeURIComponent(gw)}`)} />
        <Kpi label={t('noc.heat.unique')} value={short(d?.total.unique_pkts)} color="var(--status-info)" note={t('noc.gw.uniq')+': '+pct((d?.uniqueness ?? 0) * 100)} hint={t('noc.gw.uniq_hint')} />
        <Kpi label={t('noc.heat.first')} value={pct(d?.total.first_win_pct)} color="var(--status-success)" hint={t('noc.gw.first_hint')} />
        <Kpi label={t('noc.gw.dups')} value={short(d?.total.dup_copies)} color="var(--status-warning)" hint={t('noc.gw.dups_hint')} />
      </div>
      <Card title={t('ms.hearing.title')} sub={t('ms.hearing.sub')} hint={t('h.gateway.hearing')}><HearingPanel gw={gw} /></Card>
      <div className="noc-grid noc-g2">
        <Card title={t('noc.gw.trend')} sub={t('noc.gw.trend_sub')} hint={t('h.gateway.trend')}>
          <div ref={ref}>{sz.w > 0 && <><Horizon values={tr.map((x) => x.packets)} w={sz.w} h={46} color="var(--accent-primary)" /><div style={{ height: 6 }} /><Horizon values={tr.map((x) => x.dup_copies)} w={sz.w} h={30} color="var(--status-warning)" /></>}</div>
          <Legend2 />
        </Card>
        <Card title={t('hist.title')} sub={t('hist.sub')} hint={t('hist.hint')}><HistoryPanel scope={{ kind: 'gateway', id: gw }} /></Card>
        <Card title={t('noc.gw.through')} sub={t('noc.gw.through_sub')} hint={t('h.gateway.through')}>
          <table className="noc-table"><thead><tr><th>{t('noc.bridge')}</th><th className="r">{t('noc.packets')}</th><th className="r">{t('noc.heat.unique')}<HelpQ text={t('gwu.k.unique_h')} /></th><th className="r">{t('noc.heat.first')}<HelpQ text={t('noc.gw.first_hint')} /></th></tr></thead>
            <tbody>{(d?.bridges ?? []).map((b) => <tr key={b.bridge_id} id={`gwb-${b.bridge_id}`}><td>{b.bridge_id === 'direct' ? t('noc.direct') : <EntityChip kind="bridge" id={b.bridge_id} name={b.bridge} />}</td><td className="r">{num(b.packets)}</td><td className="r">{num(b.unique_pkts)}</td><td className="r">{pct(b.first_win_pct)}</td></tr>)}</tbody></table>
        </Card>
        <Card title={t('noc.gw.types')} sub={t('noc.gw.types_sub')} hint={t('h.gateway.types')}>
          <div className="noc-hbars">{(d?.portnums ?? []).map((p) => <div key={p.portnum}><span>{portName(p.portnum)}</span><i style={{ width: `${(p.packets / maxPort) * 100}%` }} /><b>{short(p.packets)}</b></div>)}</div>
          <div className="noc-chips">{(d?.channels ?? []).map((c) => <EntityChip key={c.channel} kind="channel" id={c.channel} name={`#${c.channel}`} detail={`${num(c.packets)}`} />)}</div>
        </Card>
        {d && <Card id="gw-mode" title={t('noc.gw.mode')} sub={t('noc.gw.mode_sub')} hint={t('h.gateway.mode')}><div className="noc-classic"><GatewayMode gw={gw} trust={d.trust} credentialId={d.credential_id} notes={d.notes} hours={24} me={me} onChanged={() => void g.refresh()} /></div></Card>}
      </div>
    </>
  )
}
const Legend2 = () => <div className="noc-legend"><span><i style={{ background: 'var(--accent-primary)' }} />{t('noc.packets')}</span><span><i style={{ background: 'var(--status-warning)' }} />{t('noc.gw.dups')}</span></div>
export const portName = (n: number) => { const k = `noc.port.${n}`; const v = t(k); return v === k ? `#${n}` : v }
