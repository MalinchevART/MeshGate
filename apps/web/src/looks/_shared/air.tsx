/* „Кой пречи“ (Мониторинг → Кой пречи): досиетата на измервателния уред, общи за облиците.
 *  RolesPanel    — кой рутер пречи: докъде стигат пакетите през ретранслатора и без него;
 *  KeystonePanel — какво губиш, ако възел падне: кой изчезва, когато той мълчи;
 *  FingerPanel   — радио-отпечатък: звучи ли възелът като себе си (без да се казва къде е чут);
 *  CollisionsPanel — кой кого заглушава при кой гейт;
 *  WitnessPanel  — гейтовете се проверяват един друг;
 *  BeaconsPanel  — маяци: кой мълчи, чии пакети се губят, кой гейт е оглушал;
 *  ChorusPanel   — възли в хор; PowerPanel — спрян ток (без имена на възли); SpillPanel — изливане от интернет в ефира;
 *  NodeReachPanel, SendAdvice — през кой гейт да се изпрати (съвет, нищо не избира сам).
 * С `id` показват само този възел (страницата на възела). Имената идват готови от API-то. */
import { useState } from 'react'
import { copyText } from '../../core/copy'
import { useLive } from '../../core/live'
import { navigate } from '../../core/router'
import { getLang, t, useLang } from '../../i18n'
import { hhmm } from './fmt'
import { HelpQ } from './help'
import './measure.css'
import './air.css'

export type Lab = { id: string; title: string }
const bgl = () => getLang() === 'bg'
export const n1 = (x: number | null | undefined) => (x == null ? '—' : x.toFixed(1).replace('.', bgl() ? ',' : '.'))
export const pc = (x: number) => `${Math.round(x * 100)}\u00a0%`
const nf = (x: number) => x.toLocaleString(bgl() ? 'bg-BG' : 'en-GB')
const name = (l: Lab) => (l.title === l.id ? l.id : `${l.title} (${l.id})`)

export function NodeLink({ l, gw }: { l: Lab; gw?: boolean }) {
  const to = `/${gw ? 'gateways' : 'nodes'}/${encodeURIComponent(l.id)}`
  return <a href={to} className="ms-link" title={l.id} onClick={(e) => { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); navigate(to) }}>{l.title}</a>
}

function Copy({ text, label }: { text: string; label?: string }) {
  const [st, setSt] = useState<'' | 'ok' | 'no'>('')
  return <button type="button" className="air-btn" onClick={async () => { setSt((await copyText(text)) ? 'ok' : 'no'); setTimeout(() => setSt(''), 2500) }}>
    {st === 'ok' ? `✓ ${t('ui.copied')}` : st === 'no' ? t('ui.copy_no') : label ?? t('air.copy')}</button>
}

function State({ r, empty, at, one, none }: { r: { error?: any }; empty: boolean; at?: string | null; one?: boolean; none?: string }) {
  if (r.error) return <p className="ms-bad">{String(r.error.message ?? r.error)}</p>
  if (at === undefined) return <p className="ms-dim">{t('ui.loading')}</p>
  if (at === null) return <p className="ms-dim">{t('air.not_yet')}</p>
  return empty ? <p className="ms-dim">{t(none ?? (one ? 'air.none1' : 'air.none'))}</p> : null
}

function Pick<K extends string>({ value, set, opts }: { value: K; set: (k: K) => void; opts: [K, string, number][] }) {
  return <div className="ms-seg" role="group">{opts.map(([k, l, n]) => <button key={k} type="button" className={value === k ? 'on' : ''} aria-pressed={value === k} onClick={() => set(k)}>{l} · {n}</button>)}</div>
}

/* ---------- кой рутер пречи ---------- */
type RV = 'hurts' | 'helps' | 'neutral' | 'few'
export type Role = {
  subject: string; identified: boolean; node: Lab | null; candidates: Lab[]; role_name: string | null; is_router: boolean
  packets: number; sources: number; gateways: number; share: number; reach_with: number | null; reach_without: number | null
  extra_hops: number | null; verdict: RV; level: 'suspect' | 'likely' | 'sure' | null
}
type RolesData = { items: Role[]; computed_at: string | null; min_packets: number; min_hours: number; min_sources: number; meta: { relayed: number; relay_known: number; window_days: number } | null }

const adviceKey = (r: Role) => (r.is_router ? 'router' : r.role_name ? 'client' : 'unknown')

