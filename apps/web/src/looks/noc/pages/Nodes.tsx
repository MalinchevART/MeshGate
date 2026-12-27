/* „Възли“ — общият екран looks/_shared/mon/NodesScreen; тук е профилът на възела: „по кой път го чуваме“. */
import HistoryPanel from '../../../components/History'
import { label } from '../../../core/label'
import { useMemo, useState } from 'react'
import { CopyLink } from '../../../components/CopyLink'
import { EntityChip, Glyph, Tip, VizSwitch, NodeLabelText, NodeIdentity } from '../../../components/kit'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { can } from '../../../core/perms'
import { entityColor } from '../../../core/colors'
import { useLive } from '../../../core/live'
import { Link, navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Card, Kpi, PageTitle } from '../kit'
import { HelpQ } from '../../_shared/help'
import { nocToggleFocus, useNoc } from '../store'
import { Horizon, Spark, ago, clock, dayClock, num, pct, short, useSize } from '../viz'
import { peekLabel } from '../../../names'
import FleetPanel from '../../../components/FleetPanel'
import { airCards } from '../../_shared/air'
import { DeliveryChip, DeliveryPanel, useDeliveryMap } from '../../_shared/measure'
import NodesScreen from '../../_shared/mon/NodesScreen'
import { SnrLegend } from '../../_shared/mon/common'
import { snrTone, snrVar } from '../../../core/mon'
import NodeActions from '../../_shared/nodes/NodeActions'
import { FilterButton } from '../../../components/FilterModal'
import { flashTo } from '../../../core/flash'

const ui = { Panel: Card, Head: PageTitle }
export function NocNodes(p: PageProps) { return <div className="mon"><NodesScreen {...p} ui={ui} /></div> }

type Attr = { attr: string; value: any; source: string; confidence: number; gateway_id: string | null; seen_count: number; ts: string }
type PathR = { gateway_id: string; gateway_name: string | null; bridge_id: string | null; bridge: string; zone: string | null; packets: number; copies: number; hops: Record<string, number>; best_snr: number | null; median_snr: number | null; first_ts: string; last_ts: string; only_here: number; only_here_share: number }
type Profile = { node: string; status: string; name: { title: string; badge: string; long_name: string | null; short_name: string | null; quality: string }; missing: string[]
  current: Record<string, Attr>; names_history: { long_name: string; short_name: string; valid_from: string; valid_to: string | null; source: string }[]
  pubkey: { changed: boolean }; position: { lat: number; lng: number; alt: number } | null; neighbors: { value: { snr: number; node: string }[] }[]; paths: { packets: number; ears: number; top: PathR[] } }

