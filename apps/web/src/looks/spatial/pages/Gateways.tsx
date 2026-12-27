/* Гейт × мост: „прекачвания“ (редове = гейтове, точки по линиите, лента между тях), топлинна карта, списък. Профил на гейт = негови пътища до MeshGate. */
import { TimeSlot } from '../TimeBar'
import { HearingPanel } from '../../_shared/measure'
import { api } from '../../../api'
import { EntityChip, Glyph, Tip, NodeIdentity } from '../../../components/kit'
import HistoryPanel from '../../../components/History'
import { GatewayImpactButton } from '../../../components/GatewayImpact'
import { CopyLink } from '../../../components/CopyLink'
import { FilterButton } from '../../../components/FilterModal'
import { QuarantineButton } from '../../../components/Quarantine'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import { useDo } from '../../_shared/admin/common'
import type { PageProps } from '../../types'
import type { NetModel } from '../data'
import { DIRECT } from '../data'
import { useNetCtx } from '../net'
import { shortName, Empty, Kpi, PageHead, SpPanel, ago, lineColor, num, pct } from '../kit'
import { setFocus } from '../store'
import { hhmm } from '../../_shared/fmt'
import type { ReactNode } from 'react'
import NetLines from '../NetLines'
import { GatewaysPage } from '../../_shared/net/Gateways'
import '../net.css'
import { flashTo } from '../../../core/flash'
import { HelpQ } from '../../_shared/help'

const MoreHead = ({ sub, actions }: { sub?: ReactNode; actions?: ReactNode }) => <div className="nt-row"><span className="nt-dim">{sub}</span><span className="nt-sp" />{actions}</div>
/** „Гейтове“: таблицата и картата на линиите — bridge = линия, гейт = спирка, възел, чут от няколко = прекачване. */
export function SpGateways({ me }: PageProps) {
  return <GatewaysPage me={me} ui={{ Panel: SpPanel, Head: PageHead, MoreHead }} variant="sp" className="sp-page" Draw={NetLines} after={<TimeSlot />} onSelect={(id) => setFocus({ kind: 'gateway', id })} />
}

type GwProf = { gateway_id: string; name: string; badge: string; trust: string; node_status: string; kind: string; last_heard: string | null; first_seen: string | null; mode: string; zone: string; notes: string | null
  bridges: { bridge_id: string; bridge: string; packets: number; unique_pkts: number; first_wins: number; dup_copies: number; first_win_pct: number | null }[]
  total: { packets: number; unique_pkts: number }; uniqueness: number | null; channels: { channel: string; packets: number }[]; portnums: { portnum: number; packets: number }[] | null
  trend_24h: { hour: string; packets: number }[] }