export function RoleRow({ r }: { r: Role }) {
  const mx = Math.max(r.reach_with ?? 0, r.reach_without ?? 0, 1)
  const bar = (k: 'with' | 'without', v: number | null) => <div className="air-bar"><span>{t(`air.r.${k}`)}</span><div><i className={k === 'with' ? `air-f--${r.verdict}` : ''} style={{ width: `${((v ?? 0) / mx) * 100}%` }} /></div><b>{n1(v)}</b></div>
  // „без разлика“ се казва само ако числата наистина са близки; иначе разликата не е еднаква при всички възли
  const unsure = r.verdict === 'neutral' && r.reach_with != null && r.reach_without != null && Math.abs(r.reach_with - r.reach_without) > 0.15 * r.reach_without
  const vars = { n: r.node ? name(r.node) : '', role: r.role_name ?? '?', s: pc(r.share), k: r.sources, a: n1(r.reach_with), b: n1(r.reach_without) }
  return (
    <article className={`air-row air-row--${r.verdict}`} data-subject={r.subject}>
      <div className="air-who">
        <strong>{r.node ? <NodeLink l={r.node} /> : t('air.r.one_of', { b: r.subject.slice(5) })}</strong>
        {r.node ? <small>{r.role_name ?? t('air.role_unknown')}</small>
          : <small>{r.candidates.length ? r.candidates.slice(0, 6).map((c, i) => <span key={c.id}>{i > 0 && ', '}<NodeLink l={c} /></span>) : t('air.r.nobody')}{r.candidates.length > 6 && ` +${r.candidates.length - 6}`}</small>}
        <span className={`air-tag air-tag--${r.verdict}`}>{t(unsure ? 'air.r.unsure' : `air.r.v.${r.verdict}`)}{r.level && ` — ${t(`air.lvl.${r.level}`)}`}</span>
      </div>
      <div className="air-mid">{r.reach_with != null ? <>{bar('with', r.reach_with)}{bar('without', r.reach_without)}</> : <span className="ms-dim">{t('air.r.no_cmp')}</span>}</div>
      <div className="air-txt">
        <p>{r.verdict === 'few' ? t('air.r.few', { p: nf(r.packets), k: r.sources }) : t(unsure ? 'air.r.t.unsure' : `air.r.t.${r.verdict}`, vars)}
          {r.verdict !== 'few' && r.extra_hops != null && Math.abs(r.extra_hops) >= 0.3 && ` ${t(r.extra_hops > 0 ? 'air.r.longer' : 'air.r.shorter', { h: n1(Math.abs(r.extra_hops)) })}`}</p>
        <small className="ms-dim">{t('air.r.basis', { p: nf(r.packets), k: r.sources, g: r.gateways })}</small>
        {r.verdict === 'hurts' && r.node && <p className="air-do"><b>{t(`air.r.do.${adviceKey(r)}`)}</b> <Copy text={t(`air.r.msg.${adviceKey(r)}`, vars)} /></p>}
      </div>
    </article>)
}

export function RolesPanel({ id }: { id?: string }) {
  useLang()
  const r = useLive<any>(`/v1/measure/roles${id ? `?node=${encodeURIComponent(id)}` : ''}`, { interval: 300_000 })
  const d: RolesData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? []
  const cnt = (v: RV) => all.filter((x) => x.verdict === v).length
  const [f, setF] = useState<RV | 'judged'>('judged')
  const list = id ? all : all.filter((x) => (f === 'judged' ? x.verdict !== 'few' : x.verdict === f))
  const m = d?.meta
  const sus = all.filter((x) => x.level === 'suspect').length, bad = cnt('hurts') - sus   // съмнението не е присъда
  return (
    <div className="ms air">
      {!id && all.length > 0 && <>
        <p className="ms-sentence"><b>{bad ? t('air.r.lead', { n: bad, m: all.length - cnt('few') }) : t('air.r.lead0', { m: all.length - cnt('few') })}{sus > 0 && ` ${t('air.r.lead_s', { n: sus })}`}</b></p>
        <Pick value={f} set={setF} opts={[['judged', t('air.r.f.judged'), all.length - cnt('few')], ['hurts', t('air.r.v.hurts'), cnt('hurts')], ['helps', t('air.r.v.helps'), cnt('helps')], ['neutral', t('air.r.v.neutral'), cnt('neutral')], ['few', t('air.r.v.few'), cnt('few')]]} />
      </>}
      <State r={r} empty={list.length === 0} at={d ? d.computed_at : undefined} one={!!id} />
      {list.map((x) => <RoleRow key={x.subject} r={x} />)}
      {!id && m && m.relayed > 0 && <p className="ms-note">{t('air.r.note', { d: m.window_days, a: nf(m.relay_known), b: nf(m.relayed), p: d!.min_packets, h: d!.min_hours, k: d!.min_sources })}</p>}
    </div>)
}

/* ---------- какво губиш, ако възел падне ---------- */
type KV = 'key' | 'path' | 'safe' | 'few'
export type Key = {
  subject: string; node: Lab; role_name: string | null; is_router: boolean; episodes: number; down_hours: number; tested: number; kept: number
  together: number; carries: number; verdict: KV; lost: { node: Lab; episodes: number; lost: number; via: number }[]; longer: { node: Lab; hops: number }[]
}
type KeyData = { items: Key[]; computed_at: string | null; min_episodes: number; meta: { days?: number; hours: number; window_days: number } | null }

