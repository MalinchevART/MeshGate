/* Гейтове: таблицата в групи (Мои, Предпочитани, MeshControl, Чужди) с UP/DOWN и „Чий е?“, и данните за дървото на мрежата. */
import { Fragment, useEffect, useMemo, useState } from 'react'
import type { ComponentType, ReactNode } from 'react'
import { api } from '../../../api'
import { liveStore, useLive } from '../../../core/live'
import type { GwHealth, MonNet, MonNode } from '../../../core/mon'
import type { Owner } from '../../../core/net'
import { can } from '../../../core/perms'
import { Link, flashWhenReady, useRoute } from '../../../core/router'
import { useScope } from '../../../core/scope'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { useConfirm, useDo } from '../admin/common'
import GatewaysScreen from '../gateways/GatewaysScreen'
import type { GuUi } from '../gateways/GatewaysScreen'
import { HelpQ } from '../help'
import { ago } from '../pano/util'
import { NewAccount } from './Accounts'
import NetTree from './NetTree'
import type { TreeDraw } from './NetTree'
import { OwnerPick, OwnerTag, UpDown, n0 } from './parts'

type Ep = { id: string; kind: string; ref_id: string; trust_level: number; owner: Owner | null; account: string; channels_24h: number | null; read_all: boolean }
const isUp = (h: GwHealth) => h === 'up' || h === 'quiet' || h === 'deaf'
type Shelf = 'mine' | 'fav' | 'suite' | 'other'
const SH: Shelf[] = ['mine', 'fav', 'suite', 'other']
const shelf = (n: MonNode): Shelf => (n.mine ? 'mine' : n.fav ? 'fav' : n.suite ? 'suite' : 'other')

/** „Чий е?“ за съществуващ гейт: „Мой“ без акаунт отваря създаването му. */
export function OwnerBox({ ep, name, onClose }: { ep: Ep; name: string; onClose: () => void }) {
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const [acc, setAcc] = useState(false)
  const set = async (o: Owner) => {
    if (o === 'mine' && ep.account !== 'own') { setAcc(true); return }
    if (o === ep.owner || !(await ask(t('nt.acc.own_ask', { n: name, o: t(`nt.own.${o}`), d: t(`nt.own.${o}.d`) })))) return
    if (await run(() => api(`/v1/endpoints/${ep.id}`, { method: 'PATCH', body: JSON.stringify({ owner: o }) }), t('ui.saved'))) { void liveStore.refresh('/v1/endpoints'); onClose() }
  }
  return <div className="nt nt-box"><b>{t('nt.own.q_of', { n: name })}</b>{acc ? <><span>{t('nt.own.need_acc')}</span><NewAccount gateway={ep.ref_id} onDone={onClose} /></> : <OwnerPick value={ep.owner} onChange={(o) => void set(o)} />}{dialog}</div>
}

