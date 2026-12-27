/* Точки: списъкът в групи (Мои, MeshControl, Bridges, Чужди) с „Чий е?“, кога влиза, избор на няколко; „Какво ще стане“, почистване, познати канали наведнъж. */
import { Fragment, useMemo, useState } from 'react'
import { api } from '../../../api'
import { liveStore, useLive } from '../../../core/live'
import type { MonNet } from '../../../core/mon'
import type { Owner } from '../../../core/net'
import { can } from '../../../core/perms'
import { Link, navigate } from '../../../core/router'
import { dateHhmm } from '../fmt'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { useConfirm, useDo } from '../admin/common'
import { HelpQ } from '../help'
import { ago } from '../pano/util'
import { OwnerTag, UpDown, n0 } from './parts'

export interface PEp { id: string; kind: string; ref_id: string; name: string | null; trust_level: number; trust_default: number; owner?: Owner | null; read_all?: boolean; account: string; live: boolean | null; state: string; last_seen: string | null; packets_24h: number | null; channels_24h: number | null; filters?: { in: number; out: number }; zone: string }
export interface LP { id: string; phase: string; reason?: string; next_at: string | null }
type Shelf = 'mine' | 'suite' | 'bridge' | 'other'
export const SHELVES: Shelf[] = ['mine', 'suite', 'bridge', 'other']
export const shelfOf = (e: PEp): Shelf => (e.kind === 'local_bridge' ? 'suite' : e.kind === 'remote_bridge' ? 'bridge' : e.zone === 'own' || e.owner === 'mine' ? 'mine' : 'other')
export const isDevice = (e: PEp) => e.kind !== 'gateway' || /^![0-9a-f]{8}$/i.test(e.ref_id)

/** Кога влиза трафикът на точката — с думи. */
export function Enters({ e, l }: { e: PEp; l?: LP }) {
  if (e.read_all) return <span className="nt-up">{t('nt.pt.all')}</span>
  if (e.trust_level <= 3) return <>{t('nt.pt.now')}</>
  if (e.trust_level === 7) return <span className="nt-dim">{t('nt.pt.never')}</span>
  if (!l || l.phase === 'none' || l.phase === 'list2') return <>{t('nt.pt.known')}</>
  if (l.reason === 'hold') return <>{t('nt.pt.hold')}</>
  return <>{l.next_at ? t(l.phase === 'listen' ? 'nt.pt.from' : 'nt.pt.l2from', { t: dateHhmm(new Date(l.next_at)) }) : t('nt.pt.manual')}</>
}