export function KeyRow({ k, open0 }: { k: Key; open0: boolean }) {
  const [open, setOpen] = useState(open0)
  const has = k.lost.length + k.longer.length > 0
  return (
    <article className={`air-row air-row--${k.verdict === 'key' ? 'hurts' : k.verdict === 'path' ? 'neutral' : k.verdict === 'safe' ? 'helps' : 'few'}`} data-subject={k.subject}>
      <div className="air-who"><strong><NodeLink l={k.node} /></strong><small>{k.role_name ?? t('air.role_unknown')}</small>
        <span className={`air-tag air-tag--${k.verdict === 'key' ? 'hurts' : k.verdict === 'safe' ? 'helps' : k.verdict}`}>{t(`air.k.v.${k.verdict}`)}</span></div>
      <div className="air-nums">
        <div><b className={k.lost.length ? 'ms-bad' : ''}>{k.verdict === 'few' ? '—' : k.lost.length}</b><small>{t('air.k.lost')}</small></div>
        <div><b className={k.longer.length ? 'ms-warn' : ''}>{k.verdict === 'few' ? '—' : k.longer.length}</b><small>{t('air.k.longer')}</small></div>
        <div><b>{k.episodes}</b><small>{t('air.k.eps')}</small></div>
      </div>
      <div className="air-txt">
        <p>{t(`air.k.t.${k.verdict}`, { a: k.lost.length, b: k.longer.length, e: k.episodes, h: k.down_hours, c: k.carries, n: k.tested })}</p>
        {k.together > 0 && <small className="ms-dim">{t('air.k.together', { n: k.together })}</small>}
        {has && <button type="button" className="air-btn" aria-expanded={open} onClick={() => setOpen(!open)}>{t(open ? 'air.k.hide' : 'air.k.show')}</button>}
        {open && k.lost.length > 0 && <p>{t('air.k.lost_l')} {k.lost.map((x, i) => <span key={x.node.id}>{i > 0 && ', '}<NodeLink l={x.node} /> <small className="ms-dim">{t('air.k.times', { a: x.lost, b: x.episodes })}</small></span>)}</p>}
        {open && k.longer.length > 0 && <p>{t('air.k.longer_l')} {k.longer.map((x, i) => <span key={x.node.id}>{i > 0 && ', '}<NodeLink l={x.node} /> <small className="ms-dim">{t('air.k.hops', { h: n1(x.hops) })}</small></span>)}</p>}
      </div>
    </article>)
}

export function KeystonePanel({ id }: { id?: string }) {
  useLang()
  const r = useLive<any>(`/v1/measure/keystone${id ? `?node=${encodeURIComponent(id)}` : ''}`, { interval: 300_000 })
  const d: KeyData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? []
  const cnt = (v: KV) => all.filter((x) => x.verdict === v).length
  const [f, setF] = useState<KV | 'judged'>('judged')
  const list = id ? all : all.filter((x) => (f === 'judged' ? x.verdict !== 'few' : x.verdict === f))
  const top = all.find((x) => x.verdict === 'key')
  return (
    <div className="ms air">
      {!id && all.length > 0 && <>
        <p className="ms-sentence"><b>{top ? t('air.k.lead', { n: top.node.title, k: top.lost.length }) : t('air.k.lead0')}</b></p>
        <Pick value={f} set={setF} opts={[['judged', t('air.r.f.judged'), all.length - cnt('few')], ['key', t('air.k.v.key'), cnt('key')], ['path', t('air.k.v.path'), cnt('path')], ['safe', t('air.k.v.safe'), cnt('safe')], ['few', t('air.k.v.few'), cnt('few')]]} />
      </>}
      <State r={r} empty={list.length === 0} at={d ? d.computed_at : undefined} one={!!id} />
      {list.map((x, i) => <KeyRow key={x.subject} k={x} open0={!!id || i === 0} />)}
      {!id && d?.meta && <p className="ms-note">{t('air.k.note', { d: n1(d.meta.days ?? 0), e: d.min_episodes })}</p>}
    </div>)
}

/* ---------- радио-отпечатък ---------- */
type FV = 'two' | 'moved' | 'same' | 'mobile' | 'few'
export type Finger = { subject: string; node: Lab; packets: number; judged: number; gateways: number; odd: number; odd_db: number | null; usual_db: number | null; last_odd: string | null; verdict: FV; level: 'suspect' | 'likely' | null }
type FingerData = { items: Finger[]; computed_at: string | null; meta: { window_days: number; min_gateways: number; min_packets: number } | null }
const F_TONE: Record<FV, string> = { two: 'hurts', moved: 'neutral', same: 'helps', mobile: 'few', few: 'few' }

export function FingerRow({ x }: { x: Finger }) {
  const o = x.judged ? x.odd / x.judged : 0
  return (
    <article className={`air-row air-row--${F_TONE[x.verdict]}`} data-subject={x.subject}>
      <div className="air-who"><strong><NodeLink l={x.node} /></strong>
        <span className={`air-tag air-tag--${F_TONE[x.verdict]}`}>{t(`air.f.v.${x.verdict}`)}{x.level && ` — ${t(`air.lvl.${x.level}`)}`}</span></div>
      <div className="air-mid">{x.verdict === 'few' ? <span className="ms-dim">{t('air.f.need', { g: x.gateways, p: nf(x.packets) })}</span> : <>
        <div className="air-bar"><span>{t('air.f.usual')}</span><div><i className="air-f--helps" style={{ width: `${(1 - o) * 100}%` }} /></div><b>{nf(x.judged - x.odd)}</b></div>
        <div className="air-bar"><span>{t('air.f.odd')}</span><div><i className="air-f--hurts" style={{ width: `${o * 100}%` }} /></div><b>{nf(x.odd)}</b></div></>}</div>
      <div className="air-txt"><p>{t(`air.f.t.${x.verdict}`, { a: nf(x.odd), b: nf(x.judged), d: n1(x.odd_db), u: n1(x.usual_db) })}</p>
        {x.last_odd && x.verdict !== 'same' && <small className="ms-dim">{t('air.f.last', { t: new Date(x.last_odd).toLocaleString(bgl() ? 'bg-BG' : 'en-GB', { dateStyle: 'short', timeStyle: 'short' }) })}</small>}
        {x.verdict === 'two' && <p className="air-do"><a className="air-btn" href={`/packets?from=${encodeURIComponent(x.subject)}`} onClick={(e) => { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); navigate(`/packets?from=${encodeURIComponent(x.subject)}`) }}>{t('air.f.pk')}</a></p>}</div>
    </article>)
}

