/* №17: Дълга история — превключвател 24ч / 30д / 365д и графика на мрежата, нода или гейта.
 * 24ч четат часовите агрегати, 30д / 365д — дневните (никога сурови уши): работи и на слаб компютър.
 * Изборът на период се помни по обхват (само удобство на зрителя). Имена — през EntityChip, не голи ID. */
import { useCallback, useState } from 'react'
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import { EntityChip } from './kit'
import { StackedFlow } from '../looks/_shared/charts'
import { kfmt } from '../looks/_shared/fmt'

export type Period = '24h' | '30d' | '365d'
export const PERIODS: Period[] = ['24h', '30d', '365d']
const KEY = 'mg.period.'

export function usePeriod(scope: string): [Period, (p: Period) => void] {
  const [p, setP] = useState<Period>(() => {
    try { const v = localStorage.getItem(KEY + scope); if (v === '24h' || v === '30d' || v === '365d') return v } catch { /* без памет — по подразбиране */ }
    return '24h'
  })
  const set = useCallback((v: Period) => { setP(v); try { localStorage.setItem(KEY + scope, v) } catch { /* няма значение */ } }, [scope])
  return [p, set]
}

export function PeriodSwitch({ value, onChange }: { value: Period; onChange: (p: Period) => void }) {
  useLang()
  return (
    <div className="mgc-period" role="tablist" aria-label={t('hist.switch')}>
      {PERIODS.map((p) => (
        <button key={p} type="button" role="tab" aria-selected={p === value} className={p === value ? 'on' : ''} onClick={() => onChange(p)} title={t(`hist.p.${p}.long`)}>{t(`hist.p.${p}`)}</button>
      ))}
    </div>
  )
}

type Pt = { t: string; packets: number; ears?: number; copies?: number; nodes?: number; unique_pkts?: number; first_wins?: number; dup_copies?: number }
type Hist = { period: Period; bucket: 'hour' | 'day'; source: string; points: Pt[]; ports?: { portnum: number; packets: number }[]; channels?: { channel: string; packets: number }[] }
export type Scope = { kind: 'network' } | { kind: 'node'; id: string } | { kind: 'gateway'; id: string }

const url = (s: Scope, p: Period) => s.kind === 'network' ? `/v1/history/network?period=${p}` : s.kind === 'node' ? `/v1/history/nodes/${encodeURIComponent(s.id)}?period=${p}` : `/v1/history/gateways/${encodeURIComponent(s.id)}?period=${p}`
const portLabel = (n: number): string => { const k = `noc.port.${n}`; const v = t(k); return v === k ? `#${n}` : v }

export default function HistoryPanel({ scope, height = 190 }: { scope: Scope; height?: number }) {
  useLang()
  const sk = scope.kind === 'network' ? 'network' : `${scope.kind}`
  const [period, setPeriod] = usePeriod(sk)
  const h = useLive<Hist>(url(scope, period), { interval: period === '24h' ? 60_000 : 300_000 })
  const d = h.data
  const pts = d?.points ?? []
  const t0 = pts.length ? Date.parse(pts[0].t) : 0
  const step = d?.bucket === 'day' ? 86400e3 : 3600e3
  const total = pts.reduce((a, x) => a + x.packets, 0)
  const layers = scope.kind === 'gateway'
    ? [{ key: 'u', label: t('hist.layer.unique'), color: 'var(--status-info)', values: pts.map((x) => x.unique_pkts ?? 0) },
       { key: 'p', label: t('hist.layer.shared'), color: 'var(--accent-primary)', values: pts.map((x) => Math.max(0, x.packets - (x.unique_pkts ?? 0))) },
       { key: 'd', label: t('hist.layer.dups'), color: 'var(--status-warning)', values: pts.map((x) => x.dup_copies ?? 0) }]
    : [{ key: 'p', label: t('hist.layer.packets'), color: 'var(--accent-primary)', values: pts.map((x) => x.packets) },
       { key: 'd', label: t('hist.layer.dups'), color: 'var(--status-warning)', values: pts.map((x) => Math.max(0, (x.copies ?? x.packets) - x.packets)) }]
  return (
    <div className="mgc-hist">
      <div className="mgc-hist__bar"><PeriodSwitch value={period} onChange={setPeriod} />{d && <span className="mgc-hist__src">{t('hist.source', { s: t(`hist.src.${d.source}`) })}</span>}</div>
      {!d ? <div className="mgc-hist__empty">{t('hist.loading')}</div>
        : total === 0 ? <div className="mgc-hist__empty">{t('hist.empty')}</div>
        : <StackedFlow title="" sentence={t('hist.say', { n: kfmt(total), p: t(`hist.p.${period}.long`) })} layers={layers} t0={t0} step={step} height={height} />}
      {d && ((d.ports?.length ?? 0) > 0 || (d.channels?.length ?? 0) > 0) && (
        <div className="mgc-hist__chips">
          {(d.ports ?? []).slice(0, 6).map((p) => <span key={p.portnum} className="mgc-hist__chip"><b>{portLabel(p.portnum)}</b> {kfmt(p.packets)}</span>)}
          {(d.channels ?? []).slice(0, 4).map((c) => <EntityChip key={c.channel} kind="channel" id={c.channel} name={`#${c.channel}`} detail={kfmt(c.packets)} />)}
        </div>)}
    </div>
  )
}