export function PointList({ me, eps: eps0, level, text, onText }: { me: PageProps['me']; eps: PEp[]; level: number | null; text: string; onText: (s: string) => void }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const L = useLive<{ points: LP[] }>('/v1/learning', { interval: 30_000 })
  const N = useLive<MonNet>('/v1/monitoring/network', { interval: 30_000 })
  const hm = useMemo(() => new Map((N.data?.nodes ?? []).filter((n) => n.g).map((n) => [n.id, n.g!.health !== 'down' && n.g!.health !== 'gone'])), [N.data])
  const eps = useMemo(() => eps0.map((e) => (e.kind === 'gateway' && hm.has(e.ref_id.toLowerCase()) ? { ...e, live: hm.get(e.ref_id.toLowerCase())! } : e)), [eps0, hm])
  const lm = useMemo(() => new Map((L.data?.points ?? []).map((p) => [p.id, p])), [L.data])
  const [shut, setShut] = useState<Record<string, boolean>>({}), [all, setAll] = useState(false), [pick, setPick] = useState<Set<string>>(new Set()), [to, setTo] = useState('4')
  const edit = can(me.perms, 'zones', 'configure'), s = text.trim().toLowerCase()
  const V = eps.filter((e) => isDevice(e) && (level == null || e.trust_level === level) && (!s || (e.name ?? '').toLowerCase().includes(s) || e.ref_id.toLowerCase().includes(s)))
  const junk = eps.filter((e) => !isDevice(e)).length
  const flip = (id: string) => { const n = new Set(pick); if (n.has(id)) n.delete(id); else n.add(id); setPick(n) }
  const apply = async () => { const lv = to === 'def' ? null : Number(to); if (!(await ask(t(lv == null ? 'nt.pt.bulk_def' : 'nt.pt.bulk_ask', { n: pick.size, l: lv ?? '', d: lv ? t(`pt.lv.d${lv}`) : '' })))) return; if (await run(() => api('/v1/net/points/level', { method: 'POST', body: JSON.stringify({ ids: [...pick], level: lv }) }), t('ui.saved'))) { setPick(new Set()); void liveStore.refresh('/v1/endpoints'); void L.refresh() } }
  return (
    <div className="nt">
      <div className="nt-row"><input className="nt-in" type="search" value={text} placeholder={t('pt.search')} aria-label={t('pt.search')} onChange={(e) => onText(e.target.value)} />{level != null && <button type="button" className="nt-btn on" onClick={() => navigate('/points', { replace: true, keepScroll: true })}>{t('nt.level', { l: level })} ✕</button>}
        {pick.size > 0 && <span className="nt-row"><b>{t('nt.pt.picked', { n: pick.size })}</b><select className="nt-in" value={to} aria-label={t('nt.c.level')} onChange={(e) => setTo(e.target.value)}>{[1, 2, 3, 4, 5, 6, 7].map((x) => <option key={x} value={x}>{x} · {t(`pt.lv.${x}`)}</option>)}<option value="def">{t('nt.pt.def')}</option></select><button type="button" className="nt-btn nt-btn--go" onClick={() => void apply()}>{t('nt.pt.move')}</button><button type="button" className="nt-btn" onClick={() => setPick(new Set())}>{t('ui.cancel')}</button></span>}
        <span className="nt-sp" />{junk > 0 && me.role === 'admin' && <Cleanup n={junk} />}</div>
      {!V.length ? <div className="nt-empty">{t('pt.empty')}</div> : <div className="nt-scroll"><table className="nt-table"><thead><tr>{edit && <th />}<th>{t('pt.col.point')}</th><th>{t('noc.state')}</th><th>{t('nt.own.q')}<HelpQ text={t('nt.own.h')} /></th><th>{t('nt.c.level')}<HelpQ text={t('nt.c.level_h')} /></th><th>{t('nt.pt.enters')}<HelpQ text={t('nt.pt.enters_h')} /></th><th className="r">{t('noc.packets')} 24 {t('noc.h')}</th><th className="r">{t('nt.gw.ch')}</th><th className="r">{t('pt.col.filters')}</th></tr></thead>
        <tbody>{SHELVES.map((k) => { const G = V.filter((e) => shelfOf(e) === k).sort((a, b) => Number(!!b.live) - Number(!!a.live) || (b.packets_24h ?? 0) - (a.packets_24h ?? 0)); if (!G.length) return null; const open = !shut[k], cap = all || s || k !== 'other' ? G.length : 25; return (
          <Fragment key={k}><tr className="grp"><td colSpan={9}><button type="button" className="nt-grp" aria-expanded={open} onClick={() => setShut({ ...shut, [k]: open })}>{open ? '▾' : '▸'} {t(`nt.pt.g.${k}`)} · {G.length}</button>{edit && k === 'other' && open && <button type="button" className="nt-dim" style={{ marginLeft: 18 }} onClick={() => setPick(new Set(G.map((e) => e.id)))}>{t('nt.pt.pick_all')}</button>}</td></tr>
            {open && G.slice(0, cap).map((e) => <tr key={e.id} className={`go${pick.has(e.id) ? ' on' : ''}`} onClick={() => navigate(`/points/${e.id}`)}>{edit && <td onClick={(x) => x.stopPropagation()}><input type="checkbox" style={{ width: 20, height: 20 }} checked={pick.has(e.id)} aria-label={t('nt.pt.pick', { n: e.name ?? e.ref_id })} onChange={() => flip(e.id)} /></td>}
              <td><Link to={`/points/${e.id}`}><b>{e.name ?? e.ref_id}</b></Link></td><td>{e.live == null ? <span className="nt-dim">{t('pt.st.unknown')}</span> : <UpDown up={e.live} dim={e.live || !e.last_seen ? undefined : ago(e.last_seen)} />}</td><td><OwnerTag o={e.owner ?? (k === 'suite' || e.zone === 'own' ? 'mine' : null)} /></td><td><b>{e.trust_level}</b> <span className="nt-dim">{t(`pt.lv.${e.trust_level}`)}</span></td><td><Enters e={e} l={lm.get(e.id)} /></td><td className="r">{n0(e.packets_24h)}</td><td className="r">{n0(e.channels_24h)}</td><td className="r">{(e.filters?.in ?? 0) + (e.filters?.out ?? 0) || '—'}</td></tr>)}
            {open && G.length > cap && <tr><td colSpan={9}><button type="button" className="nt-btn" onClick={() => setAll(true)}>{t('nt.gw.more', { n: G.length - cap })}</button></td></tr>}</Fragment>) })}</tbody></table></div>}{dialog}
    </div>)
}

function Cleanup({ n }: { n: number }) {
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const go = async () => {
    await run(async () => {
      const L = await api<{ id: string }[]>('/v1/net/points/cleanup')
      if (!L.length || !(await ask(<>{t('nt.pt.clean_ask', { n: L.length })}<br /><span className="nt-dim">{L.slice(0, 12).map((x) => x.id).join(', ')}{L.length > 12 ? ' …' : ''}</span></>))) return
      await api('/v1/net/points/cleanup', { method: 'POST', body: JSON.stringify({ ids: L.map((x) => x.id) }) }); void liveStore.refresh('/v1/endpoints')
    })
  }
  return <><button type="button" className="nt-btn" title={t('nt.pt.clean_h')} onClick={() => void go()}>{t('nt.pt.clean', { n })}</button>{dialog}</>
}