export function FingerPanel({ id }: { id?: string }) {
  useLang()
  const r = useLive<any>(`/v1/measure/fingerprint${id ? `?node=${encodeURIComponent(id)}` : '?limit=1000'}`, { interval: 300_000 })
  const d: FingerData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? []
  const cnt = (v: FV) => all.filter((x) => x.verdict === v).length
  const [f, setF] = useState<FV | 'look'>('look')
  const look = (x: Finger) => x.verdict === 'two' || x.verdict === 'moved'
  const list = id ? all : all.filter((x) => (f === 'look' ? look(x) : x.verdict === f))
  return (
    <div className="ms air">
      {!id && all.length > 0 && <>
        <p className="ms-sentence"><b>{cnt('two') ? t('air.f.lead', { n: cnt('two') }) : t('air.f.lead0', { n: all.length - cnt('few') - cnt('mobile') })}</b></p>
        <Pick value={f} set={setF} opts={[['look', t('air.f.look'), all.filter(look).length], ...(['two', 'moved', 'same', 'mobile', 'few'] as FV[]).map((v): [FV, string, number] => [v, t(`air.f.v.${v}`), cnt(v)])]} />
      </>}
      <State r={r} empty={list.length === 0} at={d ? d.computed_at : undefined} one={!!id} none={id ? 'air.f.none1' : f === 'look' ? 'air.f.none' : undefined} />
      {list.slice(0, 60).map((x) => <FingerRow key={x.subject} x={x} />)}
      {list.length > 60 && <p className="ms-dim">{t('air.more', { n: list.length - 60 })}</p>}
      {!id && d?.meta && <p className="ms-note">{t('air.f.note', { d: d.meta.window_days, g: d.meta.min_gateways, p: d.meta.min_packets })}</p>}
    </div>)
}

/* ---------- кой кого заглушава ---------- */
export type Jam = { subject: string; gateway: Lab; node: Lab; near: number; near_missed: number; loss_near: number; loss_usual: number; level: 'suspect' | 'likely'; victims: { node: Lab; missed: number; of: number }[] }
type JamData = { items: Jam[]; computed_at: string | null; meta: { time_ok: boolean; spread_s: number | null; max_spread_s: number; pairs_checked: number; pairs_few: number; min_near: number; window_days: number } | null }

export function JamRow({ x }: { x: Jam }) {
  const bar = (k: 'near' | 'usual', v: number) => <div className="air-bar"><span>{t(`air.c.${k}`)}</span><div><i className={k === 'near' ? 'air-f--hurts' : ''} style={{ width: `${v * 100}%` }} /></div><b>{pc(v)}</b></div>
  return (
        <article className="air-row air-row--hurts" data-subject={x.subject}>
          <div className="air-who"><strong><NodeLink l={x.node} /></strong><small>{t('air.c.at')} <NodeLink l={x.gateway} gw /></small><span className="air-tag air-tag--hurts">{t('air.c.v')} — {t(`air.lvl.${x.level}`)}</span></div>
          <div className="air-mid">{bar('near', x.loss_near)}{bar('usual', x.loss_usual)}</div>
          <div className="air-txt"><p>{t('air.c.t', { g: x.gateway.title, n: x.node.title, a: pc(x.loss_near), b: pc(x.loss_usual) })}</p>
            <p>{t('air.c.vict')} {x.victims.map((v, i) => <span key={v.node.id}>{i > 0 && ', '}<NodeLink l={v.node} /> <small className="ms-dim">{t('air.c.of', { a: v.missed, b: v.of })}</small></span>)}</p>
            <p className="air-do"><b>{t('air.c.do')}</b></p></div>
        </article>)
}

export function CollisionsPanel() {
  useLang()
  const r = useLive<any>('/v1/measure/collisions', { interval: 300_000 })
  const d: JamData | undefined = r.data?.data ?? r.data
  const m = d?.meta, all = d?.items ?? []
  return (
    <div className="ms air">
      {!m ? <State r={r} empty={false} at={d ? d.computed_at : undefined} />
        : !m.time_ok ? <p className="ms-banner">{m.spread_s == null ? t('air.c.no_time') : t('air.c.bad_time', { s: n1(m.spread_s), x: n1(m.max_spread_s) })}</p>
        : <p className="ms-sentence"><b>{all.length ? t('air.c.lead', { n: all.length }) : m.pairs_checked ? t('air.c.lead0', { n: nf(m.pairs_checked) }) : t('air.c.few', { p: m.min_near })}</b></p>}
      {all.map((x) => <JamRow key={x.subject} x={x} />)}
      {m?.time_ok && <p className="ms-note">{t('air.c.note', { d: m.window_days, a: nf(m.pairs_checked), b: nf(m.pairs_few), p: m.min_near, s: n1(m.spread_s) })}</p>}
    </div>)
}

/* ---------- гейтовете се проверяват един друг ---------- */
type WV = 'differs' | 'agrees' | 'few'
export type Wit = { subject: string; gateway: Lab; shared: number; hops: number; size: number; late: number; form: number; why: ('hops' | 'size' | 'late')[]; verdict: WV }
type WitData = { items: Wit[]; computed_at: string | null; meta: { shared: number; form: number; window_days: number; min_shared: number; late_min: number } | null }

