/* Готовите блокове на таблото: данните и функциите са общи за NOC и Метро, рисунката се подава отвън или е на облика. */
import { useState } from 'react'
import type { ComponentType, CSSProperties, ReactNode } from 'react'
import { useLive } from '../../../core/live'
import type { MonNet, MonNode } from '../../../core/mon'
import { can } from '../../../core/perms'
import { Link, navigate } from '../../../core/router'
import { getLang, t, useLang } from '../../../i18n'
import type { Me } from '../../../core/types'
import { EntityChip } from '../../../components/kit'
import { Gauge } from '../charts'
import { hhmm, kfmt } from '../fmt'
import { ago } from '../pano/util'
import { OwnerBox } from '../net/Gateways'
import { progName } from '../net/NetTree'
import type { Owner } from '../../../core/net'
import { useBaseline } from '../../noc/data'
import { compare, shareLimits, week2week, weekdays } from './calc'

/* ---------- дял спряно: едни и същи граници в двата облика ---------- */
export const useShareLimits = () => shareLimits(useBaseline())
export interface Slice { key: string; label: string; value: number; color: string }
/** Спрените: колко от 100 и коя защита ги спира. „Таблица“ разширява; иначе всичко е на един ред. */
export function Stopped({ share, ghost, slices, total, chart, onOpen }: { share: number | null; ghost?: number | null; slices: Slice[]; total: number; chart?: ReactNode; onOpen: () => void }) {
  const [tab, setTab] = useState(false), L = useShareLimits(), S = slices.filter((s) => s.value > 0), sum = S.reduce((a, s) => a + s.value, 0) || 1
  const list = (n: number) => <ul className="db-who">{S.slice(0, n).map((s) => <li key={s.key}><i style={{ background: s.color }} /><span>{s.label}</span><b>{n > 5 ? `${s.value.toLocaleString()} · ` : ''}{Math.round((s.value / sum) * 100)} %</b></li>)}</ul>
  return (
    <div className="db">
      <div className="db-row"><span>{share == null ? t('noc.d.gauge.say0') : t('noc.d.gauge.say', { n: Math.round(share), w: `${L.warn}%`, b: `${L.bad}%` })}</span><span className="db-sp" />{S.length > 0 && <button type="button" className={`db-btn${tab ? ' on' : ''}`} aria-pressed={tab} onClick={() => setTab(!tab)}>{t('noc.viz.table')}</button>}</div>
      <div className={`db-split${tab || !chart ? ' tab' : ''}`}><Gauge title="" sentence="" value={share} ghost={ghost} warnAt={L.warn} badAt={L.bad} size={190} onClick={onOpen} />
        {tab || !chart ? list(18) : <><div>{chart}</div>{list(5)}</>}</div>
      {!S.length && total === 0 && <span className="db-dim">{t('db.stop0')}</span>}
    </div>)
}

/** Три изгледа в едно поле: избраният е голям, другите два стоят малки до него. */
export function Trio({ id, views }: { id: string; views: { id: string; label: string; say?: string; big: () => ReactNode; small: () => ReactNode }[] }) {
  const [v, setV] = useState(() => { try { return localStorage.getItem(`mg.trio.${id}`) ?? views[0].id } catch { return views[0].id } })
  const cur = views.find((x) => x.id === v) ?? views[0], go = (k: string) => { setV(k); try { localStorage.setItem(`mg.trio.${id}`, k) } catch { /* без памет */ } }
  return <div className="db-trio"><div className="db" key={cur.id}><b>{cur.label}</b>{cur.big()}</div><div className="db-trio__s">{views.filter((x) => x !== cur).map((x) => <button key={x.id} type="button" className="db-mini" title={t('db.trio')} onClick={() => go(x.id)}><b>{x.label}</b><div aria-hidden="true">{x.small()}</div></button>)}</div></div>
}

