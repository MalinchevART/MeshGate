/* Дърпане на стрелка между канал отляво и канал отдясно; работи и с два клика и с клавиатура. Портовете носят data-port="a|канал" / "b|канал". */
import { ptIn } from '../../../core/zoom'
import { useCallback, useRef, useState } from 'react'
import type { PointerEvent as RPE } from 'react'

export interface Pull { side: 'a' | 'b'; ch: string; x: number; y: number; moved: boolean }
const portAt = (x: number, y: number) => { const el = document.elementFromPoint(x, y)?.closest('[data-port]'); const v = el?.getAttribute('data-port'); return v ? { side: v[0] as 'a' | 'b', ch: v.slice(2) } : null }

export function useWire(onAdd?: (a: string, b: string) => void) {
  const svg = useRef<SVGSVGElement>(null)
  const [pull, setPull] = useState<Pull | null>(null)
  const cur = useRef<Pull | null>(null)
  const put = (p: Pull | null) => { cur.current = p; setPull(p) }
  const at = (e: { clientX: number; clientY: number }) => ptIn(svg.current!, e)
  const join = useCallback((f: { side: 'a' | 'b'; ch: string }, to: { side: 'a' | 'b'; ch: string }) => { if (f.side !== to.side) onAdd?.(f.side === 'a' ? f.ch : to.ch, f.side === 'a' ? to.ch : f.ch) }, [onAdd])
  const start = (side: 'a' | 'b', ch: string) => (e: RPE) => {
    if (!onAdd || e.button !== 0) return
    e.preventDefault(); e.stopPropagation()
    const p = cur.current                                    // вторият клик от другата страна завършва връзката
    if (p && !p.moved && p.side !== side) { put(null); join(p, { side, ch }); return }
    const sx = e.clientX, sy = e.clientY
    put({ side, ch, ...at(e), moved: false })
    const move = (m: PointerEvent) => { const q = cur.current; if (q) put({ ...q, ...at(m), moved: q.moved || Math.hypot(m.clientX - sx, m.clientY - sy) > 6 }) }
    const up = (u: PointerEvent) => {
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up)
      const q = cur.current; if (!q) return
      if (!q.moved) return                                   // само клик → чака втория
      const to = portAt(u.clientX, u.clientY); put(null); if (to) join(q, to)
    }
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up)
  }
  const key = (side: 'a' | 'b', ch: string) => (e: { key: string; preventDefault: () => void }) => {
    if (!onAdd || (e.key !== 'Enter' && e.key !== ' ')) return
    e.preventDefault(); const p = cur.current
    if (p && p.side !== side) { put(null); join(p, { side, ch }) } else put({ side, ch, x: 0, y: 0, moved: false })
  }
  return { svg, pull, start, key, cancel: () => put(null) }
}
