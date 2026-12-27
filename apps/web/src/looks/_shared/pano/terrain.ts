/* Детерминиран „терен“: хребет от сумa на синусоиди (без случайност → еднакъв при всяко рисуване). */
export function noise1(x: number, seed: number): number {
  return Math.sin(x * 1.0 + seed) * 0.5 + Math.sin(x * 2.3 + seed * 1.7) * 0.28 + Math.sin(x * 5.1 + seed * 2.9) * 0.14 + Math.sin(x * 11.7 + seed * 0.7) * 0.06
}

/** SVG път (затворен надолу) за хребет: висока амплитуда amp (0..1) от височината h, ощипване със seed */
export function ridgePath(w: number, h: number, freq: number, amp: number, seed: number): string {
  const n = 120
  let d = `M0,${h}`
  for (let i = 0; i <= n; i++) {
    const x = (i / n) * w
    const v = noise1((i / n) * freq, seed)
    const y = h - (0.22 + 0.5 * amp + v * 0.5 * amp) * h
    d += ` L${x.toFixed(1)},${y.toFixed(1)}`
  }
  return d + ` L${w},${h} Z`
}