export function WitnessPanel() {
  useLang()
  const r = useLive<any>('/v1/measure/witnesses', { interval: 300_000 })
  const d: WitData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? [], m = d?.meta
  const cnt = (v: WV) => all.filter((x) => x.verdict === v).length
  const [f, setF] = useState<WV>('differs')
  const list = all.filter((x) => x.verdict === f)
  return (
    <div className="ms air">
      {all.length > 0 && m && <>
        <p className="ms-sentence"><b>{cnt('differs') ? t('air.w.lead', { n: cnt('differs') }) : cnt('agrees') ? t('air.w.lead0', { n: cnt('agrees'), p: nf(m.shared) }) : t('air.w.few')}</b></p>
        <Pick value={f} set={setF} opts={(['differs', 'agrees', 'few'] as WV[]).map((v) => [v, t(`air.w.v.${v}`), cnt(v)])} />
      </>}
      <State r={r} empty={list.length === 0} at={d ? d.computed_at : undefined} none={!all.length ? 'air.w.no3' : f === 'differs' ? 'air.w.none' : undefined} />
      {list.length > 0 && <div className="ms-scroll"><table className="ms-table"><thead><tr><th>{t('air.w.gw')}</th><th className="r">{t('air.w.shared')}</th><th className="r">{t('air.w.hops')}<HelpQ text={t('air.w.hops_h')} /></th><th className="r">{t('air.w.size')}<HelpQ text={t('air.w.size_h')} /></th><th className="r">{t('air.w.late')}<HelpQ text={t('air.w.late_h', { n: m?.late_min ?? 10 })} /></th></tr></thead>
        <tbody>{list.slice(0, 100).map((x) => <tr key={x.subject} data-subject={x.subject}><td><NodeLink l={x.gateway} gw /></td><td className="r">{nf(x.shared)}</td>
          {(['hops', 'size', 'late'] as const).map((k) => <td key={k} className={`r ${x.why.includes(k) ? 'ms-bad' : ''}`}><b>{nf(x[k])}</b> <small className="ms-dim">{pc(x[k] / x.shared)}</small></td>)}</tr>)}</tbody></table></div>}
      {f === 'differs' && list.length > 0 && <p>{t('air.w.do')}</p>}
      {m && all.length > 0 && <p className="ms-note">{t('air.w.note', { d: m.window_days, p: m.min_shared, f: nf(m.form) })}</p>}
    </div>)
}

/* ---------- през кой гейт да се изпрати ---------- */
type RG = { gateway: Lab; own: boolean; direct: number; close: number; snr: number | null; packets: number }
/** Страницата на възел: кой гейт го чува най-често пряко — през него вероятно и ще го чуе. */
export function NodeReachPanel({ id }: { id: string }) {
  useLang()
  const r = useLive<any>(`/v1/measure/reach?node=${encodeURIComponent(id)}`, { interval: 300_000 })
  const d: { items: RG[]; clear: boolean; computed_at: string | null } | undefined = r.data?.data ?? r.data
  const it = d?.items ?? [], own = it.find((x) => x.own)
  return (
    <div className="ms air">
      {it.length > 0 && <p className="ms-sentence"><b>{t(d!.clear ? 'air.g.best' : 'air.g.close', { g: it[0].gateway.title, p: pc(it[0].direct || it[0].close) })}</b> {own ? own !== it[0] && t('air.g.own', { g: own.gateway.title, p: pc(own.direct || own.close) }) : t('air.g.no_own')}</p>}
      <State r={r} empty={it.length === 0} at={d ? d.computed_at : undefined} none="air.g.none" />
      {it.length > 0 && <div className="ms-scroll"><table className="ms-table"><thead><tr><th>{t('air.w.gw')}</th><th className="r">{t('air.g.direct')}</th><th className="r">{t('air.g.hop1')}</th><th className="r">SNR</th></tr></thead>
        <tbody>{it.map((x) => <tr key={x.gateway.id}><td><NodeLink l={x.gateway} gw />{x.own && <span className="ms-approx">{t('air.g.mine')}</span>}</td><td className="r"><b>{pc(x.direct)}</b></td><td className="r">{pc(x.close)}</td><td className="r">{x.snr == null ? '—' : `${n1(x.snr)} dB`}</td></tr>)}</tbody></table></div>}
    </div>)
}

type Plan = { channel: string; nodes: number; pick: string[]; pick_share: number; targets: { id: string; covers: number; share: number }[] }
/** Прегледът преди изпращане (Мостове → Изход към ефира): колко от възлите покрива всяка цел. Само съвет. */
export function SendAdvice({ targets, value, choose }: { targets: { id: string; name: string; enabled: boolean }[]; value: string; choose: (name: string) => void }) {
  useLang()
  const r = useLive<any>('/v1/measure/reach', { interval: 300_000 })
  const d: { channels: Plan[] } | undefined = r.data?.data ?? r.data
  const nm = (id: string) => targets.find((x) => x.id === id)?.name ?? id
  if (!d?.channels?.length) return null
  return (
    <div className="ms air" id="send-advice"><h3 className="air-h">{t('air.s.title')}<HelpQ text={t('air.s.hint')} /></h3>
      {d.channels.map((c) => (
        <div key={c.channel}>
          <p>{c.nodes === 0 ? t('air.s.nodata', { c: c.channel }) : c.pick.length > 1 ? t('air.s.many', { c: c.channel, l: c.pick.map(nm).join(' + '), p: pc(c.pick_share), a: nm(c.pick[0]), b: pc(c.targets.find((x) => x.id === c.pick[0])!.share), k: c.pick.length })
            : t('air.s.one', { c: c.channel, g: nm(c.pick[0]), p: pc(c.pick_share) })}</p>
          {c.nodes > 0 && [...c.targets].sort((a, b) => b.share - a.share).map((x) => <div key={x.id} className="air-send"><span>{nm(x.id)}</span><div className="air-bar"><span>{t('air.s.nodes', { n: x.covers })}</span><div><i className={c.pick[0] === x.id ? 'air-f--helps' : ''} style={{ width: `${x.share * 100}%` }} /></div><b>{pc(x.share)}</b></div>
            <button type="button" className="air-btn" aria-pressed={value === nm(x.id)} disabled={value === nm(x.id)} onClick={() => choose(nm(x.id))}>{t(value === nm(x.id) ? 'air.s.chosen' : 'air.s.choose')}</button></div>)}
        </div>))}
    </div>)
}

