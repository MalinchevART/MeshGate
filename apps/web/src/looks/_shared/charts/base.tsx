/* Основа на общите графики: рамка (заглавие + изречение + легенда), размер, подсказка при посочване. Само SVG и токени от палитрата. */
import { rectOf } from '../../../core/zoom'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { dateShort, dayMon, hhmm } from '../fmt'
import './charts.css'

export function useW(initial = 320): [(el: HTMLElement | null) => void, number] {
  const [el, setEl] = useState<HTMLElement | null>(null)
  const [w, setW] = useState(initial)
  useEffect(() => {
    if (!el) return
    const upd = () => setW(Math.max(120, Math.floor(rectOf(el).width)))
    const ro = new ResizeObserver(upd); ro.observe(el); upd()
    return () => ro.disconnect()
  }, [el])
  return [setEl, w]
}

export interface LegendItem { label: string; color: string; note?: string }

/** Рамка: заглавие, едно изречение какво показва, тяло, легенда */
export function ChartFrame({ title, sentence, legend, children, actions }: { title: ReactNode; sentence: ReactNode; legend?: LegendItem[]; children: ReactNode; actions?: ReactNode }) {
  return (
    <figure className="mgc">
      {(title || actions) ? <figcaption className="mgc__head"><b>{title}</b>{actions}</figcaption> : null}
      <p className="mgc__say">{sentence}</p>
      <div className="mgc__body">{children}</div>
      {legend && legend.length > 0 && <ul className="mgc__legend">{legend.map((l) => <li key={l.label}><i style={{ background: l.color }} />{l.label}{l.note && <em> · {l.note}</em>}</li>)}</ul>}
    </figure>
  )
}

export interface TipState { x: number; y: number; content: ReactNode }

/** Подсказка, позиционирана спрямо контейнера на графиката (relative) */
export function ChartTip({ tip, w }: { tip: TipState | null; w: number }) {
  if (!tip) return null
  const flip = tip.x > w * 0.6
  return <div className="mgc__tip" style={{ left: tip.x, top: Math.max(0, tip.y), transform: `translate(${flip ? 'calc(-100% - 12px)' : '12px'}, -50%)` }} role="tooltip">{tip.content}</div>
}

export const INK = 'var(--text-secondary, var(--text-muted))'
export const GRID = 'var(--border-default)'
export const fmtN = (n: number): string => (Math.abs(n) >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : Math.abs(n) >= 1e4 ? `${Math.round(n / 1e3)}k` : Math.abs(n) >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(Math.round(n)))

/** Ос на времето: до 1 ден стъпка → часове (hh:mm); по-едро (30д / 365д) → дни (дд.мм). label = за делението, tip = за подсказката. */
export function axis(t0: number, step: number, n: number, w: number): { ticks: number[]; label: (tm: number) => string; tip: (tm: number) => string } {
  const per = Math.max(2, Math.floor(w / 90))
  if (step >= 86400e3) {
    const k = Math.max(1, Math.ceil(n / per))
    const ticks: number[] = []
    for (let i = 0; i < n; i += k) ticks.push(t0 + i * step)
    return { ticks, label: dayMon, tip: dateShort }
  }
  const ticks: number[] = []
  const st = Math.max(1, Math.ceil((n * step) / 3600e3 / per))
  for (let tm = Math.ceil(t0 / 3600e3) * 3600e3; tm < t0 + n * step; tm += st * 3600e3) ticks.push(tm)
  return { ticks, label: hhmm, tip: hhmm }
}
