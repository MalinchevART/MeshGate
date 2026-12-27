/* Малки примитиви за графики в пиксели (SVG без viewBox-мащабиране → текстът остава ≥15 px на всеки екран).
 * Само токени: цветовете идват като var(--…) от обекта или палитрата. */
import { rectOf } from '../../core/zoom'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { getLang, t } from '../../i18n'
import { hhmm, hhmmss, dateHhmm } from '../_shared/fmt'

export function useSize<T extends HTMLElement = HTMLDivElement>(minW = 40): [(el: T | null) => void, { w: number; h: number }] {
  const [el, setEl] = useState<T | null>(null)
  const [s, set] = useState({ w: 0, h: 0 })
  useEffect(() => {
    if (!el) return
    const upd = () => { const r = rectOf(el); set((o) => (Math.abs(o.w - r.width) < 1 && Math.abs(o.h - r.height) < 1 ? o : { w: Math.max(minW, r.width), h: r.height })) }
    const ro = new ResizeObserver(upd); ro.observe(el); upd()
    return () => ro.disconnect()
  }, [el, minW])
  return [setEl, s]
}

export const locale = () => (getLang() === 'bg' ? 'bg-BG' : 'en-GB')
export const num = (n: number | null | undefined, d = 0): string => (n == null || !Number.isFinite(n) ? '—' : n.toLocaleString(locale(), { maximumFractionDigits: d }))
/** кратко: 1,2k · 3,4M */
export function short(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  const a = Math.abs(n)
  if (a >= 1e6) return `${(n / 1e6).toLocaleString(locale(), { maximumFractionDigits: 1 })}M`
  if (a >= 1e4) return `${Math.round(n / 1e3)}k`
  if (a >= 1e3) return `${(n / 1e3).toLocaleString(locale(), { maximumFractionDigits: 1 })}k`
  return String(Math.round(n))
}
export const clock = (ms: number, sec = false) => (sec ? hhmmss(ms) : hhmm(ms))
export const dayClock = (ms: number) => dateHhmm(ms)
export const pct = (n: number | null | undefined, d = 0) => (n == null || !Number.isFinite(n) ? '—' : `${n.toFixed(d)}%`)

export function ago(iso: string | number | null | undefined, now = Date.now()): string {
  if (iso == null) return '—'
  const s = Math.max(0, Math.round((now - (typeof iso === 'number' ? iso : new Date(iso).getTime())) / 1000))
  if (s < 60) return t('noc.ago.s', { n: s })
  if (s < 3600) return t('noc.ago.m', { n: Math.round(s / 60) })
  if (s < 86400) return t('noc.ago.h', { n: Math.round(s / 3600) })
  return t('noc.ago.d', { n: Math.round(s / 86400) })
}

const pathOf = (vals: number[], w: number, h: number, max: number, pad = 1) => {
  const n = vals.length
  if (n === 0) return { line: '', area: '' }
  const x = (i: number) => (n === 1 ? 0 : (i / (n - 1)) * w)
  const y = (v: number) => h - pad - (Math.min(v, max) / (max || 1)) * (h - 2 * pad)
  let line = ''
  vals.forEach((v, i) => { line += `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}` })
  return { line, area: `${line}L${x(n - 1).toFixed(1)},${h}L0,${h}Z` }
}

/** Спарклайн: линия + лека площ + точка на последната стойност (Тъфти: по-голямо мастило за данните, нула рамка) */
export function Spark({ values, w = 120, h = 28, color = 'var(--accent-primary)', max, dot = true, area = true, label }: {
  values: number[]; w?: number; h?: number; color?: string; max?: number; dot?: boolean; area?: boolean; label?: string
}) {
  const m = max ?? Math.max(1, ...values)
  const { line, area: ar } = pathOf(values, w, h, m)
  const n = values.length
  const lastY = n ? h - 1 - (Math.min(values[n - 1], m) / m) * (h - 2) : 0
  return (
    <svg width={w} height={h} className="noc-spark" role="img" aria-label={label}>
      {area && ar && <path d={ar} fill={color} opacity={0.16} />}
      {line && <path d={line} fill="none" stroke={color} strokeWidth={1.6} strokeLinejoin="round" />}
      {dot && n > 0 && <circle cx={w} cy={lastY} r={2.6} fill={color} />}
    </svg>
  )
}

/** Хоризонтна диаграма (horizon chart): стойността се „нагъва“ на bands пласта с нарастваща наситеност —
 *  по-висока във височината на реда от обикновена площ при същото място. */
export function Horizon({ values, w, h = 26, color = 'var(--status-danger)', bands = 3, max, hot }: {
  values: number[]; w: number; h?: number; color?: string; bands?: number; max?: number; hot?: number
}) {
  const n = values.length
  const m = (max ?? Math.max(1, ...values)) / bands || 1
  const x = (i: number) => (n <= 1 ? 0 : (i / (n - 1)) * w)
  const layers = Array.from({ length: bands }, (_v, b) => {
    let d = ''
    values.forEach((v, i) => { const y = h - Math.max(0, Math.min(1, (v - b * m) / m)) * h; d += `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y.toFixed(1)}` })
    return d ? `${d}L${w},${h}L0,${h}Z` : ''
  })
  return (
    <svg width={w} height={h} className="noc-horizon" role="img">
      <rect x={0} y={0} width={w} height={h} fill="var(--bg-surface)" opacity={0.6} />
      {layers.map((d, i) => <path key={i} d={d} fill={color} opacity={0.38} />)}
      {hot != null && hot >= 0 && hot < n && <rect x={x(hot) - 1} y={0} width={2} height={h} fill="var(--text-primary)" opacity={0.9} />}
    </svg>
  )
}

/** Ос на времето: ~каноничен брой подписи ≥15 px; тик на кръгли минути/часове */
export function timeTicks(t0: number, t1: number, w: number, minGap = 90): number[] {
  const cand = [60e3, 5 * 60e3, 10 * 60e3, 15 * 60e3, 30 * 60e3, 3600e3, 3 * 3600e3, 6 * 3600e3, 12 * 3600e3]
  const want = Math.max(2, Math.floor(w / minGap))
  const step = cand.find((c) => (t1 - t0) / c <= want) ?? cand[cand.length - 1]
  const out: number[] = []
  for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) out.push(t)
  return out
}

export function Legend({ items }: { items: { color: string; label: ReactNode }[] }) {
  return <span className="noc-legend">{items.map((i, k) => <span key={k}><i style={{ background: i.color }} />{i.label}</span>)}</span>
}

/** общ префикс на имената („Демо възел node…“) се маха, за да личи разликата в тесни клетки */
export function trimCommon(names: string[]): (n: string) => string {
  const L = names.filter((n) => n && !n.startsWith('!'))
  if (L.length < 3) return (n) => n
  let p = L[0]
  for (const n of L) { let i = 0; while (i < p.length && i < n.length && p[i] === n[i]) i++; p = p.slice(0, i) }
  const cut = Math.max(p.lastIndexOf(' '), p.lastIndexOf('-'), p.lastIndexOf('_')) + 1
  const pre = cut >= 5 ? p.slice(0, cut) : p.length >= 8 ? p : ''
  return (n) => (pre && n.startsWith(pre) && n.length > pre.length ? '…' + n.slice(pre.length - (pre.endsWith(' ') ? 0 : 0)) : n)
}