export function GwTable({ me, net, sel, onSel }: { me: PageProps['me']; net: MonNet; sel: string | null; onSel: (id: string) => void }) {
  useLang()
  const eps = useLive<{ endpoints: Ep[] }>(can(me.perms, 'zones', 'view') ? '/v1/endpoints' : null, { interval: 30_000 })
  const em = useMemo(() => new Map((eps.data?.endpoints ?? []).filter((e) => e.kind === 'gateway').map((e) => [e.ref_id.toLowerCase(), e])), [eps.data])
  const [shut, setShut] = useState<Record<string, boolean>>({ other: false })
  const [all, setAll] = useState(false), [q, setQ] = useState(''), [own, setOwn] = useState<string | null>(null)
  const edit = can(me.perms, 'zones', 'configure') && can(me.perms, 'accounts', 'configure')
  const scope = useScope()
  const G = net.nodes.filter((n) => n.g && (scope === 'all' || n.mine || n.suite) && (!q.trim() || n.name.toLowerCase().includes(q.trim().toLowerCase()) || n.id.includes(q.trim().toLowerCase())))
  const bn = new Map(net.bridges.map((b) => [b.id, b.name]))
  const up = G.filter((n) => isUp(n.g!.health)).length
  const waiting = G.filter((n) => (em.get(n.id)?.trust_level ?? 0) >= 4 && em.get(n.id)?.read_all === false).length
  return (
    <div className="nt">
      <div className="nt-strip"><span><b>{G.length}</b> {t('nt.gw.all')}</span><span className="nt-up"><b>{up}</b> UP</span><span className="nt-down"><b>{G.length - up}</b> DOWN</span>
        <span><b>{G.filter((n) => n.g!.only > 0).length}</b> {t('nt.gw.only')}<HelpQ text={t('nt.gw.only_h')} /></span>{waiting > 0 && <Link to="/points"><b>{waiting}</b> {t('nt.gw.learn')} →</Link>}
        <span className="nt-sp" /><input className="nt-in" type="search" value={q} placeholder={t('gwu.search')} aria-label={t('gwu.search')} onChange={(e) => setQ(e.target.value)} /></div>
      <div className="nt-scroll"><table className="nt-table"><thead><tr><th>{t('noc.gateway')}</th><th>{t('noc.state')}</th><th>{t('nt.gw.behind')}<HelpQ text={t('nt.gw.behind_h')} /></th><th className="r">{t('noc.packets')} 24 {t('noc.h')}</th><th className="r">{t('nt.gw.ch')}</th><th>Bridge</th><th>{t('nt.own.q')}<HelpQ text={t('nt.own.h')} /></th><th className="r">{t('nt.c.level')}</th><th /></tr></thead>
        <tbody>{SH.map((s) => { const L = G.filter((n) => shelf(n) === s).sort((a, b) => Number(isUp(b.g!.health)) - Number(isUp(a.g!.health)) || b.g!.packets - a.g!.packets); if (!L.length) return null; const open = !shut[s], cap = s === 'other' && !all && !q ? 12 : L.length; return (
          <Fragment key={s}><tr className="grp"><td colSpan={9}><button type="button" className="nt-grp" aria-expanded={open} onClick={() => setShut({ ...shut, [s]: open })}>{open ? '▾' : '▸'} {t(`nt.gw.g.${s}`)} · {L.length} <span className="nt-up">{L.filter((n) => isUp(n.g!.health)).length} UP</span></button></td></tr>
            {open && L.slice(0, cap).map((n) => { const e = em.get(n.id), g = n.g!; return (
              <Fragment key={n.id}><tr className={`go${sel === n.id ? ' on' : ''}`} onClick={() => onSel(n.id)}><td><Link to={`/gateways/${encodeURIComponent(n.id)}`}><b>{n.name}</b></Link></td><td><UpDown up={isUp(g.health)} dim={g.health === 'up' ? undefined : g.last ? ago(g.last) : undefined} /></td><td>{g.behind}</td><td className="r">{n0(g.packets)}</td><td className="r">{e?.channels_24h ?? '—'}</td>
                <td>{[...g.bridges.map((b) => bn.get(b) ?? b), ...(g.direct ? [t('noc.direct')] : [])].join(', ') || t('noc.direct')}</td><td>{edit && e ? <button type="button" className="nt-btn" aria-expanded={own === n.id} onClick={(x) => { x.stopPropagation(); setOwn(own === n.id ? null : n.id) }}>{t(e.owner ? `nt.own.${e.owner}` : 'nt.own.none')} ▾</button> : <OwnerTag o={e?.owner ?? null} />}</td><td className="r">{e?.trust_level ?? '—'}</td>
                <td className="r">{e && <Link to={`/points/${e.id}`} className="nt-btn" >{t('nt.settings')}</Link>}</td></tr>
                {own === n.id && e && <tr><td colSpan={9}><OwnerBox ep={e} name={n.name} onClose={() => setOwn(null)} /></td></tr>}</Fragment>) })}
            {open && L.length > cap && <tr><td colSpan={9}><button type="button" className="nt-btn" onClick={() => setAll(true)}>{t('nt.gw.more', { n: L.length - cap })}</button></td></tr>}</Fragment>) })}</tbody></table></div>
    </div>)
}

/** Страницата: таблица → дърво → (сгънати) подробните сравнения. */
export function GatewaysPage({ me, ui, Draw, onSelect, variant, className, after }: { me: PageProps['me']; ui: GuUi & { MoreHead: GuUi['Head'] }; Draw: TreeDraw; onSelect?: (id: string) => void; variant: 'noc' | 'sp'; className?: string; after?: ReactNode }) {
  useLang()
  const q = useLive<MonNet>('/v1/monitoring/network', { interval: 15_000 })
  const { Panel, Head } = ui
  const rq = useRoute().query
  const deep = ['view', 'pk', 'bridge', 'h'].some((k) => rq.get(k))
  const [more, setMore] = useState(deep), [sel, setSel] = useState<string | null>(rq.get('gw'))
  useEffect(() => { if (deep) { setMore(true); flashWhenReady('gw-more') } }, [deep])
  useEffect(() => { const g = rq.get('gw'); if (g) setSel(g) }, [rq.get('gw')]) // eslint-disable-line react-hooks/exhaustive-deps
  const choose = (id: string | null) => { setSel(id === sel ? null : id); if (id) onSelect?.(id) }
  const wait: ReactNode = <div className="nt-empty">{q.error ? q.error.message : t('noc.loading')}</div>
  return (
    <div className={className}>
      <Head title={t('nav.gateways')} sub={t('nt.gw.sub')} />
      <Panel title={t('nt.gw.list')} hint={t('nt.gw.list_h')}>{q.data ? <GwTable me={me} net={q.data} sel={sel} onSel={choose} /> : wait}</Panel>
      <Panel title={t('nt.tr.title')} sub={t('nt.tr.sub')} hint={t('nt.tr.h')}>{q.data ? <NetTree net={q.data} sel={sel} onSel={(id) => setSel(id)} Draw={Draw} /> : wait}</Panel>
      {after}
      <div id="gw-more"><Panel title={t('nt.gw.more_t')} sub={t('nt.gw.more_sub')} actions={<button type="button" className="nt-btn" aria-expanded={more} onClick={() => setMore(!more)}>{t(more ? 'nt.hide' : 'nt.show')}</button>}>{more && <GatewaysScreen me={me} ui={{ Panel, Head: ui.MoreHead }} variant={variant} onSelect={(id) => { if (id) onSelect?.(id) }} />}</Panel></div>
    </div>)
}
