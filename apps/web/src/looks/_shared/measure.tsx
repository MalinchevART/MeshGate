/* „Измервателен уред“ (MeshGate): доставка по нод (скрит брояч), слух на гейта спрямо съседите (диференциална
 * фотометрия), цената на всеки скок и улов/повторен улов. Съдържанието е общо за облиците; всеки облик го
 * слага в собствената си карта. Имената идват готови от резолвера на API-то; безименен = ID-то му. */
import { useState } from 'react'
import { navigate } from '../../core/router'
import { useLive } from '../../core/live'
import { getLang, useLang } from '../../i18n'
import { dayMon } from './fmt'
import './measure.css'

type Lab = { id: string; title: string }
const L = (bg: string, en: string) => (getLang() === 'bg' ? bg : en)
const pc = (x: number | null | undefined, d = 1) => (x == null ? '—' : `${(x * 100).toFixed(d).replace('.', getLang() === 'bg' ? ',' : '.')} %`)
const nf = (x: number | null | undefined) => (x == null ? '—' : Math.round(x).toLocaleString(getLang() === 'bg' ? 'bg-BG' : 'en-GB'))
const tone = (v: number) => (v >= 0.9 ? 'ms-ok' : v >= 0.7 ? 'ms-warn' : 'ms-bad')
const Approx = () => <span className="ms-approx">{L('приблизително', 'approximate')}</span>
const Nav = ({ to, children }: { to: string; children: React.ReactNode }) => <a href={to} className="ms-link" onClick={(e) => { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); navigate(to) }}>{children}</a>

/* ---------- 1. доставка (скрит брояч) ---------- */
export type DeliveryItem = { node: Lab; window: string; packets: number; heard: number; missed: number; delivery: number | null; has_counter: boolean; counter_share: number }
type DeliveryList = { items: DeliveryItem[]; explain: string; min_packets: number }

export function useDeliveryMap(win: '24h' | '7d' = '24h'): Map<string, DeliveryItem> {
  const r = useLive<{ data?: DeliveryList } & DeliveryList>(`/v1/measure/delivery?window=${win}&limit=2000`, { interval: 120_000 })
  const items = (r.data as any)?.data?.items ?? (r.data as any)?.items ?? []
  return new Map<string, DeliveryItem>(items.map((i: DeliveryItem) => [i.node.id, i]))
}

/** Число „доставка %“ за таблица с възли (празно, когато няма брояч или има под 50 пакета). */
export function DeliveryChip({ item }: { item?: DeliveryItem }) {
  useLang()
  if (!item || item.delivery == null) return <span className="ms-dim" title={L('Няма брояч или под 50 пакета за периода', 'No counter or fewer than 50 packets in the period')}>—</span>
  return <span className={`ms-chip ${tone(item.delivery)}`} title={L(`≈ ${item.heard} чути от ≈ ${item.heard + item.missed} излъчени (горна граница)`, `≈ ${item.heard} heard of ≈ ${item.heard + item.missed} sent (upper bound)`)}>≈ {pc(item.delivery, 0)}</span>
}

type NodeDelivery = { windows: Record<string, DeliveryItem>; explain: string; min_packets: number }
export function DeliveryPanel({ id }: { id: string }) {
  useLang()
  const r = useLive<any>(`/v1/measure/delivery/${encodeURIComponent(id)}`, { interval: 120_000 })
  const d: NodeDelivery | undefined = r.data?.data ?? r.data
  const w = d?.windows ?? {}
  const cell = (k: string, label: string) => {
    const x = w[k]
    return (
      <div className="ms-stat" key={k}>
        <small>{label}</small>
        {x && x.delivery != null ? <>
          <span className={`ms-big ${tone(x.delivery)}`}>≈ {pc(x.delivery, 0)}</span>
          <small>{L(`чути ${nf(x.heard)} от излъчени ≈ ${nf(x.heard + x.missed)} · нечути ${nf(x.missed)}`, `heard ${nf(x.heard)} of ≈ ${nf(x.heard + x.missed)} sent · unheard ${nf(x.missed)}`)}</small>
        </> : <>
          <span className="ms-big ms-dim">—</span>
          <small>{x ? (x.has_counter ? '' : L('няма брояч в номерата на пакетите', 'no counter in the packet numbers')) : L(`нужни са поне ${d?.min_packets ?? 50} пакета за периода`, `needs at least ${d?.min_packets ?? 50} packets in the period`)}</small>
        </>}
      </div>)
  }
  return (
    <div className="ms">
      <div className="ms-row">{cell('24h', L('за 24 часа', 'last 24 hours'))}{cell('7d', L('за 7 дни', 'last 7 days'))}<Approx /></div>
      <p className="ms-note">{d?.explain ?? L('Доставка = колко от излъчените от нода пакети са чути от поне един гейт.', 'Delivery = share of the node’s transmitted packets heard by at least one gateway.')}</p>
    </div>)
}

