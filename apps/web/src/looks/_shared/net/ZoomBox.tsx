/* Прозорец с мащаб. Отваря се ЗАКЛЮЧЕН: колелцето скролва страницата, дърпането не мести нищо; мащабът се сменя само от плъзгача и −/+.
 * „Отключи“ пуска колелцето и дърпането. Колелце, дърпане, −/+, „Събери на екрана“, цял екран и „лупа“ — името под мишката винаги се чете, колкото и да е смалено. */
import { ptIn, uiZoom } from '../../../core/zoom'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { PointerEvent as RPE, ReactNode } from 'react'
import { clampK, fitView, keepIn, zoomAt } from '../../../core/nettree'
import type { View } from '../../../core/nettree'
import { t } from '../../../i18n'
import { HelpQ } from '../help'

export interface Box { x0: number; y0: number; x1: number; y1: number }
export interface ZoomKid { W: number; H: number; body: (k: number) => ReactNode; mini?: ReactNode; focus?: Box | null }
export default function ZoomBox({ make, tools, label, onClear, resetKey, look }: { make: (vw: number, vh: number) => ZoomKid; tools?: ReactNode; label: string; onClear: () => void; resetKey: string; look: string }) {
  const [el, setEl] = useState<HTMLDivElement | null>(null)
  const [sz, setSz] = useState({ w: 0, h: 0 }), [wide, setWide] = useState(false), [v, setV] = useState<View | null>(null), [tip, setTip] = useState<{ x: number; y: number; s: string } | null>(null)
  const [free, setFree] = useState(false), freeRef = useRef(false); freeRef.current = free
  const drag = useRef<{ x: number; y: number; v: View; moved: boolean } | null>(null), hush = useRef(false)
  useEffect(() => { if (!el) return; const f = () => setSz({ w: el.clientWidth, h: el.clientHeight }); const ro = new ResizeObserver(f); ro.observe(el); f(); return () => ro.disconnect() }, [el])
  const K = sz.w > 50 && sz.h > 50 ? make(sz.w, sz.h) : null
  const fit = K ? fitView(K.W, K.H, sz.w, sz.h) : { k: 1, x: 0, y: 0 }
  const cur = v ?? fit                                           // v = null: винаги събрано на екрана, и при смяна на размера
  const now = useRef({ cur, fit, K, sz }); now.current = { cur, fit, K, sz }
  useEffect(() => { setV(null) }, [resetKey])
  const set = useCallback((n: View) => { const { K: q, sz: z } = now.current; if (q) setV(keepIn(n, q.W, q.H, z.w, z.h)) }, [])
  const by = (f: number, px = sz.w / 2, py = sz.h / 2) => set(zoomAt(now.current.cur, f, px, py, now.current.fit.k))
  useEffect(() => {
    if (!el) return
    const wheel = (e: WheelEvent) => {
      if (!freeRef.current) return                                         // заключено: скролва се страницата
      const { cur: c, fit: f } = now.current
      if (e.deltaY > 0 && c.k <= f.k * 1.001 && !e.ctrlKey) return         // вече е събрано → страницата се скролва нормално
      e.preventDefault(); const q = ptIn(el, e), n = zoomAt(c, Math.exp(-e.deltaY * .0016), q.x, q.y, f.k)
      if (n.k <= f.k && e.deltaY > 0) setV(null); else set(n)
    }
    el.addEventListener('wheel', wheel, { passive: false }); return () => el.removeEventListener('wheel', wheel)
  }, [el, set])
  useEffect(() => { if (!wide) return; const k = (e: KeyboardEvent) => { if (e.key === 'Escape') setWide(false) }; window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) }, [wide])
  const near = () => { const f = K?.focus; if (!f) return; const w = f.x1 - f.x0 + 60, h = f.y1 - f.y0 + 60, k = clampK(Math.min(sz.w / w, sz.h / h, 1.8), fit.k); set({ k, x: sz.w / 2 - ((f.x0 + f.x1) / 2) * k, y: sz.h / 2 - ((f.y0 + f.y1) / 2) * k }) }
  const down = (e: RPE) => { if (!freeRef.current || e.button !== 0 || e.pointerType === 'touch') return; drag.current = { x: e.clientX, y: e.clientY, v: cur, moved: false } }
  const move = (e: RPE) => {
    const d = drag.current
    if (d) { const z = uiZoom(), dx = (e.clientX - d.x) / z, dy = (e.clientY - d.y) / z; if (!d.moved && Math.hypot(dx, dy) > 5) { d.moved = true; try { el?.setPointerCapture(e.pointerId) } catch { /* без улавяне */ } } if (d.moved) { set({ k: d.v.k, x: d.v.x + dx, y: d.v.y + dy }); setTip(null) } return }
    const s = (e.target as Element).closest?.('[data-tip]')?.getAttribute('data-tip')
    setTip(s ? { ...ptIn(el!, e), s } : null)
  }
  const up = () => { hush.current = !!drag.current?.moved; drag.current = null }
  const pc = Math.round(cur.k * 100)
  return (
    <div className={`zb zb--${look}${wide ? ' zb--wide' : ''}`}>
      <div className="nt-row zb-bar">{tools}<span className="nt-sp" />
        <button type="button" className={`nt-btn zb-lock${free ? ' on' : ''}`} aria-pressed={free} title={t('nt.z.lock_h')} onClick={() => setFree(!free)}>{free ? '🔓' : '🔒'} {t(free ? 'nt.z.free' : 'nt.z.locked')}</button>
        <span className="zb-z" role="group" aria-label={t('nt.z.scale')}>
          <button type="button" className="nt-btn" aria-label={t('nt.z.out')} title={t('nt.z.out')} onClick={() => by(1 / 1.3)}>−</button>
          <input type="range" min={Math.round(Math.log(clampK(0, fit.k)) * 100)} max={Math.round(Math.log(6) * 100)} value={Math.round(Math.log(cur.k) * 100)} aria-label={t('nt.z.scale')} aria-valuetext={`${pc} %`} onChange={(e) => by(Math.exp(Number(e.target.value) / 100) / cur.k)} />
          <button type="button" className="nt-btn" aria-label={t('nt.z.in')} title={t('nt.z.in')} onClick={() => by(1.3)}>+</button><b>{pc} %</b><HelpQ text={t('nt.z.h')} /></span>
        <button type="button" className={`nt-btn${v ? '' : ' on'}`} aria-pressed={!v} onClick={() => setV(null)}>{t('nt.z.fit')}</button>
        <button type="button" className="nt-btn" disabled={!K?.focus} onClick={near}>{t('nt.z.near')}</button>
        <button type="button" className={`nt-btn${wide ? ' on' : ''}`} aria-pressed={wide} onClick={() => setWide(!wide)}>{t(wide ? 'nt.z.unwide' : 'nt.z.wide')}</button>
      </div>
      <div ref={setEl} className={`zb-v${free ? ' free' : ''}${drag.current?.moved ? ' grab' : ''}`} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={() => setTip(null)} onClickCapture={(e) => { if (hush.current) { hush.current = false; e.stopPropagation(); e.preventDefault() } }}>
        {K && <svg width={sz.w} height={sz.h} role="group" aria-label={label} onClick={onClear}><g transform={`translate(${cur.x} ${cur.y}) scale(${cur.k})`}>{K.body(cur.k)}</g></svg>}
        {K && v && v.k > fit.k * 1.15 && K.mini && <svg className="zb-mini" width={210} height={(210 * K.H) / K.W} viewBox={`0 0 ${K.W} ${K.H}`} role="img" aria-label={t('nt.z.mini')} onPointerDown={(e) => { e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect(); const x = ((e.clientX - r.left) / r.width) * K.W, y = ((e.clientY - r.top) / r.height) * K.H; set({ k: cur.k, x: sz.w / 2 - x * cur.k, y: sz.h / 2 - y * cur.k }) }}>{K.mini}<rect x={-cur.x / cur.k} y={-cur.y / cur.k} width={sz.w / cur.k} height={sz.h / cur.k} className="zb-win" /></svg>}
        {tip && <div className="zb-tip" style={{ left: Math.min(tip.x + 16, sz.w - 260), top: tip.y > sz.h - 90 ? tip.y - 60 : tip.y + 18 }}>{tip.s}</div>}
      </div>
    </div>)
}
