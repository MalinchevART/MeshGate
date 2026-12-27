/* Стенен режим 2.0 (за телевизор в стаята): панелите се въртят сами на 20 с, едри KPI (≥44 px), при нова аномалия — примигване + звук.
 * Обединява и „Фокус режима“: без релса и инструменти, само това, което иска внимание. */
import { useEffect, useRef, useState } from 'react'
import { useLive } from '../../core/live'
import { t, useLang } from '../../i18n'
import { useAttention } from './attention'
import BridgeViz from './BridgeViz'
import Heat from './Heat'
import Pulse from './Pulse'
import Sankey from './Sankey'
import Tape from './Tape'
import { sliceIdx, sum, useMatrix, usePulse } from './data'
import type { Bridge } from './data'
import { span, useNoc } from './store'
import { pct, short } from './viz'

const PANELS = ['bridges', 'heat', 'zones', 'tape'] as const
const SEC = 20
let ctx: AudioContext | null = null
export function beep() {
  try {
    ctx = ctx ?? new (window.AudioContext || (window as any).webkitAudioContext)()
    const o = ctx.createOscillator(), g = ctx.createGain(); o.type = 'sine'; o.frequency.value = 880; g.gain.value = 0.08
    o.connect(g); g.connect(ctx.destination); o.start(); o.frequency.setValueAtTime(660, ctx.currentTime + 0.18); o.stop(ctx.currentTime + 0.4)
  } catch { /* звукът е по желание */ }
}

export default function Wall({ sound, onSound }: { sound: boolean; onSound: (v: boolean) => void }) {
  useLang()
  const s = useNoc()
  const p = usePulse()
  const mx = useMatrix(24)
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 8000 })
  const { cards } = useAttention()
  const [k, setK] = useState(0)
  const [left, setLeft] = useState(SEC)
  const [alert, setAlert] = useState<string | null>(null)
  const seen = useRef<Set<string> | null>(null)
  const [paused, setPaused] = useState(false)
  const pz = useRef(false); pz.current = paused
  useEffect(() => {
    const id = setInterval(() => pz.current ? undefined : setLeft((x) => (x <= 1 ? (setK((v) => (v + 1) % PANELS.length), SEC) : x - 1)), 1000)
    return () => clearInterval(id)
  }, [])
  useEffect(() => {
    const ids = new Set(cards.filter((c) => c.kind === 'anomaly' || c.kind === 'spike').map((c) => c.id))
    if (seen.current) {
      const fresh = cards.find((c) => (c.kind === 'anomaly' || c.kind === 'spike') && !seen.current!.has(c.id))
      if (fresh) { setAlert(fresh.title); if (sound) beep(); setTimeout(() => setAlert(null), 15_000) }
    }
    seen.current = ids
  }, [cards, sound])
  const cur = PANELS[k]
  const bridges = br.data ?? []
  const [ia, ib] = sliceIdx(p, span(s))
  const rv = sum(p.recv, ia, ib), bk = sum(p.blk, ia, ib)
  const mins = Math.max(1, ((ib - ia) * p.step) / 60e3)
  const body = cur === 'bridges' ? <BridgeViz p={p} bridges={bridges} id="noc-wall-bridges" />
    : cur === 'heat' ? <Heat rows={14} /> : cur === 'zones' ? <Sankey height={420} limit={12} /> : <Tape rows={12} />
  return (
    <div className={`noc-wallv${alert ? ' alert' : ''}`}>
      {alert && <div className="noc-wallv__alert" role="alert">▲ {t('noc.wall.new')}: {alert}</div>}
      <div className="noc-wallv__kpis">
        <div><span>{t('noc.wall.rate')}</span><b>{short(rv / mins)}<small> {t('noc.per_min')}</small></b></div>
        <div><span>{t('noc.pulse.stopped')}</span><b className={rv && (bk / rv) > 0.9 ? 'danger' : ''}>{pct(rv ? (bk / rv) * 100 : null)}</b></div>
        <div><span>{t('noc.kpi.bridges')}</span><b>{bridges.filter((b) => b.health === 'up').length}<small> / {bridges.length}</small></b></div>
        <div><span>{t('noc.kpi.gateways')}</span><b>{mx.data?.summary.gateways ?? '—'}</b></div>
        <div className={cards.length ? 'hot' : ''}><span>{t('noc.wall.waiting')}</span><b className={cards.length ? 'danger' : 'ok'}>{cards.length ? cards.length : '✓'}</b></div>
      </div>
      <Pulse kind="page" />
      <section className="noc-card noc-wallv__panel">
        <header className="noc-card__head"><h2>{t(`noc.wall.p.${cur}`)}</h2>
          <div className="noc-card__act">
            <span className="noc-wallv__dots">{PANELS.map((x, i) => <button key={x} type="button" className={i === k ? 'on' : ''} aria-label={t(`noc.wall.p.${x}`)} onClick={() => { setK(i); setLeft(SEC) }} />)}</span>
            <span className="noc-dim">{paused ? t('noc.wall.paused') : t('noc.wall.next', { n: left })}</span>
            <button type="button" className="noc-act" onClick={() => { setPaused(!paused) }}>{paused ? '▶' : '⏸'}</button>
            <button type="button" className={`noc-act${sound ? ' noc-act--primary' : ''}`} onClick={() => { onSound(!sound); if (!sound) beep() }} aria-pressed={sound}>{sound ? '🔔' : '🔕'} {t('noc.wall.sound')}</button>
          </div>
        </header>
        {body}
      </section>
    </div>
  )
}