/* ---------- 2. слух на гейта спрямо съседите (диференциална фотометрия) ---------- */
type Hist = { day: string; n: number; diff_db: number }
type Partner = { partner: Lab; history: Hist[]; baseline_db: number | null; latest_db: number | null; deviation_db: number | null; latest_day: string | null }
type Hearing = { gateway: Lab; deaf: boolean; deaf_db: number | null; threshold_db: number; explain: string; partners: Partner[] }

function Spark({ h, base, thr }: { h: Hist[]; base: number | null; thr: number }) {
  const W = 360, H = 90, P = 6
  if (h.length < 2) return <span className="ms-dim">—</span>
  const vals = h.map((x) => x.diff_db).concat(base != null ? [base - thr, base + thr] : [])
  const lo = Math.min(...vals), hi = Math.max(...vals), rg = Math.max(hi - lo, 1)
  const X = (i: number) => P + (i / (h.length - 1)) * (W - 2 * P), Y = (v: number) => H - P - ((v - lo) / rg) * (H - 2 * P)
  return (
    <svg className="ms-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={L('SNR разлика по дни', 'SNR difference by day')}>
      {base != null && <><rect className="ms-band" x={P} y={Y(base + thr)} width={W - 2 * P} height={Math.max(2, Y(base - thr) - Y(base + thr))} /><line className="ms-base" x1={P} x2={W - P} y1={Y(base)} y2={Y(base)} /></>}
      <polyline className="ms-line" points={h.map((x, i) => `${X(i)},${Y(x.diff_db)}`).join(' ')} />
      {h.map((x, i) => <circle key={x.day} cx={X(i)} cy={Y(x.diff_db)} r={i === h.length - 1 ? 5 : 3} className={i === h.length - 1 && base != null && x.diff_db - base <= -thr ? 'ms-pt ms-pt--bad' : 'ms-pt'}><title>{`${x.day}: ${x.diff_db} dB (${x.n})`}</title></circle>)}
    </svg>)
}

export function HearingPanel({ gw }: { gw: string }) {
  useLang()
  const r = useLive<any>(`/v1/measure/gateways/${encodeURIComponent(gw)}/hearing?days=14`, { interval: 300_000 })
  const d: Hearing | undefined = r.data?.data ?? r.data
  if (!d) return <div className="ms ms-dim">{r.error ? String(r.error.message ?? r.error) : L('Зареждане…', 'Loading…')}</div>
  const dev = d.partners.filter((p) => p.deviation_db != null)
  return (
    <div className="ms">
      {d.deaf ? <div className="ms-banner ms-banner--bad"><b>{L(`Гейтът чува с ≈ ${d.deaf_db} dB по-слабо от съседите си`, `The gateway hears ≈ ${d.deaf_db} dB weaker than its neighbours`)}</b> — {L('спрямо няколко партньора едновременно. Провери антената, конектора и околния шум.', 'against several partners at once. Check the antenna, the connector and nearby noise.')}</div>
        : dev.length >= 2 ? <div className="ms-banner ms-banner--ok">{L('Слухът е в нормата спрямо съседите.', 'Hearing is normal compared with the neighbours.')}</div>
        : <div className="ms-banner">{L('Още няма достатъчно данни: нужни са поне 3 дни история и 5 общи пакета на ден с поне двама съседи.', 'Not enough data yet: needs 3 days of history and 5 shared packets a day with at least two neighbours.')}</div>}
      {d.partners.length === 0 ? <p className="ms-dim">{L('Няма общи пакети със други гейтове на хоп 0.', 'No shared hop-0 packets with other gateways.')}</p> : (
        <div className="ms-scroll"><table className="ms-table"><thead><tr>
          <th>{L('Съсед', 'Neighbour')}</th><th>{L('Разлика SNR по дни (dB)', 'SNR difference by day (dB)')}</th><th className="r">{L('Норма', 'Normal')}</th><th className="r">{L('Днес', 'Latest')}</th><th className="r">{L('Отклонение', 'Deviation')}</th></tr></thead>
          <tbody>{d.partners.map((p) => {
            const bad = p.deviation_db != null && p.deviation_db <= -d.threshold_db
            return (
              <tr key={p.partner.id}>
                <td><Nav to={`/gateways/${encodeURIComponent(p.partner.id)}`}>{p.partner.title}</Nav></td>
                <td style={{ minWidth: 240, width: '45%' }}><Spark h={p.history} base={p.baseline_db} thr={d.threshold_db} />
                  {p.history.length > 1 && <div className="ms-dim" style={{ display: 'flex', justifyContent: 'space-between', fontSize: '.8em' }}><span>{dayMon(p.history[0].day)}</span><span>{dayMon(p.history[p.history.length - 1].day)}</span></div>}</td>
                <td className="r">{p.baseline_db != null ? `${p.baseline_db.toFixed(1)}` : '—'}</td>
                <td className="r">{p.latest_db != null ? p.latest_db.toFixed(1) : '—'}</td>
                <td className={`r ${bad ? 'ms-bad' : ''}`}><b>{p.deviation_db != null ? `${p.deviation_db > 0 ? '+' : ''}${p.deviation_db.toFixed(1)} dB` : '—'}</b></td>
              </tr>)
          })}</tbody></table></div>)}
      <p className="ms-note">{d.explain} {L('Положителна разлика = този гейт чува по-силно от съседа.', 'A positive difference means this gateway hears stronger than the neighbour.')}</p>
    </div>)
}

