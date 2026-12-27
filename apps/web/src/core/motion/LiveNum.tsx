/* Е1ж — живо число: при нова стойност се „брои“ плавно до нея (≈0,6 s) и светва за миг. Движение „изключено“ → веднага. */
import { useEffect, useRef, useState } from 'react'
import { usePrefs } from '../prefs'
import './motion.css'

const fmt = (n: number) => Math.round(n).toLocaleString('bg-BG')
export default function LiveNum({ v, format = fmt }: { v: number | null | undefined; format?: (n: number) => string }) {
  const { motion } = usePrefs()
  const [shown, setShown] = useState<number | null>(v ?? null)
  const [flash, setFlash] = useState(false)
  const from = useRef<number | null>(v ?? null)
  useEffect(() => {
    if (v == null) { setShown(null); from.current = null; return }
    const a = from.current
    from.current = v
    if (a == null || a === v || motion === 'off') { setShown(v); return }
    setFlash(true)
    const t0 = performance.now(), dur = 600
    let raf = 0
    const step = (now: number) => {
      const u = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - u, 3)
      setShown(a + (v - a) * e)
      if (u < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    const tm = setTimeout(() => setFlash(false), 700)
    return () => { cancelAnimationFrame(raf); clearTimeout(tm) }
  }, [v, motion])
  return <span className={`mv-num${flash ? ' mv-num--flash' : ''}`}>{shown == null ? '—' : format(shown)}</span>
}