/* ---------- маяци ---------- */
type BV = 'silent' | 'loses' | 'steady'
export type Bcn = {
  subject: string; kind: 'node' | 'gateway'; verdict: BV | 'deaf' | 'off'; node?: Lab; gateway?: Lab; expected: number; heard: number; last: string
  period_min?: number; share?: number; lost?: number; lost_alive?: number; missed_now?: number; beacons?: number
  weak?: { from: number; to: number; share: number; rest: number } | null; gateways?: { gateway: Lab; share: number }[]
}
type BcnData = { items: Bcn[]; computed_at: string | null; meta: { nodes: number; beacons: number; packets: number; window_days: number; min_beats: number; recent_h: number } | null }
const B_TONE = { silent: 'hurts', loses: 'neutral', steady: 'helps', deaf: 'hurts', off: 'hurts' } as const
const when = (s: string) => new Date(s).toLocaleString(bgl() ? 'bg-BG' : 'en-GB', { dateStyle: 'short', timeStyle: 'short' })
/** Час от денонощието по UTC → час на екрана. */
const hour = (h: number) => { const d = new Date(); d.setUTCHours(h, 0, 0, 0); return hhmm(d.getTime()) }

export function BeaconRow({ x }: { x: Bcn }) {
  const gw = x.kind === 'gateway', tone = B_TONE[x.verdict], s = gw ? x.heard / Math.max(1, x.expected) : x.share!
  return (
    <article className={`air-row air-row--${tone}`} data-subject={x.subject}>
      <div className="air-who"><strong><NodeLink l={(gw ? x.gateway : x.node)!} gw={gw} /></strong>
        <small>{gw ? t('air.b.is_gw') : t('air.b.every', { m: n1(x.period_min) })}</small>
        <span className={`air-tag air-tag--${tone}`}>{t(`air.b.v.${x.verdict}`)}</span></div>
      <div className="air-mid"><div className="air-bar"><span>{t('air.b.heard')}</span><div><i className={`air-f--${s >= 0.8 ? 'helps' : gw ? 'hurts' : 'neutral'}`} style={{ width: `${Math.min(1, s) * 100}%` }} /></div><b>{pc(Math.min(1, s))}</b></div>
        <small className="ms-dim">{t('air.b.of', { a: nf(x.heard), b: nf(x.expected) })}</small></div>
      <div className="air-txt"><p>{t(`air.b.t.${x.verdict}`, { n: x.beacons ?? 0, k: x.missed_now ?? 0, t: when(x.last), a: nf(x.lost ?? 0), b: nf(x.expected), c: nf(x.lost_alive ?? 0) })}</p>
        {x.weak && <p><b>{t('air.b.weak', { f: hour(x.weak.from), t: hour(x.weak.to), a: pc(x.weak.share), b: pc(x.weak.rest) })}</b></p>}
        {!!x.gateways?.length && <small className="ms-dim">{t('air.b.by')} {x.gateways.map((g, i) => <span key={g.gateway.id}>{i > 0 && ', '}<NodeLink l={g.gateway} gw /> {pc(g.share)}</span>)}</small>}
        {gw && <p className="air-do"><b>{t(`air.b.do.${x.verdict}`)}</b></p>}</div>
    </article>)
}

export function BeaconsPanel({ id }: { id?: string }) {
  useLang()
  const r = useLive<any>(`/v1/measure/beacons${id ? `?node=${encodeURIComponent(id)}` : ''}`, { interval: 300_000 })
  const d: BcnData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? [], m = d?.meta
  const gws = all.filter((x) => x.kind === 'gateway'), nodes = all.filter((x) => x.kind === 'node')
  const cnt = (v: BV) => nodes.filter((x) => x.verdict === v).length
  const [f, setF] = useState<BV | 'look'>('look')
  const list = id ? all : f === 'look' ? all.filter((x) => x.verdict !== 'steady') : nodes.filter((x) => x.verdict === f)
  return (
    <div className="ms air">
      {!id && m && <p className="ms-sentence"><b>{!m.beacons ? t('air.b.lead_no') : gws.length ? t('air.b.lead_gw', { n: gws.length }) : cnt('silent') ? t('air.b.lead_s', { n: cnt('silent'), m: m.beacons }) : t('air.b.lead0', { m: m.beacons })}</b></p>}
      {!id && all.length > 0 && <Pick value={f} set={setF} opts={[['look', t('air.f.look'), all.filter((x) => x.verdict !== 'steady').length], ...(['silent', 'loses', 'steady'] as BV[]).map((v): [BV, string, number] => [v, t(`air.b.v.${v}`), cnt(v)])]} />}
      {(id || !m || all.length > 0) && <State r={r} empty={list.length === 0} at={d ? d.computed_at : undefined} none={id ? 'air.b.none1' : f === 'look' ? 'air.b.none' : undefined} />}
      {list.slice(0, 40).map((x) => <BeaconRow key={x.subject} x={x} />)}
      {list.length > 40 && <p className="ms-dim">{t('air.more', { n: list.length - 40 })}</p>}
      {!id && m && <p className="ms-note">{t('air.b.note', { d: m.window_days, a: nf(m.beacons), b: nf(m.nodes), p: m.min_beats, h: m.recent_h })}</p>}
    </div>)
}