/* ---------- 3. цената на всеки скок ---------- */
type HopItem = { hop: number; new_ears: number; share: number; cum_share: number; airtime_share: number; pkts_reaching: number; airtime_ms: number }
type Hops = { items: HopItem[]; sentence: string; explain: string; window: string; recommendation: { hop_limit: number } | null }

export function HopsPanel() {
  useLang()
  const [win, setWin] = useState<'24h' | '7d'>('7d')
  const r = useLive<any>(`/v1/measure/hops?window=${win}`, { interval: 300_000 })
  const d: Hops | undefined = r.data?.data ?? r.data
  const it = d?.items ?? []
  const W = 760, H = 300, PL = 56, PR = 20, PT = 24, PB = 44
  const n = Math.max(it.length, 2)
  const X = (i: number) => PL + (i / (n - 1)) * (W - PL - PR)
  const ymin = Math.min(0.9, ...it.map((x) => x.cum_share))
  const Y = (v: number) => PT + (1 - (v - ymin) / (1 - ymin || 1)) * (H - PT - PB)
  const rec = d?.recommendation?.hop_limit
  return (
    <div className="ms">
      <div className="ms-seg" role="group">{(['24h', '7d'] as const).map((k) => <button key={k} type="button" className={win === k ? 'on' : ''} onClick={() => setWin(k)}>{k === '24h' ? L('24 часа', '24 hours') : L('7 дни', '7 days')}</button>)}</div>
      {!it.length ? <p className="ms-dim">{L('Още няма изчислени данни за скоковете.', 'No hop data computed yet.')}</p> : <>
        <p className="ms-sentence"><b>{d?.sentence}</b></p>
        <svg className="ms-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={L('Крива на насищане по скокове', 'Saturation curve by hops')}>
          {[ymin, (ymin + 1) / 2, 1].map((v) => <g key={v}><line className="ms-axis" x1={PL} x2={W - PR} y1={Y(v)} y2={Y(v)} /><text x={PL - 8} y={Y(v) + 5} textAnchor="end">{(v * 100).toFixed(v === 1 ? 0 : 1)}%</text></g>)}
          {it.map((x, i) => <g key={x.hop}>
            <rect className="ms-bar" x={X(i) - 16} y={H - PB - x.airtime_share * (H - PT - PB) * 0.5} width={32} height={Math.max(1, x.airtime_share * (H - PT - PB) * 0.5)}><title>{L(`скок ${x.hop}: ≈ ${pc(x.airtime_share)} от ефира`, `hop ${x.hop}: ≈ ${pc(x.airtime_share)} of airtime`)}</title></rect>
            <text x={X(i)} y={H - 18} textAnchor="middle">{L('скок', 'hop')} {x.hop}</text>
            <text x={X(i)} y={H - 2} textAnchor="middle">+{pc(x.share, x.share < 0.01 ? 2 : 1)}</text></g>)}
          <polyline className="ms-line" points={it.map((x, i) => `${X(i)},${Y(x.cum_share)}`).join(' ')} />
          {it.map((x, i) => <circle key={x.hop} className="ms-dot" cx={X(i)} cy={Y(x.cum_share)} r={rec === x.hop ? 8 : 5}><title>{L(`до скок ${x.hop}: ${pc(x.cum_share, 2)} от слушателите`, `up to hop ${x.hop}: ${pc(x.cum_share, 2)} of listeners`)}</title></circle>)}
        </svg>
        <div className="ms-scroll"><table className="ms-table"><thead><tr><th>{L('Скок', 'Hop')}</th><th className="r">{L('Нови слушатели', 'New listeners')}</th><th className="r">{L('Дял', 'Share')}</th><th className="r">{L('Натрупан дял', 'Cumulative')}</th><th className="r">{L('Ефир (оценка)', 'Airtime (est.)')}</th></tr></thead>
          <tbody>{it.map((x) => <tr key={x.hop}><td>{x.hop === 0 ? L('0 (директно)', '0 (direct)') : x.hop}{rec === x.hop && <b className="ms-ok"> ← hop_limit {rec}</b>}</td><td className="r">{nf(x.new_ears)}</td><td className="r">{pc(x.share, 2)}</td><td className="r">{pc(x.cum_share, 2)}</td><td className="r">{pc(x.airtime_share)}</td></tr>)}</tbody></table></div>
        <p className="ms-note">{d?.explain} <Approx /></p></>}
    </div>)
}

