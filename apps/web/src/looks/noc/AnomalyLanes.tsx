/* „История на аномалиите“ (NOC): по една лента за вид, отсечката е от първото до последното засичане. Отворените са червени. Клик отваря аномалията. */
import { useLive } from '../../core/live'
import { Link } from '../../core/router'
import { hasKey, t, useLang } from '../../i18n'
import { Card } from './kit'
import { dateHhmm, dayMon } from '../_shared/fmt'
import { useNodeTitle } from '../../names'

type A = { id: string; kind: string; subject: string; status: string; first_ts: string; last_ts: string; culprit?: { type: string; id: string; name: string } | null }
const DAY = 86400e3
export default function AnomalyLanes() {
  useLang()
  const q = useLive<{ anomalies: A[] }>('/v1/analytics/anomalies?limit=200&status=all', { interval: 30_000 }), name = useNodeTitle()
  const now = Date.now(), t0 = now - 7 * DAY, L = (q.data?.anomalies ?? []).filter((a) => Date.parse(a.last_ts) > t0), open = L.filter((a) => a.status === 'open').length
  const kinds = [...new Set(L.map((a) => a.kind))].sort((a, b) => L.filter((x) => x.kind === b).length - L.filter((x) => x.kind === a).length)
  const x = (ms: number) => Math.max(0, Math.min(100, ((ms - t0) / (now - t0)) * 100))
  return (
    <Card title={t('sp2.mon.history')} sub={t('anl.sub', { n: L.length, o: open })} hint={t('anl.h')}>
      {!L.length ? <div className="noc-empty">{q.data ? t('anl.none') : t('noc.loading')}</div> : <div className="anl"><div className="anl-r anl-r--ax"><span />{<div>{[6, 5, 4, 3, 2, 1, 0].map((d) => { const m = new Date(now - d * DAY); m.setHours(0, 0, 0, 0); return <em key={d} style={{ left: `${x(+m)}%` }}>{dayMon(+m)}</em> })}</div>}<b /></div>
        {kinds.map((k) => { const G = L.filter((a) => a.kind === k); return <div key={k} className="anl-r"><span>{hasKey(`sp2.kind.${k}`) ? t(`sp2.kind.${k}`) : k}</span><div>{G.map((a) => { const s = x(Date.parse(a.first_ts)), e = x(Date.parse(a.last_ts)); return <Link key={a.id} to={`/anomalies/${a.id}`} className={a.status === 'open' ? 'open' : ''} style={{ left: `${s}%`, width: `max(10px, ${e - s}%)` }} title={`${a.culprit?.name ?? name(a.subject)} · ${dateHhmm(Date.parse(a.first_ts))} – ${dateHhmm(Date.parse(a.last_ts))}`} aria-label={`${k} ${a.culprit?.name ?? a.subject}`} /> })}</div><b>{G.length}</b></div> })}</div>}
    </Card>)
}
