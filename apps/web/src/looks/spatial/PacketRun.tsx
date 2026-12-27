/* „▶ Пусни пакет“ навсякъде (смела добавка 1): един пакет тръгва от възела, „ушите“ (гейтовете) го чуват с истинските си
 * закъснения, всяко копие пътува по своята линия (мост) до MeshGate; първото минава, следващите са дубликати и
 * защитите „Дубликат“ ги спират. Ползва се в досието на пакета (истински уши) и в профила на възела (пътищата му). */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Tip } from '../../components/kit'
import { navigate } from '../../core/router'
import { t, useLang } from '../../i18n'
import { DIRECT } from './data'
import { lineColor, num, shortName } from './kit'
import { motionOff, useWidth } from './useSize'

export interface Ear { gw: string; gwName: string; line: string; lineName: string; delayMs: number; copies?: number; hops?: number | null; snr?: number | null; weight?: number }

const ROW = 64

export default function PacketRun({ origin, ears, auto }: { origin: { id: string; name: string }; ears: Ear[]; auto?: boolean }) {
  useLang()
  const [ref, W] = useWidth<HTMLDivElement>(640)
  const [tm, setTm] = useState<number | null>(null)
  const raf = useRef(0)
  const paths = useRef<(SVGPathElement | null)[]>([])
  const sorted = useMemo(() => [...ears].sort((a, b) => a.delayMs - b.delayMs), [ears])
  const lines = useMemo(() => [...new Map(sorted.map((e) => [e.line, e.lineName])).entries()], [sorted])
  const H = Math.max(260, 70 + Math.max(sorted.length, lines.length) * ROW)
  const X = { o: 70, e: W * 0.3, l: W * 0.56, mg: W * 0.78, c: W - 70 }
  const yE = (i: number) => 50 + (sorted.length <= 1 ? (H - 100) / 2 : (i * (H - 100)) / (sorted.length - 1))
  const yL = (i: number) => 50 + (lines.length <= 1 ? (H - 100) / 2 : (i * (H - 100)) / (lines.length - 1))
  const yO = H / 2
  const span = Math.max(1, sorted[sorted.length - 1]?.delayMs - (sorted[0]?.delayMs ?? 0))
  const delayOf = (e: Ear) => ((e.delayMs - (sorted[0]?.delayMs ?? 0)) / span) * 1400 // реалният ред, сгъстен до 1.4 s
  const DUR = 1900
  const full = (e: Ear, i: number) => {
    const li = lines.findIndex(([k]) => k === e.line)
    const ye = yE(i), yl = yL(li)
    return `M ${X.o} ${yO} C ${X.o + 90} ${yO}, ${X.e - 90} ${ye}, ${X.e} ${ye} C ${X.e + 80} ${ye}, ${X.l - 80} ${yl}, ${X.l} ${yl} C ${X.l + 70} ${yl}, ${X.mg - 70} ${yO}, ${X.mg} ${yO}`
  }
  const start = useCallback(() => {
    cancelAnimationFrame(raf.current)
    if (motionOff()) { setTm(1e9); return }
    const t0 = performance.now()
    const tick = (now: number) => { const x = now - t0; setTm(x); if (x < DUR + 1600) raf.current = requestAnimationFrame(tick) }
    raf.current = requestAnimationFrame(tick)
  }, [])
  useEffect(() => () => cancelAnimationFrame(raf.current), [])
  useEffect(() => { if (auto && sorted.length) start() }, [auto, sorted.length, start])
  if (!sorted.length) return <div className="sp-empty">{t('sp2.run.no_ears')}</div>
  const first = sorted[0]
  const arrived = (i: number) => tm != null && tm >= delayOf(sorted[i]) + DUR
  const done = tm != null && sorted.every((_e, i) => arrived(i))
  return (
    <div className="sp-run2" ref={ref}>
      <div className="sp-run2__bar">
        <button type="button" className="sp-btn sp-btn--go" onClick={start}>▶ {t('sp2.run.go')}</button>
        <span className="sp-dim">{t('sp2.run.desc', { n: sorted.length, l: lines.length })}</span>
      </div>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t('sp2.run.aria')}>
        {sorted.map((e, i) => (
          <path key={i + e.gw + e.line} ref={(el) => { paths.current[i] = el }} d={full(e, i)} fill="none" stroke={lineColor(e.line)} strokeWidth={3 + 7 * (e.weight ?? 1 / sorted.length)} opacity={tm == null ? 0.5 : arrived(i) ? (i === 0 ? 0.95 : 0.3) : 0.75} strokeLinecap="round" />
        ))}
        <path d={`M ${X.mg} ${yO} L ${X.c} ${yO}`} stroke="var(--status-success)" strokeWidth={8} strokeLinecap="round" opacity={done || (tm != null && arrived(0)) ? 1 : 0.35} />
        {/* възелът */}
        <g className="sp-ear-row" onClick={() => navigate(`/nodes/${encodeURIComponent(origin.id)}`)}>
          <circle cx={X.o} cy={yO} r={26} fill="var(--bg-panel)" stroke="var(--accent-primary)" strokeWidth={4} />
          <text x={X.o} y={yO + 6} textAnchor="middle" className="sp-svg-t">✉</text>
          <text x={X.o} y={yO + 50} textAnchor="middle" className="sp-svg-s">{shortName(origin.name, 16)}</text>
        </g>
        {/* ушите */}
        {sorted.map((e, i) => (
          <Tip key={'e' + i + e.gw + e.line} content={<><b>{e.gwName}</b><div>{t('sp2.run.ear_tip', { d: i === 0 ? t('sp2.run.first') : `+${num(Math.round(e.delayMs - first.delayMs))} ms`, l: e.lineName })}</div>{e.hops != null && <div>{t('sp2.run.hops', { n: e.hops })}</div>}{e.snr != null && <div>SNR {e.snr.toFixed(1)} dB</div>}</>}>
            <g className="sp-ear-row" onClick={() => navigate(`/gateways/${encodeURIComponent(e.gw)}`)} tabIndex={0} role="link" aria-label={e.gwName}>
              <circle cx={X.e} cy={yE(i)} r={15} fill="var(--bg-canvas)" stroke={lineColor(e.line)} strokeWidth={4} />
              <text x={X.e} y={yE(i) + 5} textAnchor="middle" className="sp-svg-s">{i + 1}</text>
              <text x={X.e} y={yE(i) - 22} textAnchor="middle" className="sp-svg-s">{shortName(e.gwName, 18)}</text>
              <text x={X.e + 22} y={yE(i) + 5} className="sp-svg-s" fill={i === 0 ? 'var(--status-success)' : 'var(--text-muted)'}>{i === 0 ? `★ ${t('sp2.run.first')}` : `+${num(Math.round(e.delayMs - first.delayMs))} ms`}</text>
            </g>
          </Tip>
        ))}
        {/* линиите */}
        {lines.map(([k, n], i) => (
          <g key={'l' + k} className="sp-ear-row" onClick={() => navigate(k === DIRECT ? '/gateways?bridge=direct' : `/bridges/${k}`)}>
            <rect x={X.l - 70} y={yL(i) - 18} width={140} height={36} rx={18} fill={lineColor(k)} fillOpacity={0.2} stroke={lineColor(k)} strokeWidth={2.5} />
            <text x={X.l} y={yL(i) + 6} textAnchor="middle" className="sp-svg-t">{k === DIRECT ? t('sp.direct') : n.length > 14 ? `${n.slice(0, 13)}…` : n}</text>
          </g>
        ))}
        <rect x={X.mg - 22} y={yO - 60} width={44} height={120} rx={22} className="sp-hub" />
        <text transform={`translate(${X.mg + 6} ${yO}) rotate(-90)`} textAnchor="middle" className="sp-hub__t">MeshGate</text>
        <circle cx={X.c} cy={yO} r={20} fill="var(--bg-panel)" stroke="var(--status-success)" strokeWidth={4} />
        <text x={X.c} y={yO + 46} textAnchor="middle" className="sp-svg-s">{t('noc.zone.core')}</text>
        {/* копията */}
        {tm != null && sorted.map((e, i) => {
          const p = paths.current[i]; if (!p) return null
          const u = Math.min(1, Math.max(0, (tm - delayOf(e)) / DUR)); if (u <= 0) return null
          const pt = p.getPointAtLength(u * p.getTotalLength())
          const dup = i > 0 && u >= 1
          return <g key={'k' + i} transform={`translate(${pt.x} ${pt.y})`}><circle r={11} className="sp-ear-tok" style={dup ? { fill: 'var(--status-danger)' } : undefined} /><text y={5} textAnchor="middle" className="sp-svg-s" fill="var(--bg-canvas)">{dup ? '✕' : u >= 1 ? '✔' : ''}</text></g>
        })}
      </svg>
      {done && <div className="sp-verdict sp-verdict--ok" role="status"><b>✔ {t('sp2.run.done', { g: first.gwName, l: first.lineName })}</b>{sorted.length > 1 && <p className="sp-dim">{t('sp2.run.dups', { n: sorted.length - 1 })}</p>}</div>}
    </div>
  )
}