/* ---------- 4. улов и повторен улов ---------- */
type Pair = { gateway_a: Lab; gateway_b: Lab; only_a: number; only_b: number; both: number; seen: number; estimate_total: number; unseen: number; conservative_total: number; unseen_conservative: number; third_gateway_gain: number | null }
type Capture = { items: Pair[]; explain: string; period: string; min_common: number; unit: string }

export function CapturePanel() {
  useLang()
  const [unit, setUnit] = useState<'packets' | 'nodes'>('packets')
  const r = useLive<any>(`/v1/measure/capture?unit=${unit}&limit=30`, { interval: 300_000 })
  const d: Capture | undefined = r.data?.data ?? r.data
  const it = d?.items ?? []
  const top = it[0]
  const what = unit === 'packets' ? L('пакета', 'packets') : L('нода', 'nodes')
  return (
    <div className="ms">
      <div className="ms-seg" role="group">
        <button type="button" className={unit === 'packets' ? 'on' : ''} onClick={() => setUnit('packets')}>{L('Пакети (24 ч)', 'Packets (24 h)')}</button>
        <button type="button" className={unit === 'nodes' ? 'on' : ''} onClick={() => setUnit('nodes')}>{L('Нодове (7 дни)', 'Nodes (7 days)')}</button></div>
      {!top ? <p className="ms-dim">{L(`Няма двойка гейтове с поне ${d?.min_common ?? 20} общи ${what}.`, `No gateway pair with at least ${d?.min_common ?? 20} shared ${what}.`)}</p> : <>
        <p className="ms-sentence"><b>{L(`В района вероятно има още ≈ ${nf(top.unseen_conservative)}–${nf(top.unseen)} нечути ${what}`, `There are probably ≈ ${nf(top.unseen_conservative)}–${nf(top.unseen)} more unheard ${what}`)}</b> {L(`(двойка ${top.gateway_a.title} + ${top.gateway_b.title})`, `(pair ${top.gateway_a.title} + ${top.gateway_b.title})`)}
          {top.third_gateway_gain != null && <>. {L(`Трети гейт на това място би добавил поне ≈ ${pc(top.third_gateway_gain, 0)}.`, `A third gateway here would add at least ≈ ${pc(top.third_gateway_gain, 0)}.`)}</>} <Approx /></p>
        <div className="ms-scroll"><table className="ms-table"><thead><tr><th>{L('Гейт А', 'Gateway A')}</th><th>{L('Гейт Б', 'Gateway B')}</th><th className="r">{L('само А', 'only A')}</th><th className="r">{L('само Б', 'only B')}</th><th className="r">{L('и двата', 'both')}</th><th className="r">{L('чути', 'seen')}</th><th className="r">{L('нечути (от–до)', 'unheard (from–to)')}</th><th className="r">{L('трети гейт', 'third gateway')}</th></tr></thead>
          <tbody>{it.map((p, i) => <tr key={i}><td><Nav to={`/gateways/${encodeURIComponent(p.gateway_a.id)}`}>{p.gateway_a.title}</Nav></td><td><Nav to={`/gateways/${encodeURIComponent(p.gateway_b.id)}`}>{p.gateway_b.title}</Nav></td>
            <td className="r">{nf(p.only_a)}</td><td className="r">{nf(p.only_b)}</td><td className="r">{nf(p.both)}</td><td className="r">{nf(p.seen)}</td><td className="r">≈ {nf(p.unseen_conservative)}–{nf(p.unseen)}</td><td className="r">{p.third_gateway_gain != null ? `+${pc(p.third_gateway_gain, 0)}` : '—'}</td></tr>)}</tbody></table></div>
        <p className="ms-note">{d?.explain}</p></>}
    </div>)
}
