import { rectOf } from '../../core/zoom'
import { useCallback, useEffect, useState } from 'react'

/** ширина на контейнера (px) — SVG картите се рисуват 1:1, за да са шрифтовете истински ≥15 px. Callback ref: работи и когато елементът се появи по-късно. */
export function useWidth<T extends HTMLElement>(min = 320): [(el: T | null) => void, number] {
  const [el, setEl] = useState<T | null>(null)
  const [w, setW] = useState(0)
  const ref = useCallback((n: T | null) => setEl(n), [])
  useEffect(() => {
    if (!el) return
    const ro = new ResizeObserver(() => setW(Math.max(min, Math.round(rectOf(el).width))))
    ro.observe(el)
    setW(Math.max(min, Math.round(rectOf(el).width)))
    return () => ro.disconnect()
  }, [el, min])
  return [ref, w]
}

/** изключено движение (за неща, пуснати от човека, напр. „пусни пакет“ — при „спокойно“ се изиграват) */
export const motionOff = () => { try { return document.documentElement.getAttribute('data-motion') === 'off' } catch { return false } }
