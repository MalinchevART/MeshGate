/* „Денонощието на мрежата“ (NOC): гейт × час за последните 24 часа. Клик на клетка отваря пакетите на този гейт в този час. */
import { useMemo, useState } from 'react'
import { useLive } from '../../core/live'
import { Link, navigate } from '../../core/router'
import { useNodeTitle } from '../../names'
import { t, useLang } from '../../i18n'
import { Card } from './kit'
import { nocSetWin } from './store'
import { HeatBar, heatAt, heatColor } from '../_shared/heat'
import type { HeatBy } from '../_shared/heat'
import { hhmm } from '../_shared/fmt'
import { num } from './viz'

export default function DayGrid() {
  useLang()
  const q = useLive<{ hours: string[]; gw: [string, string, number, number, number, number, number][] }>('/v1/timeline?hours=24', { interval: 60_000 })
  const name = useNodeTitle(), [all, setAll] = useState(false), [by, setBy] = useState<HeatBy>('all'), H = (q.data?.hours ?? []).map((h) => Date.parse(h))
  const rows = useMemo(() => { const m = new Map<string, number[]>(); for (const r of q.data?.gw ?? []) { const v = m.get(r[0]) ?? new Array(H.length).fill(0); v[r[2]] += r[3]; m.set(r[0], v) } return [...m].map(([id, v]) => ({ id, v, sum: v.reduce((a, b) => a + b, 0) })).sort((a, b) => b.sum - a.sum) }, [q.data]) // eslint-disable-line react-hooks/exhaustive-deps
  const top = Math.max(1, ...rows.flatMap((r) => r.v))
  const open = (id: string, i: number) => { nocSetWin({ from: H[i], to: H[i] + 3600e3 }); navigate(`/packets?node=${encodeURIComponent(id)}`) }
  return (
    <Card title={t('sp2.mon.day')} sub={t('dgr.sub')} hint={t('dgr.h')}>
      {!rows.length ? <div className="noc-empty">{q.data ? t('ops.mon.no_traffic') : t('noc.loading')}</div> : <>
        <HeatBar max={top} by={by} onBy={setBy} num={num} />
        <div className="noc-scroll"><div className="dgr" style={{ ['--n' as any]: H.length }}><span />{H.map((h, i) => <em key={h}>{i % 3 === 0 ? new Date(h).getHours() : ''}</em>)}<em>24 {t('noc.h')}</em>
          {rows.slice(0, all ? 60 : 12).map((r) => { const mx = Math.max(1, ...r.v); return [<Link key={r.id} to={`/gateways/${encodeURIComponent(r.id)}`} className="noc-link">{name(r.id)}</Link>, ...r.v.map((v, i) => <button key={r.id + i} type="button" className="dgr-c" disabled={!v} title={`${name(r.id)} · ${hhmm(H[i])} · ${num(v)}`} aria-label={`${name(r.id)} ${hhmm(H[i])} ${num(v)}`} style={v ? { background: heatColor(heatAt(v, mx, top, by)) } : undefined} onClick={() => open(r.id, i)} />), <b key={r.id + 's'}>{num(r.sum)}</b>] })}</div></div>
        {rows.length > 12 && <button type="button" className="noc-act" onClick={() => setAll(!all)}>{all ? t('mo.less') : t('mo.more', { n: Math.min(60, rows.length) - 12 })}</button>}</>}
    </Card>)
}