export function SpGateway({ me, params }: PageProps) {
  useLang()
  const net: NetModel = useNetCtx()
  const gw = params.gw
  const p = useLive<GwProf>(`/v1/gateways/${encodeURIComponent(gw)}?hours=24`, { interval: 20_000 })
  const run = useDo()
  const d = p.data
  const now = net.gateways.find((g) => g.id === gw)
  if (!d) return <div className="sp-page"><Empty>{p.error ? String(p.error) : t('sp.time.loading')}</Empty></div>
  const tot = Math.max(1, d.total.packets)
  const mxT = Math.max(1, ...d.trend_24h.map((x) => x.packets))
  const setTrust = async (mode: string) => { if (await run(() => api(`/v1/gateways/${encodeURIComponent(gw)}/trust`, { method: 'POST', body: JSON.stringify({ mode }) }), t('sp.saved'))) void p.refresh() }
  const only = d.bridges.length === 1
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp.gw.profile')} title={<>{d.name !== d.gateway_id ? d.name : <><b className="sp-q2">?</b> {t('sp.unknown')}</>}</>}
        sub={<><NodeIdentity id={d.gateway_id} canEdit={false} /> · {`${t(`sp.zone.${d.zone === 'own' ? 'own' : d.node_status === 'unknown' ? 'unknown' : 'external'}`)} · ${t('sp.gw.first_seen')}: ${ago(d.first_seen)} · ${t('sp.gw.heard')}: ${ago(d.last_heard)}`}</>}
        actions={<><GatewayImpactButton gatewayId={gw} className="sp-btn" /><CopyLink path={`/gateways/${encodeURIComponent(gw)}`} className="sp-btn" /><FilterButton context={{ gateway_id: gw }} me={me} label={`⛔ ${t('sp.filter')}`} /><QuarantineButton gw={gw} trust={d?.trust} name={d.name} canAct={can(me.perms, 'gateways', 'configure')} cls="sp-btn" />{can(me.perms, 'gateways', 'configure') && (d.zone === 'own' ? <button type="button" id="gw-mode" className="sp-btn" onClick={() => void setTrust('external')}>{t('sp.gw.make_ext')}</button> : <button type="button" id="gw-mode" className="sp-btn sp-btn--go" onClick={() => void setTrust('own')}>⌂ {t('sp.gw.make_own')}</button>)}<button type="button" className="sp-btn" onClick={() => navigate('/gateways')}>← {t('nav.gateways')}</button></>} />
      <div className="sp-kpis sp-kpis--4">
        <Kpi label={t('sp.time.ears')} value={num(d.total.packets)} note={t('sp.gw.24h')} to={`/packets?node=${encodeURIComponent(gw)}`} hint={t('sp.gw.ears_h')} />
        <Kpi label={t('sp.gw.unique')} value={d.uniqueness != null ? pct(d.uniqueness) : '—'} color="var(--cat-2)" hint={t('sp.gw.unique_h')} note={t('sp.gw.unique_n')} />
        <Kpi label={t('sp.gw.paths')} value={d.bridges.length} color="var(--cat-3)" note={only ? t('sp.gw.only_path') : t('sp.gw.ix_note')} hint={t('sp.gw.paths_h')} onClick={() => flashTo('sp-gw-routes', { behavior: 'smooth' })} />
        <Kpi label={t('sp.gw.now')} value={now ? num(now.packets) : '—'} color="var(--status-info)" note={net.live ? t('sp.kpi.last_hour') : net.hourLabel} hint={t('sp.gw.now_h')} />
      </div>
      <TimeSlot />
      <SpPanel title={<>{t('ms.hearing.title')}<HelpQ text={t('h.gateway.hearing')} /></>} sub={t('ms.hearing.sub')}><HearingPanel gw={gw} /></SpPanel>
      <div className="sp-cols">
        <SpPanel id="sp-gw-routes" title={t('sp.gw.routes')} sub={t('sp.gw.routes_sub')} className="sp-c7" hint={t('sp.gw.routes_h')}>
          <div className="sp-routes">
            {d.bridges.map((b) => {
              const k = b.bridge_id; const col = lineColor(k); const share = b.packets / tot
              return (
                <div key={k} id={`gwb-${k}`} className="sp-route" style={{ ['--c' as any]: col }} onClick={() => navigate(k === DIRECT ? '/gateways?bridge=direct' : `/bridges/${k}`)} role="link" tabIndex={0}>
                  <span className="sp-route__st"><i /><b>{shortName(d.name, 14)}</b></span>
                  <span className="sp-route__line" style={{ height: `${3 + share * 4}px` }} />
                  <span className="sp-route__br">{k === DIRECT ? t('sp.direct') : b.bridge}</span>
                  <span className="sp-route__line" style={{ height: `${3 + share * 4}px` }} />
                  <span className="sp-route__mg">MG</span>
                  <span className="sp-route__n">{pct(share)} · {num(b.packets)} {b.unique_pkts === b.packets && b.packets > 0 && <b className="sp-ixmark">◆</b>}</span>
                </div>
              )
            })}
          </div>
        </SpPanel>
        <SpPanel title={<>{t('sp.gw.trend')}<HelpQ text={t('h.gateway.trend_sp')} /></>} sub={t('sp.gw.trend_sub')} className="sp-c5">
          <div className="sp-bars">{d.trend_24h.map((x) => <Tip key={x.hour} text={`${hhmm(x.hour)} · ${num(x.packets)}`}><i style={{ height: `${Math.max(2, (x.packets / mxT) * 100)}%` }} tabIndex={0} /></Tip>)}</div>
          <h3 className="sp-h3">{t('sp.gw.channels')}<HelpQ text={t('h.gateway.channels')} /></h3>
          <div className="sp-chips">{d.channels.map((c) => <EntityChip key={c.channel} kind="channel" id={c.channel} name={`#${c.channel}`} detail={num(c.packets)} />)}</div>
        </SpPanel>
        <SpPanel title={t('hist.title')} sub={t('hist.sub')} hint={t('hist.hint')} className="sp-c12"><HistoryPanel scope={{ kind: 'gateway', id: gw }} /></SpPanel>
      </div>
    </div>
  )
}
export { Glyph }
