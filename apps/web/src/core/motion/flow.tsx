/* Е1ж — общ слой „частици по пътища“ за живите графики (Sankey, Метро влакчета, Конвейер …).
 * Графиката рисува своето SVG както досега; отгоре стои прозрачен canvas със същия размер. Пътят е функция u∈[0,1] → [x, y].
 *  · rate — частици в секунда (постоянният поток по данните от API)
 *  · handle.spawn(...) — една частица от истинско събитие (чут пакет, спрян пакет), и при ⟲ повторение
 *  · kill — частицата е спрян пакет: червена, спира в killAt и се пръска (splash) или отскача встрани (bounce)
 * Върти се само на общата верига (ticker): „спокойно“/„изключено“ и скрит раздел = празен слой, нула работа. */
import { useEffect, useRef, useSyncExternalStore } from 'react'
import type { MutableRefObject } from 'react'
import { cssColor } from './color'
import { liveNow, motionFull, motionLevel, onTick, subscribeMotion } from './ticker'
import './motion.css'

import type { Pt } from './paths'
export type { Pt } from './paths'
export type End = 'splash' | 'bounce' | 'stop'
export interface FlowPath {
  id: string; pt: Pt; rate: number; color: string
  /** дял от постоянния поток, който е спрян (0…1) */ kill?: number
  /** къде по пътя спира спреният (по подразбиране близо до края) */ killAt?: () => number
  end?: End; shape?: 'dot' | 'train'; speed?: number; dim?: boolean
}
export interface Spawn { path?: string; pt?: Pt; color?: string; kill?: boolean; killAt?: number; end?: End; shape?: 'dot' | 'train'; speed?: number; big?: boolean }
export interface FlowHandle { spawn: (s: Spawn) => boolean }

type Part = { pt: Pt; len: number; u: number; sp: number; col: string; kcol: string; kill: boolean; killAt: number; end: End; shape: 'dot' | 'train'; dim: boolean; big: boolean
  free?: { x: number; y: number; vx: number; vy: number; age: number } }
type Burst = { x: number; y: number; age: number; col: string; hold: boolean }

const lenOf = (pt: Pt): number => { let L = 0, [px, py] = pt(0); for (let i = 1; i <= 16; i++) { const [x, y] = pt(i / 16); L += Math.hypot(x - px, y - py); px = x; py = y } return Math.max(1, L) }

export function useFlow(): MutableRefObject<FlowHandle | null> { return useRef<FlowHandle | null>(null) }