export function NocNode({ me, params }: PageProps) {
  useLang()
  const id = params.id
  const p = useLive<Profile>(`/v1/nodes/${encodeURIComponent(id)}/profile?hours=24`, { interval: 15_000 })
  const d = p.data
  if (p.error && !d) return <div className="noc-empty noc-err">{p.error.message} <Link to="/nodes">{t('nav.nodes')}</Link></div>
  const dm = d?.current.device_metrics?.value, nb = (d?.current.neighbors?.value ?? []) as { snr: number; node: string }[]
  const hist = d?.names_history ?? []
  const paths = d?.paths.top ?? []
  const maxP = Math.max(1, ...paths.map((x) => x.packets))
  return (
    <>
      <div className="noc-bhead" style={{ ['--c' as any]: entityColor('node', id) }}>
        <Link to="/nodes" className="noc-link">← {t('nav.nodes')}</Link>
        <h1><i /><NodeLabelText id={id} /></h1>
        {d && <><span className="noc-tag">{t(`noc.nodes.s.${d.status}`)}</span>{d.name.short_name && <span className="noc-tag">{d.name.short_name}</span>}<NodeIdentity id={id} canEdit={can(me.perms, 'nodes', 'operate')} />{d.pubkey.changed && <span className="noc-tag noc-tag--danger">{t('noc.nodes.keychanged')}</span>}</>}
        <span className="noc-sp" />
        <CopyLink path={`/nodes/${encodeURIComponent(id)}`} className="noc-act" />
        <NodeActions id={id} me={me} cls="noc-act" label={`⛔ ${t('noc.filter')}`} />
        <Link to={`/packets?from=${encodeURIComponent(id)}`} className="noc-act">{t('noc.nodes.packets')} →</Link>
        {d?.position && <Link to={`/map?node=${encodeURIComponent(id)}`} className="noc-act">{t('nav.map')} ⌖ {d.position.lat.toFixed(3)}, {d.position.lng.toFixed(3)}</Link>}
      </div>
      <div className="noc-kpis noc-kpis--4">
        <Kpi label={t('noc.packets')} value={short(d?.paths.packets)} note={`24 ${t('noc.h')}`} hint={t('noc.nodes.p_hint')} to={`/packets?from=${encodeURIComponent(id)}`} />
        <Kpi label={t('noc.nodes.ears')} value={d?.paths.ears ?? '—'} color="var(--status-info)" hint={t('noc.nodes.ears_hint')} onClick={() => flashTo('noc-node-paths', { behavior: 'smooth' })} />
        <Kpi label={t('noc.nodes.battery')} value={dm?.battery != null ? <>{dm.battery}<small>%</small></> : '—'} color={dm?.battery != null && dm.battery < 25 ? 'var(--status-danger)' : 'var(--status-success)'} note={dm?.voltage != null ? `${dm.voltage} V · ${t('noc.nodes.chutil')} ${dm.channel_util ?? '—'}%` : ''} hint={t('noc.nodes.battery_hint')} />
        <Kpi label={t('noc.nodes.missing')} value={d?.missing.length ?? '—'} color={d?.missing.length ? 'var(--status-warning)' : 'var(--status-success)'} note={d?.missing.map((m) => label('attr', m)).join(', ')} hint={t('noc.nodes.missing_hint')} />
      </div>
      <Card id="node-history" title={t('hist.title')} sub={t('hist.sub')} hint={t('hist.hint')}><HistoryPanel scope={{ kind: 'node', id }} /></Card>
      <Card title={t('ms.delivery.title')} sub={t('ms.delivery.sub')}><DeliveryPanel id={id} /></Card>
      {airCards(id).map((c) => <Card key={c.key} id={`air-${c.key}`} title={c.title} sub={c.sub}>{c.body}</Card>)}
      <Card id="noc-node-paths" title={t('noc.nodes.path')} sub={t('noc.nodes.path_sub')} hint={t('noc.nodes.path_hint')}>
        {!paths.length ? <div className="noc-empty">{t('noc.empty')}</div> : (
          <table className="noc-table"><thead><tr><th>{t('noc.gateway')}</th><th>{t('noc.bridge')}</th><th>{t('noc.packets')}</th><th>{t('noc.nodes.hops')}<HelpQ text={t('h.node.hops')} /></th><th className="r">SNR<HelpQ text={t('h.node.snr')} /></th><th>{t('noc.nodes.only')}<HelpQ text={t('noc.nodes.only_hint')} /></th></tr></thead>
            <tbody>{paths.map((x, i) => (
              <tr key={i}><td><EntityChip kind="gateway" id={x.gateway_id} name={(x.gateway_name ?? x.gateway_id)} /></td>
                <td>{x.bridge_id ? <EntityChip kind="bridge" id={x.bridge_id} name={x.bridge} /> : <span className="noc-dim">{t('noc.direct')}</span>}</td>
                <td><span className="noc-inbar"><i style={{ width: `${(x.packets / maxP) * 100}%` }} /><b>{num(x.packets)}</b></span></td>
                <td className="noc-mono">{Object.entries(x.hops).map(([h, n]) => `${h === 'unknown' ? '?' : h}:${n}`).join(' ')}</td><td className="r">{x.median_snr ?? x.best_snr ?? '—'}</td>
                <td>{x.only_here_share > 0 ? <Tip text={t('noc.nodes.only_hint')}><span className="noc-tag noc-tag--ok" tabIndex={0}>◆ {pct(x.only_here_share * 100)}</span></Tip> : '—'}</td></tr>))}</tbody></table>)}
      </Card>
      <div className="noc-grid noc-g2">
        <Card title={t('noc.nodes.neighbors')} sub={t('noc.nodes.neighbors_sub', { n: nb.length })} hint={t('h.node.neighbors')}>
          {!nb.length ? <div className="noc-empty">{t('noc.empty')}</div> : <div className="noc-hbars">{[...nb].sort((a, b) => b.snr - a.snr).slice(0, 12).map((n) => (
            <div key={n.node} style={{ gridTemplateColumns: '150px 1fr 60px' }}><EntityChip kind="node" id={n.node} /><i style={{ width: `${Math.max(3, Math.min(100, ((n.snr + 20) / 30) * 100))}%`, background: snrVar(snrTone(n.snr)) }} /><b>{n.snr} dB</b></div>))}</div>}
          <SnrLegend />
        </Card>
        <Card title={t('noc.nodes.names')} sub={t('noc.nodes.names_sub')} hint={t('h.node.names')}>
          {!hist.length ? <div className="noc-empty">{t('noc.empty')}</div> : (
            <ol className="noc-tl">{hist.slice(0, 10).map((h, i) => <li key={i}><span className="noc-dim">{dayClock(new Date(h.valid_from).getTime())}</span><b>{h.long_name}</b><span className="noc-tag">{h.short_name}</span><span className="noc-dim">{h.source}</span></li>)}</ol>)}
        </Card>
      </div>
    </>
  )
}