/* ---------- възли в хор ---------- */
export type Choir = { subject: string; size: number; period_min: number; spread_s: number; beats: number; gateways: Lab[]; plan: { node: Lab; at_min: number }[] }
type ChoirData = { items: Choir[]; computed_at: string | null; meta: { series: number; hours: number; min_nodes: number; window_s: number } | null }

export function ChoirRow({ x }: { x: Choir }) {
  return (
        <article className="air-row air-row--neutral" data-subject={x.subject}>
          <div className="air-who"><strong>{t('air.h.size', { n: x.size })}</strong><small>{t('air.b.every', { m: n1(x.period_min) })}</small>
            {x.gateways.length > 0 && <small>{t('air.h.at')} {x.gateways.map((g, i) => <span key={g.id}>{i > 0 && ', '}<NodeLink l={g} gw /></span>)}</small>}</div>
          <div className="air-nums"><div><b className="ms-warn">{n1(x.spread_s)} s</b><small>{t('air.h.spread')}</small></div><div><b>{x.beats}</b><small>{t('air.h.beats')}</small></div></div>
          <div className="air-txt"><p>{t('air.h.t', { n: x.size, s: n1(Math.max(1, x.spread_s)), m: n1(x.period_min) })}</p>
            <p><b>{t('air.h.do')}</b></p>
            <ol className="air-plan">{x.plan.map((p) => <li key={p.node.id}><NodeLink l={p.node} /> — {p.at_min === 0 ? t('air.h.now') : t('air.h.after', { m: n1(p.at_min) })}</li>)}</ol>
            <Copy text={`${t('air.h.do')}\n${x.plan.map((p) => `${name(p.node)} — ${p.at_min === 0 ? t('air.h.now') : t('air.h.after', { m: n1(p.at_min) })}`).join('\n')}`} label={t('air.h.copy')} /></div>
        </article>)
}

export function ChorusPanel() {
  useLang()
  const r = useLive<any>('/v1/measure/chorus', { interval: 300_000 })
  const d: ChoirData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? [], m = d?.meta
  return (
    <div className="ms air">
      {m ? <p className="ms-sentence"><b>{all.length ? t('air.h.lead', { n: all.length }) : m.series < m.min_nodes ? t('air.h.few', { n: m.series }) : t('air.h.lead0', { n: m.series })}</b></p> : <State r={r} empty={false} at={d ? d.computed_at : undefined} />}
      {all.map((x) => <ChoirRow key={x.subject} x={x} />)}
      {m && <p className="ms-note">{t('air.h.note', { h: m.hours, n: m.min_nodes, s: n1(m.window_s) })}</p>}
    </div>)
}

/* ---------- спрян ток ---------- */
export type Out = { subject: string; gateways: Lab[]; back: string; nodes: number; kept: number; max_min: number; level: 'suspect' | 'likely' }
type OutData = { items: Out[]; computed_at: string | null; meta: { nodes: number; restarts: number; window_days: number; min_nodes: number } | null }

export function OutRow({ x }: { x: Out }) {
  return (
        <article className="air-row air-row--neutral" data-subject={x.subject}>
          <div className="air-who"><strong>{when(x.back)}</strong><small>{x.gateways.length ? <>{t('air.p.near')} {x.gateways.map((g, i) => <span key={g.id}>{i > 0 && ', '}<NodeLink l={g} gw /></span>)}</> : t('air.p.gw_too')}</small><span className="air-tag air-tag--neutral">{t('air.p.v')} — {t(`air.lvl.${x.level}`)}</span></div>
          <div className="air-nums"><div><b className="ms-warn">{x.nodes}</b><small>{t('air.p.down')}</small></div><div><b>{x.kept}</b><small>{t('air.p.kept')}</small></div></div>
          <div className="air-txt"><p>{t('air.p.t', { n: x.nodes, m: n1(Math.max(1, x.max_min)) })}</p>{x.kept > 0 && <small className="ms-dim">{t('air.p.kept_t', { n: x.kept })}</small>}</div>
        </article>)
}

export function PowerPanel() {
  useLang()
  const r = useLive<any>('/v1/measure/power', { interval: 300_000 })
  const d: OutData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? [], m = d?.meta
  return (
    <div className="ms air">
      {m ? <p className="ms-sentence"><b>{all.length ? t('air.p.lead', { n: all.length, d: m.window_days }) : m.nodes < m.min_nodes ? t('air.p.few', { n: m.nodes }) : t('air.p.lead0', { d: m.window_days, n: m.nodes })}</b></p> : <State r={r} empty={false} at={d ? d.computed_at : undefined} />}
      {all.map((x) => <OutRow key={x.subject} x={x} />)}
      {m && <p className="ms-note">{t('air.p.note', { a: nf(m.nodes), b: nf(m.restarts), n: m.min_nodes })}</p>}
    </div>)
}

