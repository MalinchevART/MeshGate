/* „Възли“: сгънати групи (Мои · Предпочитани · От MeshControl · Познати · Без име · Отишли си); на всеки ред през кой гейт и канал
 * идва възелът, с цвета на сигнала; разгъването показва целия път и действията. Гейтът е с отделен знак и „зад него N възела“. */
import { useMemo, useState } from 'react'
import { api } from '../../../api'
import FleetPanel from '../../../components/FleetPanel'
import { FilterButton } from '../../../components/FilterModal'
import { useToast } from '../../../components/ui'
import { SHELVES, behind, healthTone, inGroup, shelfOf } from '../../../core/mon'
import type { LiveState, MonNet, MonNode, Shelf } from '../../../core/mon'
import { can } from '../../../core/perms'
import { Link, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../help'
import { DeliveryChip, useDeliveryMap } from '../measure'
import { GroupPick, NodeIcon, PathLine, SnrBar, SnrLegend, Star, StateLegend, Who, behindTxt, dur, nf, pk24, useGroup, useNetwork } from './common'
import type { MonUi } from './common'

const PAGE = 60
const battTone = (b: number) => (b > 100 || b >= 50 ? 'ok' : b >= 20 ? 'warn' : 'bad')
type Sort = 'traffic' | 'last' | 'name'
const STATES: (LiveState | 'all')[] = ['all', 'online', 'idle', 'offline']

function Row({ n, net, by, me, refresh, open, flip, dlv }: { n: MonNode; net: MonNet; by: Map<string, MonNode>; me: PageProps['me']; refresh: () => Promise<void>; open: boolean; flip: () => void; dlv: any }) {
  const toast = useToast()
  const v = n.via?.[0], op = can(me.perms, 'nodes', 'operate')
  const mute = async () => { try { await api(`/v1/devices/${n.uuid}/${n.muted ? 'unmute' : 'mute'}`, { method: 'POST' }); await refresh(); toast.push('success', t(n.muted ? 'nact.unmuted' : 'nact.muted', { n: n.name })) } catch (e: any) { toast.push('danger', e.message) } }
  const L2 = open && n.g ? behind(n.id, net.nodes) : []
  return (
    <>
      <tr className={open ? 'on' : ''} onClick={flip}>
        <td><Star n={n} can={op} onDone={refresh} /></td>
        <td><Who n={n} id={n.id} link={false} />{n.named ? <small>{n.id}</small> : n.why && <small>{t(`mo.why.${n.why}`)}</small>}{n.g && <small>{behindTxt(n.g)}{n.g.health !== 'up' && n.g.health !== 'gone' && ` · ${t('mo.as_gw')}: ${t(`mo.h.${n.g.health}`)}`}</small>}</td>
        <td><span className="mo-st"><NodeIcon s={n.state} />{n.muted ? t('mo.muted') : t(`mo.st.${n.state}`)}</span><small>{n.last ? t('mo.ago', { t: dur(n.last) }) : '—'}</small></td>
        <td>{v ? <><Who n={by.get(v.gw)} id={v.gw} gw link={false} /> <SnrBar v={v.snr} />{n.gws > 1 && <small>{t('mo.more_gw', { n: n.gws - 1 })}</small>}</> : n.g && n.g.health !== 'gone' ? <small>{t('mo.is_gw')}</small> : '—'}</td>
        <td>{n.ch ? `#${n.ch}` : '—'}</td>
        <td>{n.batt == null ? '—' : <b className={`mo-t--${battTone(n.batt)}`}>{n.batt > 100 ? t('mo.power') : `${Math.round(n.batt)}%`}</b>}</td>
        <td>{n.hw ?? '—'}<small>{n.role ?? ''}</small></td>
        <td className="r">{nf(n.g?.packets || n.n24)}</td>
        <td><button type="button" className="mo-exp" aria-expanded={open} aria-label={t(open ? 'mo.fold' : 'mo.unfold')} onClick={(e) => { e.stopPropagation(); flip() }}>{open ? '▾' : '▸'}</button></td>
      </tr>
      {open && <tr className="mo-more"><td /><td colSpan={8}>
        {(n.via ?? []).map((x) => <PathLine key={x.gw} node={n} via={x} net={net} by={by} />)}
        {!n.via?.length && !n.g && <p className="mo-dim">{t('mo.path_0')}</p>}
        {n.g && <><p><b className={`mo-t--${healthTone[n.g.health]}`}>{t(`mo.h.${n.g.health}`)}</b> · {behindTxt(n.g)}{n.g.only > 0 && ` · ${t('mo.only', { n: n.g.only })}`}</p>
          {L2.length > 0 && <ul className="mo-behind">{L2.slice(0, 40).map(({ n: x, v: y }) => <li key={x.id}><Who n={x} id={x.id} gw={false} /><SnrBar v={y.snr} /><span className="mo-dim">{pk24(y.n)}</span></li>)}</ul>}{L2.length > 40 && <p className="mo-dim">{t('mo.more', { n: L2.length - 40 })}</p>}</>}
        <p className="mo-dim">{t('mo.fw')}: {n.fw ?? t('mo.fw_0')} · {t('ms.delivery.col')}: <DeliveryChip item={dlv.get(n.id)} /></p>
        <div className="mo-btns"><Link to={`/nodes/${encodeURIComponent(n.id)}`} className="ui-btn ui-btn--go">{t('mo.profile')} →</Link>{n.g && <Link to={`/gateways/${encodeURIComponent(n.id)}`} className="ui-btn">{t('mo.gw_profile')} →</Link>}
          <Link to={`/packets?from=${encodeURIComponent(n.id)}`} className="ui-btn">{t('nav.packets')} →</Link>{n.lat != null && <Link to={`/map?node=${encodeURIComponent(n.id)}`} className="ui-btn">{t('nav.map')} →</Link>}
          {op && n.uuid && <button type="button" className="ui-btn" onClick={() => void mute()}>{t(n.muted ? 'nact.unmute' : 'nact.mute')}</button>}<FilterButton context={{ from: n.id }} me={me} label={`⛔ ${t('noc.filter')}`} /></div>
      </td></tr>}
    </>)
}

function Section({ k, list, start, ...p }: { k: Shelf; list: MonNode[]; start: boolean; net: MonNet; by: Map<string, MonNode>; me: PageProps['me']; refresh: () => Promise<void>; open: string | null; setOpen: (id: string | null) => void; dlv: any }) {
  const [show, setShow] = useState<boolean | null>(null), [max, setMax] = useState(PAGE)
  const on = show ?? start
  return (
    <section className={`mo-shelf mo-shelf--${k}`}>
      <button type="button" className="mo-shelf__h" aria-expanded={on} onClick={() => setShow(!on)}><i aria-hidden>{on ? '▾' : '▸'}</i><b>{t(`mo.s.${k}`)}</b> · {list.length}<span className="mo-dim">{t(`mo.s.${k}_t`)}</span></button>
      {on && (!list.length ? <p className="mo-dim">{t(`mo.s.${k}_0`)}</p> : <>
        <div className="mo-scroll"><table className="mo-table"><thead><tr><th aria-label={t('mo.g.fav')}>★</th><th>{t('mo.c.name')}</th><th>{t('mo.c.state')}<HelpQ text={t('mo.c.state_h')} /></th><th>{t('mo.c.via')}<HelpQ text={t('mo.c.via_h')} /></th><th>{t('mo.c.ch')}</th><th>{t('mo.c.batt')}<HelpQ text={t('mo.c.batt_h')} /></th><th>{t('mo.c.hw')}</th><th className="r">{t('mo.c.n24')}<HelpQ text={t('mo.c.n24_h')} /></th><th /></tr></thead>
          <tbody>{list.slice(0, max).map((n) => <Row key={n.id} n={n} {...p} open={p.open === n.id} flip={() => p.setOpen(p.open === n.id ? null : n.id)} />)}</tbody></table></div>
        {list.length > max && <button type="button" className="ui-btn" onClick={() => setMax(max + 200)}>{t('mo.more', { n: list.length - max })}</button>}</>)}
    </section>)
}

export default function NodesScreen({ me, ui }: PageProps & { ui: MonUi }) {
  useLang()
  const { Panel, Head } = ui
  const { net, by, error, refresh } = useNetwork()
  const dlv = useDeliveryMap('24h')
  const G = useGroup()
  const query = useRoute().query
  const [q, setQ] = useState(query.get('q') ?? ''), [st, setSt] = useState<LiveState | 'all'>('all'), [gw, setGw] = useState(query.get('gw') ?? ''), [sort, setSort] = useState<Sort>('traffic'), [open, setOpen] = useState<string | null>(null)
  const now = net ? Date.parse(net.ts) : 0
  const gws = useMemo(() => (net?.nodes ?? []).filter((n) => n.g && n.g.behind > 0).sort((a, b) => a.name.localeCompare(b.name)), [net])
  const list = useMemo(() => {
    const s = q.trim().toLowerCase()
    return (net?.nodes ?? []).filter((n) => (st === 'all' || n.state === st) && inGroup(n, G.g, G.picked, by) && (!gw || n.id === gw || (n.via ?? []).some((v) => v.gw === gw))
      && (!s || `${n.name} ${n.short ?? ''} ${n.id} ${n.ch ?? ''} ${n.hw ?? ''} ${n.role ?? ''}`.toLowerCase().includes(s)))
      .sort((a, b) => (sort === 'name' ? a.name.localeCompare(b.name) : sort === 'last' ? (b.last ?? '').localeCompare(a.last ?? '') : Math.max(b.n24, b.g?.packets ?? 0) - Math.max(a.n24, a.g?.packets ?? 0)))
  }, [net, by, q, st, gw, sort, G.g, G.picked])
  const shelves = useMemo(() => { const m = Object.fromEntries(SHELVES.map((k) => [k, [] as MonNode[]])) as Record<Shelf, MonNode[]>; list.forEach((n) => m[shelfOf(n, now)].push(n)); return m }, [list, now])
  const cnt = (k: LiveState) => (net?.nodes ?? []).filter((n) => n.state === k).length
  const narrowed = !!q || !!gw || st !== 'all' || G.g !== 'all'
  const first = SHELVES.find((k) => shelves[k].length)
  return (
    <>
      <Head title={t('nav.nodes')} sub={t('mo.nodes.sub')} />
      <Panel title={t('mo.nodes.title')} sub={net ? t('mo.nodes.n', { n: list.length, m: net.nodes.length }) : undefined} hint={t('mo.nodes.h')}>
        {error && !net ? <p className="mo-err">{String(error.message ?? error)}</p> : !net ? <p className="mo-dim">{t('ui.loading')}</p> : <>
          <GroupPick {...G} net={net} />
          <div className="mo-bar">
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('mo.nodes.search')} aria-label={t('mo.nodes.search')} />
            <div className="ui-tabs" role="group">{STATES.map((k) => <button key={k} type="button" className={st === k ? 'on' : ''} aria-pressed={st === k} onClick={() => setSt(k)}>{k === 'all' ? t('noc.all') : `${t(`mo.st.${k}`)} · ${cnt(k)}`}</button>)}</div>
            <label className="mo-sel">{t('mo.behind_gw')}<select value={gw} onChange={(e) => setGw(e.target.value)}><option value="">{t('mo.any_gw')}</option>{gws.map((n) => <option key={n.id} value={n.id}>{n.name} ({n.g!.behind})</option>)}</select></label>
            <label className="mo-sel">{t('mo.sort')}<select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>{(['traffic', 'last', 'name'] as const).map((k) => <option key={k} value={k}>{t(`mo.sort.${k}`)}</option>)}</select></label>
          </div>
          <StateLegend /><SnrLegend />
          {SHELVES.map((k) => <Section key={`${k}${narrowed}`} k={k} list={shelves[k]} start={narrowed ? shelves[k].length > 0 : k === first} net={net} by={by} me={me} refresh={refresh} open={open} setOpen={setOpen} dlv={dlv} />)}
        </>}
      </Panel>
      <details className="mo-shelf mo-shelf--fleet"><summary><b>{t('fleet.title')}</b><span className="mo-dim">{t('fleet.sub')}</span></summary><FleetPanel /></details>
    </>)
}