export function FlowCanvas({ w, h, paths, handle, max = 260 }: { w: number; h: number; paths: FlowPath[]; handle?: MutableRefObject<FlowHandle | null>; max?: number }) {
  const cv = useRef<HTMLCanvasElement | null>(null)
  const pr = useRef(paths)
  pr.current = paths
  const motion = useSyncExternalStore(subscribeMotion, motionLevel, () => 'off')   // самият data-motion (и при смяна в Windows)
  const parts = useRef<Part[]>([])
  const bursts = useRef<Burst[]>([])
  const lens = useRef(new Map<Pt, number>())

  useEffect(() => {
    const c = cv.current
    if (!c || w <= 0 || h <= 0) return
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    c.width = Math.round(w * dpr); c.height = Math.round(h * dpr)
    const ctx = c.getContext('2d')
    if (!ctx) return
    const L = (pt: Pt) => { let v = lens.current.get(pt); if (v == null) { v = lenOf(pt); if (lens.current.size > 400) lens.current.clear(); lens.current.set(pt, v) } return v }
    const add = (pt: Pt, col: string, o: { kill?: boolean; killAt?: number; end?: End; shape?: 'dot' | 'train'; speed?: number; dim?: boolean; big?: boolean }) => {
      if (parts.current.length >= max) return false
      const len = L(pt)
      parts.current.push({ pt, len, u: 0, sp: (o.speed ?? 150) * (0.85 + Math.random() * 0.3) / len, col: cssColor(col), kcol: cssColor('var(--status-danger)'),
        kill: !!o.kill, killAt: o.killAt ?? 0.86 + Math.random() * 0.1, end: o.end ?? 'splash', shape: o.shape ?? 'dot', dim: !!o.dim, big: !!o.big })
      return true
    }
    if (handle) handle.current = {
      spawn: (s) => {
        if (!liveNow()) return false   // скрит раздел / не „пълно“: нищо не се трупа за по-късно
        const p = s.path ? pr.current.find((x) => x.id === s.path) : undefined
        const pt = s.pt ?? p?.pt
        if (!pt) return false
        return add(pt, s.color ?? p?.color ?? 'var(--accent-primary)', { kill: s.kill, killAt: s.killAt ?? (s.kill ? p?.killAt?.() : undefined), end: s.end ?? p?.end, shape: s.shape ?? p?.shape, speed: s.speed ?? p?.speed, big: s.big ?? true })
      },
    }
    const acc = new Map<string, number>()
    const draw = () => {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, w, h)
      for (const p of parts.current) {
        // спреният пакет почервенява малко преди мястото, където го спират (влакчето е червено през целия път)
        ctx.fillStyle = p.kill && (p.free || p.shape === 'train' || p.u > p.killAt - 0.18) ? p.kcol : p.col
        if (p.free) {
          const f = p.free
          ctx.globalAlpha = Math.max(0, 0.95 - f.age * 1.4)
          ctx.beginPath(); ctx.arc(f.x, f.y, 3.6, 0, 7); ctx.fill()
          continue
        }
        const a = p.dim ? 0.18 : 1
        const [x, y] = p.pt(p.u)
        if (p.shape === 'train') {
          const [bx, by] = p.pt(Math.max(0, p.u - 2 / p.len))
          const ang = Math.atan2(y - by, x - bx)
          ctx.save(); ctx.translate(x, y); ctx.rotate(ang); ctx.globalAlpha = 0.95 * a
          for (let k = 0; k < 2; k++) { ctx.beginPath(); ctx.roundRect?.(-10 - k * 11, -3.5, 9, 7, 3); if (!ctx.roundRect) ctx.rect(-10 - k * 11, -3.5, 9, 7); ctx.fill() }
          ctx.restore()
        } else {
          const r = p.big ? 3.8 : 3
          for (let k = 4; k >= 1; k--) {
            const [tx, ty] = p.pt(Math.max(0, p.u - (k * 5) / p.len))
            ctx.globalAlpha = (0.5 - k * 0.1) * a
            ctx.beginPath(); ctx.arc(tx, ty, r * (1 - k * 0.15), 0, 7); ctx.fill()
          }
          ctx.globalAlpha = 0.95 * a
          ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill()
          if (p.big) { ctx.globalAlpha = 0.25 * a; ctx.beginPath(); ctx.arc(x, y, r * 2.2, 0, 7); ctx.fill() }
        }
      }
      for (const b of bursts.current) {
        ctx.globalAlpha = Math.max(0, 0.9 - b.age * (b.hold ? 0.9 : 1.6)); ctx.strokeStyle = b.col; ctx.lineWidth = 2.4
        ctx.beginPath(); ctx.arc(b.x, b.y, 5 + Math.min(b.age, 0.6) * 34, 0, 7); ctx.stroke()
        if (b.hold) { ctx.fillStyle = b.col; ctx.globalAlpha = Math.max(0, 0.8 - b.age * 0.7); ctx.beginPath(); ctx.arc(b.x, b.y, 4, 0, 7); ctx.fill() }
      }
      ctx.globalAlpha = 1
    }
    const off = onTick((dt) => {
      for (const p of pr.current) {
        if (p.rate <= 0) continue
        let v = (acc.get(p.id) ?? Math.random()) + dt * Math.min(8, p.rate)
        while (v >= 1) { v -= 1; add(p.pt, p.color, { kill: !!p.kill && Math.random() < p.kill, killAt: p.killAt?.(), end: p.end, shape: p.shape, speed: p.speed, dim: p.dim }) }
        acc.set(p.id, v)
      }
      const P = parts.current, B = bursts.current
      for (let i = P.length - 1; i >= 0; i--) {
        const p = P[i]
        if (p.free) {
          const f = p.free; f.age += dt; f.x += f.vx * dt; f.y += f.vy * dt; f.vy += 60 * dt
          if (f.age > 0.7) P.splice(i, 1)
          continue
        }
        p.u += dt * p.sp
        if (p.kill && p.u >= p.killAt) {
          const [x, y] = p.pt(p.killAt)
          if (p.end === 'bounce') { p.free = { x, y, vx: 110 + Math.random() * 90, vy: -30 + Math.random() * 40, age: 0 }; B.push({ x, y, age: 0.25, col: p.kcol, hold: false }) }
          else { B.push({ x, y, age: 0, col: p.kcol, hold: p.end === 'stop' }); P.splice(i, 1) }
        } else if (p.u >= 1) P.splice(i, 1)
      }
      for (let i = B.length - 1; i >= 0; i--) { B[i].age += dt * 1.1; if (B[i].age > (B[i].hold ? 1.2 : 0.6)) B.splice(i, 1) }
      draw()
    })
    return () => { off(); if (handle) handle.current = null }
  }, [w, h, max]) // eslint-disable-line react-hooks/exhaustive-deps

  // „спокойно“ / „изключено“: веригата не идва тук — слоят се изчиства веднага
  useEffect(() => {
    if (motionFull()) return
    parts.current = []; bursts.current = []
    const c = cv.current, ctx = c?.getContext('2d')
    if (c && ctx) { ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, c.width, c.height) }
  }, [motion])

  return <canvas ref={cv} className="mv-flow" style={{ width: w, height: h }} aria-hidden="true" />
}

export { bezPt, polyPt, uAtX, vertexU } from './paths'