/* ---------- история ---------- */
export interface HPt { t: string; packets: number; copies?: number; blocked?: number; down?: { seconds: number; bridges: string[] } | null }
export interface Hist { period: '24h' | '30d' | '365d'; bucket: 'hour' | 'day'; points: HPt[]; prev: (number | null)[] | null; raw_from: string | null; ports?: { portnum: number; packets: number }[]; channels?: { channel: string; packets: number }[] }
export interface HistDraw { pts: HPt[]; prev: (number | null)[] | null; bucket: 'hour' | 'day'; tip: (i: number | null) => void; open: (i: number) => void; can: (i: number) => boolean }
const PER = ['24h', '30d', '365d'] as const
export const portLabel = (n: number): string => { if (n === -1) return t('db.enc'); const k = `noc.port.${n}`, v = t(k); return v === k ? `#${n}` : v }
export function History({ Draw, Week, onDay }: { Draw: ComponentType<HistDraw>; /** средно по дни от седмицата, рисунка на облика */ Week: ComponentType<{ v: number[] }>; onDay: (from: number, to: number) => void }) {
  useLang()
  const [p, setP] = useState<(typeof PER)[number]>(() => { try { const v = localStorage.getItem('mg.dash.period'); return (PER as readonly string[]).includes(v ?? '') ? v as '30d' : '30d' } catch { return '30d' } })
  const [at, setAt] = useState<number | null>(null)
  const q = useLive<Hist>(`/v1/history/network?period=${p}`, { interval: p === '24h' ? 60_000 : 300_000 }), d = q.data, pts = d?.points ?? []
  const pick = (x: (typeof PER)[number]) => { setP(x); setAt(null); try { localStorage.setItem('mg.dash.period', x) } catch { /* без памет */ } }
  const sum = pts.reduce((a, x) => a + x.packets, 0), best = pts.reduce((b, x, i) => (x.packets > (pts[b]?.packets ?? -1) ? i : b), 0), c = compare(pts.map((x) => x.packets), d?.prev ?? null)
  const w = d?.bucket === 'hour' ? 3600e3 : 86400e3, name = (i: number) => { const x = new Date(pts[i].t); return d?.bucket === 'hour' ? hhmm(x) : x.toLocaleDateString(getLang() === 'bg' ? 'bg-BG' : 'en-GB', { day: 'numeric', month: 'long', weekday: 'short', timeZone: 'UTC' }) }
  const ok = (i: number) => !!d?.raw_from && Date.parse(pts[i].t) + w > Date.parse(d.raw_from) && pts[i].packets > 0
  const x = at != null ? pts[at] : null
  const day = d?.bucket === 'day' && sum > 0, on = pts.slice(0, -1).filter((o) => o.packets > 0), w2 = week2week(pts.map((o) => o.packets)), blk = pts.reduce((a, o) => a + (o.blocked ?? 0), 0), dn = pts.reduce((a, o) => a + (o.down?.seconds ?? 0), 0), dd = pts.filter((o) => o.down).length
  return (
    <div className="db db-hist">
      <div className="db-row"><span className="db-row" role="tablist" aria-label={t('hist.switch')}>{PER.map((k) => <button key={k} type="button" role="tab" aria-selected={k === p} className={`db-btn${k === p ? ' on' : ''}`} onClick={() => pick(k)}>{t(`hist.p.${k}`)}</button>)}</span>
        <span className="db-tip">{!d ? '' : x ? `${name(at!)}: ${x.packets.toLocaleString()} ${t('db.pk')}${x.blocked ? ` · ${t('db.stopped', { n: x.blocked.toLocaleString() })}` : ''}${x.down ? ` · ${t('db.down', { b: x.down.bridges.join(', '), m: Math.max(1, Math.round(x.down.seconds / 60)) })}` : ''}${ok(at!) ? ` · ${t('db.click')}` : ''}`
          : `${t('hist.say', { n: kfmt(sum), p: t(`hist.p.${p}.long`) })} ${sum ? t(d.bucket === 'hour' ? 'db.best_h' : 'db.best', { d: name(best), n: kfmt(pts[best].packets) }) : ''}${c != null ? ` ${t(c >= 0 ? 'db.more' : 'db.less', { n: Math.abs(c) })}` : p === '30d' ? ` ${t('db.noprev')}` : ''}`}</span></div>
      {!d ? <div className="db-dim">{t('hist.loading')}</div> : !sum ? <div className="db-dim">{t('hist.empty')}</div>
        : <Draw pts={pts} prev={d.prev} bucket={d.bucket} tip={setAt} can={ok} open={(i) => { if (ok(i)) { const a = Date.parse(pts[i].t); onDay(a, Math.min(Date.now(), a + w)) } }} />}
      {day && <div className="db-facts"><div><b>{kfmt(on.length ? on.reduce((a, o) => a + o.packets, 0) / on.length : 0)}</b><small>{t('db.f_avg')}</small></div><div><b style={{ color: w2 == null ? undefined : w2 >= 0 ? 'var(--status-success)' : 'var(--status-warning)' }}>{w2 == null ? '—' : `${w2 >= 0 ? '▲ +' : '▼ '}${w2} %`}</b><small>{t('db.f_week')}</small></div><div><b>{kfmt(blk)}</b><small>{t('db.f_stop')}</small></div><div><b style={{ color: dn ? 'var(--status-danger)' : undefined }}>{dn ? t('db.f_down_v', { h: Math.max(1, Math.round(dn / 3600)), d: dd }) : '0'}</b><small>{t('db.f_down')}</small></div><div><Week v={weekdays(pts)} /><small>{t('db.f_wd')}</small></div></div>}
      {d && <div className="db-row">{(d.ports ?? []).slice(0, 6).map((o) => <span key={o.portnum}><b>{portLabel(o.portnum)}</b> <span className="db-dim">{kfmt(o.packets)}</span></span>)}<span className="db-sp" />{(d.channels ?? []).filter((o) => o.channel !== '?').slice(0, 5).map((o) => <Link key={o.channel} to={`/packets?channel=${encodeURIComponent(o.channel)}`} className="db-ch"><b>#{o.channel}</b> <span className="db-dim">{kfmt(o.packets)}</span></Link>)}</div>}
    </div>)
}

/* ---------- нови гейтове ---------- */
type Ep = { id: string; kind: string; ref_id: string; trust_level: number; owner: Owner | null; account: string; channels_24h: number | null; read_all: boolean }
const useNet = () => useLive<MonNet>('/v1/monitoring/network', { interval: 15_000 })
/** Чути за първи път през последната седмица, за които още не е казано чии са. */
export function NewGateways({ me, max = 10 }: { me: Me; max?: number }) {
  useLang()
  const net = useNet(), see = can(me.perms, 'zones', 'view'), eps = useLive<{ endpoints: Ep[] }>(see ? '/v1/endpoints' : null, { interval: 30_000 }), [open, setOpen] = useState<string | null>(null)
  if (!net.data || (see && !eps.data)) return <div className="db-dim">{t('ui.loading')}</div>
  const em = new Map((eps.data?.endpoints ?? []).filter((e) => e.kind === 'gateway').map((e) => [e.ref_id.toLowerCase(), e])), week = Date.now() - 7 * 86400e3
  const L = net.data.nodes.filter((n) => n.g && !n.mine && !n.suite && n.first && Date.parse(n.first) > week && !em.get(n.id)?.owner).sort((a, b) => b.g!.packets - a.g!.packets || b.g!.behind - a.g!.behind)
  const edit = can(me.perms, 'zones', 'configure') && can(me.perms, 'accounts', 'configure'), cur = open ? em.get(open) : null
  return (
    <div className="db">
      {!L.length ? <span className="db-dim">{t('db.new0')}</span> : <div className="db-two">{L.slice(0, max).map((n) => { const e = em.get(n.id); return (
        <div key={n.id} className="db-li"><span className="db-n"><EntityChip kind="gateway" id={n.id} name={n.name} /></span><span className="db-dim">{t('db.new_row', { a: ago(n.first), p: kfmt(n.g!.packets) })}</span>{edit && e && <button type="button" className={`db-btn${open === n.id ? ' on' : ''}`} aria-expanded={open === n.id} onClick={() => setOpen(open === n.id ? null : n.id)}>{t('nt.own.q')}</button>}</div>) })}</div>}
      {cur && <OwnerBox ep={cur} name={L.find((n) => n.id === open)?.name ?? open!} onClose={() => setOpen(null)} />}
      {L.length > max && <Link to="/points">{t('qz.more', { n: L.length - max })} →</Link>}
    </div>)
}

/* ---------- моята мрежа ---------- */
const up = (n: MonNode) => n.g!.health !== 'down' && n.g!.health !== 'gone'
export function MyNet({ max = 12 }: { max?: number }) {
  useLang()
  const d = useNet().data
  if (!d) return <div className="db-dim">{t('ui.loading')}</div>
  const G = d.nodes.filter((n) => n.g && (n.mine || n.suite)).sort((a, b) => Number(up(a)) - Number(up(b)) || b.g!.packets - a.g!.packets), P = d.suites ?? []
  if (!G.length && !P.length) return <div className="db-line"><span className="db-dim">{t('sc.none')}</span><Link to="/points">{t('sc.mark')} →</Link></div>
  const row = (k: string, ok: boolean, name: ReactNode, note: string, last: string | null | undefined, to?: string) => <div key={k} className="db-li" style={to ? { cursor: 'pointer' } as CSSProperties : undefined} onClick={to ? () => navigate(to) : undefined}><b className={ok ? 'db-up' : 'db-down'}>{ok ? 'UP' : 'DOWN'}</b><span className="db-n">{name}</span><span className="db-dim">{note}{last ? ` · ${ago(last)}` : ''}</span></div>
  return (
    <div className="db"><div className="db-row"><b>{t('db.my_n', { u: G.filter(up).length + P.filter((p) => p.up).length, n: G.length + P.length })}</b></div>
      <div className="db-two">{P.map((p) => row(p.id, p.up, <><b>{progName(p.product)}</b> · {p.name}</>, t('db.radios', { n: G.filter((g) => g.g!.sid === p.id).length }), p.last))}{G.slice(0, max).map((n) => row(n.id, up(n), <EntityChip kind="gateway" id={n.id} name={n.name} />, t('db.behind', { n: n.g!.behind }), n.g!.last, `/gateways?gw=${encodeURIComponent(n.id)}`))}</div>
      {G.length > max && <Link to="/gateways">{t('qz.more', { n: G.length - max })} →</Link>}</div>)
}