export interface Impact { level: number; points: number; read_all: number; stop: number; total: number; channels: { channel: string; n: number }[]; gateways: { id: string; name: string; n: number }[]; blocked_by: string[] }
/** „Какво ще стане“, ако нивото мине на „Спира наистина“. */
export function LevelImpact({ level }: { level: number }) {
  useLang()
  const q = useLive<Impact>(`/v1/net/levels/${level}/impact`, { interval: 60_000 }), d = q.data
  if (!d) return null
  return (
    <div className="nt"><div className={`nt-box nt-box--${d.stop ? 'warn' : 'ok'}`}><b>{t('nt.lk.will')}</b><span>{d.stop ? t('nt.pt.im', { n: n0(d.stop), t: n0(d.total) }) : t('nt.pt.im0')}{d.read_all > 0 && ` ${t('nt.pt.im_all', { n: d.read_all })}`}</span>
      {d.channels.length > 0 && <span>{t('nt.pt.im_ch')}: {d.channels.slice(0, 8).map((c) => `#${c.channel} (${n0(c.n)})`).join(', ')}</span>}{d.gateways.length > 0 && <span>{t('nt.pt.im_gw')}: {d.gateways.slice(0, 6).map((g) => `${g.name} (${n0(g.n)})`).join(', ')}</span>}
      {d.stop > 0 && d.blocked_by.some((c) => c !== '_other') && <span className="nt-down">{t('nt.pt.im_lock', { c: d.blocked_by.filter((c) => c !== '_other').map((c) => `#${c}`).join(', ') })}</span>}</div></div>)
}

/** Познати канали наведнъж: отмяташ и добавяш в списък 1 или 2. */
export function ChannelPick({ me }: { me: PageProps['me'] }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const q = useLive<{ channel: string; packets: number; gateways: number; list: number | null; public: boolean }[]>('/v1/net/channels', { interval: 60_000 })
  const [sel, setSel] = useState<Set<string>>(new Set()), [all, setAll] = useState(false)
  const adm = can(me.perms, 'zones', 'configure')
  const L = (q.data ?? []).filter((c) => c.channel !== '_other'), V = all ? L : L.slice(0, 20)
  const flip = (c: string) => { const n = new Set(sel); if (n.has(c)) n.delete(c); else n.add(c); setSel(n) }
  const put = async (list: number, ch = [...sel]) => { if (list && !(await ask(t(`nt.ch.ask${list}`, { c: ch.join(', ') })))) return; if (await run(() => api('/v1/net/channels', { method: 'POST', body: JSON.stringify({ channels: ch, list }) }), t('ui.saved'))) { setSel(new Set()); void q.refresh(); void liveStore.refresh('/v1/learning'); void liveStore.refresh('/v1/known-channels') } }
  return (
    <div className="nt">
      {adm && <div className="nt-row"><button type="button" className="nt-btn" onClick={() => setSel(new Set(L.filter((c) => !c.list && c.packets > 0).map((c) => c.channel)))}>{t('nt.ch.active')}</button><button type="button" className="nt-btn" onClick={() => setSel(new Set(L.filter((c) => !c.list && c.public).map((c) => c.channel)))}>{t('nt.ch.pub')}</button><span className="nt-sp" />{sel.size > 0 && <><b>{t('nt.pt.picked', { n: sel.size })}</b><button type="button" className="nt-btn nt-btn--go" onClick={() => void put(1)}>{t('nt.ch.to1')}</button><button type="button" className="nt-btn nt-btn--go" onClick={() => void put(2)}>{t('nt.ch.to2')}</button><button type="button" className="nt-btn" onClick={() => void put(0)}>{t('nt.ch.to0')}</button></>}</div>}
      <div className="nt-scroll"><table className="nt-table"><thead><tr>{adm && <th />}<th>{t('noc.channel')}</th><th>{t('nt.ch.list')}<HelpQ text={t('nt.ch.list_h')} /></th><th>{t('nt.ch.key')}<HelpQ text={t('nt.ch.key_h')} /></th><th className="r">{t('nt.ch.pk')}</th><th className="r">{t('nt.tr.gws')}</th></tr></thead>
        <tbody>{V.map((c) => <tr key={c.channel} className={sel.has(c.channel) ? 'on' : ''}>{adm && <td><input type="checkbox" style={{ width: 20, height: 20 }} checked={sel.has(c.channel)} aria-label={`#${c.channel}`} onChange={() => flip(c.channel)} /></td>}<td><b>#{c.channel}</b></td><td>{c.list ? <span className="nt-tag nt-tag--live">{t('nt.ch.l', { n: c.list })}</span> : <span className="nt-dim">{t('nt.ch.unknown')}</span>}</td><td>{c.public ? 'AQ==' : '—'}</td><td className="r">{n0(c.packets)}</td><td className="r">{c.gateways || '—'}</td></tr>)}</tbody></table></div>
      {L.length > V.length && <div><button type="button" className="nt-btn" onClick={() => setAll(true)}>{t('nt.gw.more', { n: L.length - V.length })}</button></div>}{dialog}
    </div>)
}