/* ---------- изливане от интернет в ефира ---------- */
export type Spill = { subject: string; identified: boolean; node: Lab | null; candidates: Lab[]; packets: number; sources: number; gateways: Lab[]; per_hour: number; air_s: number; share: number | null; last: string; verdict: 'spills' | 'few' }
type SpillData = { items: Spill[]; computed_at: string | null; meta: { ears: number; reporters: number; window_days: number; min_packets: number } | null }

export function SpillRow({ x }: { x: Spill }) {
  return (
        <article className={`air-row air-row--${x.verdict === 'spills' ? 'hurts' : 'few'}`} data-subject={x.subject}>
          <div className="air-who"><strong>{x.node ? <NodeLink l={x.node} /> : x.subject === 'unknown' ? t('air.i.unknown') : t('air.r.one_of', { b: x.subject.slice(5) })}</strong>
            {x.candidates.length > 0 && <small>{x.candidates.slice(0, 6).map((c, i) => <span key={c.id}>{i > 0 && ', '}<NodeLink l={c} /></span>)}{x.candidates.length > 6 && ` +${x.candidates.length - 6}`}</small>}
            <span className={`air-tag air-tag--${x.verdict === 'spills' ? 'hurts' : 'few'}`}>{t(`air.i.v.${x.verdict}`)}</span></div>
          <div className="air-nums"><div><b className={x.verdict === 'spills' ? 'ms-bad' : ''}>{n1(x.per_hour)}</b><small>{t('air.i.ph')}</small></div><div><b>{x.sources}</b><small>{t('air.i.src')}</small></div><div><b>{x.share == null ? '—' : x.share < 0.01 ? `< ${pc(0.01)}` : pc(x.share)}</b><small>{t('air.i.share')}</small></div></div>
          <div className="air-txt"><p>{t('air.i.t', { p: nf(x.packets), k: x.sources, s: n1(x.air_s) })}</p>
            <small className="ms-dim">{t('air.i.by')} {x.gateways.slice(0, 6).map((g, i) => <span key={g.id}>{i > 0 && ', '}<NodeLink l={g} gw /></span>)}. {t('air.i.last', { t: when(x.last) })}</small>
            {x.verdict === 'spills' && <p className="air-do"><b>{t(x.subject === 'unknown' ? 'air.i.do_u' : 'air.i.do')}</b> {x.node && <Copy text={t('air.i.msg', { n: name(x.node), p: nf(x.packets), k: x.sources })} />}</p>}</div>
        </article>)
}

export function SpillPanel() {
  useLang()
  const r = useLive<any>('/v1/measure/spill', { interval: 300_000 })
  const d: SpillData | undefined = r.data?.data ?? r.data
  const all = d?.items ?? [], m = d?.meta, bad = all.filter((x) => x.verdict === 'spills').length
  return (
    <div className="ms air">
      {m ? <p className="ms-sentence"><b>{bad ? t('air.i.lead', { n: bad }) : all.length ? t('air.i.lead_few') : t('air.i.lead0')}</b></p> : <State r={r} empty={false} at={d ? d.computed_at : undefined} />}
      {all.map((x) => <SpillRow key={x.subject} x={x} />)}
      {m && <p className="ms-note">{t('air.i.note', { d: m.window_days, p: m.min_packets })}</p>}
    </div>)
}

/** Картите за страницата „Кой пречи“ и за страницата на възел; рамката е на облика. */
export const airCards = (id?: string) => [
  { key: 'roles', title: <>{t(id ? 'air.r.title1' : 'air.r.title')}<HelpQ text={t('h.monitor-air.roles')} /></>, sub: t('air.r.sub'), body: <RolesPanel id={id} /> },
  { key: 'keystone', title: <>{t(id ? 'air.k.title1' : 'air.k.title')}<HelpQ text={t('h.monitor-air.keystone')} /></>, sub: t('air.k.sub'), body: <KeystonePanel id={id} /> },
  { key: 'finger', title: <>{t(id ? 'air.f.title1' : 'air.f.title')}<HelpQ text={t('h.monitor-air.finger')} /></>, sub: t('air.f.sub'), body: <FingerPanel id={id} /> },
  { key: 'beacons', title: <>{t(id ? 'air.b.title1' : 'air.b.title')}<HelpQ text={t('h.monitor-air.beacons')} /></>, sub: t('air.b.sub'), body: <BeaconsPanel id={id} /> },
  ...(id ? [] : [{ key: 'jam', title: <>{t('air.c.title')}<HelpQ text={t('h.monitor-air.jam')} /></>, sub: t('air.c.sub'), body: <CollisionsPanel /> },
    { key: 'wit', title: <>{t('air.w.title')}<HelpQ text={t('h.monitor-air.wit')} /></>, sub: t('air.w.sub'), body: <WitnessPanel /> },
    { key: 'chorus', title: <>{t('air.h.title')}<HelpQ text={t('h.monitor-air.chorus')} /></>, sub: t('air.h.sub'), body: <ChorusPanel /> },
    { key: 'power', title: <>{t('air.p.title')}<HelpQ text={t('h.monitor-air.power')} /></>, sub: t('air.p.sub'), body: <PowerPanel /> },
    { key: 'spill', title: <>{t('air.i.title')}<HelpQ text={t('h.monitor-air.spill')} /></>, sub: t('air.i.sub'), body: <SpillPanel /> }]),
  ...(id ? [{ key: 'reach', title: <>{t('air.g.title')}<HelpQ text={t('h.monitor-air.reach')} /></>, sub: t('air.g.sub'), body: <NodeReachPanel id={id} /> }] : []),
]
