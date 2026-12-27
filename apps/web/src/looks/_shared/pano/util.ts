/* Малки помощници за панорамата (общо): размер на елемент, форматиране на числа и време. */
import { rectOf } from '../../../core/zoom'
import { useEffect, useState } from 'react'
import { getLang, t } from '../../../i18n'
import { hhmm } from '../fmt'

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

/** без движение: по настройката „Движение“ (data-motion на <html>), не направо по Windows */
export const reducedMotion = () => typeof document !== 'undefined' && document.documentElement.getAttribute('data-motion') !== 'full'
const locale = () => (getLang() === 'bg' ? 'bg-BG' : 'en-GB')
export const num = (n: number | null | undefined, d = 0): string => (n == null || !Number.isFinite(n) ? '—' : n.toLocaleString(locale(), { maximumFractionDigits: d }))
export function short(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  const a = Math.abs(n)
  if (a >= 1e6) return `${(n / 1e6).toLocaleString(locale(), { maximumFractionDigits: 1 })}M`
  if (a >= 1e4) return `${Math.round(n / 1e3)}k`
  if (a >= 1e3) return `${(n / 1e3).toLocaleString(locale(), { maximumFractionDigits: 1 })}k`
  return String(Math.round(n))
}
export const pct = (n: number | null | undefined, d = 0) => (n == null || !Number.isFinite(n) ? '—' : `${n.toFixed(d)}%`)
export function ago(iso: string | number | null | undefined): string {
  if (iso == null) return '—'
  const s = Math.max(0, Math.round((Date.now() - (typeof iso === 'number' ? iso : new Date(iso).getTime())) / 1000))
  if (s < 60) return t('pano.ago.s', { n: s })
  if (s < 3600) return t('pano.ago.m', { n: Math.round(s / 60) })
  if (s < 86400) return t('pano.ago.h', { n: Math.round(s / 3600) })
  return t('pano.ago.d', { n: Math.round(s / 86400) })
}
export const typeLabel = (ty: string) => { const k = `pano.pt.${ty.replace('meshtastic-', '')}`; const v = t(k); return v === k ? ty.replace('meshtastic-', '') : v }
export const clock = (ms: number) => hhmm(ms)
