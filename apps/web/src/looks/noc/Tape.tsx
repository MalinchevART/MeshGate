/* Жива лента: честота на пакетите по секунда (60 с) + последните пакети. Един споделен WS; обновява се на ~0,7 с, не на пакет. */
import { pktType } from '../_shared/ops/monitor'
import { useEffect, useRef, useState } from 'react'
import { EntityChip, Glyph, Tip } from '../../components/kit'
import { usePacketStream } from '../../components/ui'
import { t } from '../../i18n'
import { Link } from '../../core/router'
import { clock, num } from './viz'
import { motionBus } from '../../core/motion/bus'

type Pkt = { id: string; ts: string; topic: string; packet_type: string; node?: string; channel?: string; payload_size?: number }
const parts = (topic: string) => { const p = topic.split('/'); return { channel: p.length >= 5 ? p[p.length - 2] : undefined, node: p[p.length - 1]?.startsWith('!') ? p[p.length - 1] : undefined } }
export const typeLabel = pktType

export default function Tape({ rows = 10 }: { rows?: number }) {
  const stream = usePacketStream()
  const buf = useRef<Pkt[]>([]); const sec = useRef(new Array(60).fill(0)); const total = useRef(0)
  // Е1ж: спрените в мостовете по секунда (от шината) — червено отгоре на стълбчето
  const bsec = useRef(new Array(60).fill(0)); const [brate, setBrate] = useState<number[]>(new Array(60).fill(0)); const [tick, setTick] = useState(0)
  const [list, setList] = useState<Pkt[]>([]); const [rate, setRate] = useState<number[]>(new Array(60).fill(0))
  useEffect(() => {
    stream.onDataBind((msg) => {
      const m = msg as { type?: string; data?: Pkt } | null
      if (!m || m.type !== 'packet' || !m.data) return
      buf.current.push({ ...m.data, ...parts(m.data.topic) }); if (buf.current.length > 40) buf.current.shift()
      sec.current[59] += 1; total.current += 1
    })
    const offB = motionBus.subscribe((e) => { if (e.k === 'block' && !e.replay) bsec.current[59] += e.n })
    const flush = setInterval(() => { setList(buf.current.slice(-rows).reverse()) }, 700)
    const shift = setInterval(() => { sec.current = [...sec.current.slice(1), 0]; bsec.current = [...bsec.current.slice(1), 0]; setRate([...sec.current]); setBrate([...bsec.current]); setTick((x) => x + 1) }, 1000)
    return () => { stream.onDataBind(null); offB(); clearInterval(flush); clearInterval(shift) }
  }, [stream.onDataBind, rows])
  const cur = rate[58] ?? 0
  return (
    <div className="noc-tape">
      <div className="noc-tape__rate">
        <Tip text={t('noc.tape.rate_hint')}><span tabIndex={0}><b>{num(cur)}</b><small> {t('noc.tape.pps')}</small></span></Tip>
        <Bars rate={rate.slice(0, 59)} blk={brate.slice(0, 59)} tick={tick} />
      </div>
      {!list.length ? <div className="noc-empty">{t('noc.tape.empty')}</div> : (
        <ol className="noc-tape__list">{list.map((p, i) => (
          <li key={`${p.id}${i}`}>
            <span className="noc-dim">{clock(new Date(p.ts).getTime(), true)}</span>
            <span className="noc-tape__ty">{typeLabel(p.packet_type)}</span>
            {p.node ? <EntityChip kind="node" id={p.node} /> : <Glyph id="unknown" />}
            {p.channel && <span className="noc-dim">#{p.channel}</span>}
          </li>))}</ol>)}
      <Link to="/packets" className="noc-link">{t('noc.tape.all')} →</Link>
    </div>
  )
}

/** Е1ж: стълбчетата по секунда влизат отдясно (лентата се плъзга с една колона всяка секунда); спрените — червено отгоре */
function Bars({ rate, blk, tick }: { rate: number[]; blk: number[]; tick: number }) {
  const W = 236, H = 38, n = rate.length, bw = W / n
  const max = Math.max(1, ...rate.map((v, i) => v + (blk[i] ?? 0)))
  return (
    <div className="mv-slide noc-tape__bars" style={{ width: W, height: H }}>
      <svg key={tick} width={W} height={H} style={{ ['--mv-step' as any]: `${bw}px` }} role="img" aria-label={t('noc.tape.rate_hint')}>
        {rate.map((v, i) => {
          const h = (v / max) * (H - 2), hb = ((blk[i] ?? 0) / max) * (H - 2)
          return <g key={i}>
            {v > 0 && <rect x={i * bw + 0.5} y={H - h} width={Math.max(1, bw - 1)} height={h} rx={1} style={{ fill: 'var(--status-success)' }} opacity={i === n - 1 ? 1 : 0.75} />}
            {hb > 0 && <rect x={i * bw + 0.5} y={H - h - hb} width={Math.max(1, bw - 1)} height={hb} rx={1} style={{ fill: 'var(--status-danger)' }} />}
          </g>
        })}
      </svg>
    </div>
  )
}
