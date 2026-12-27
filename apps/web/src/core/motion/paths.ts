/* Е1ж — пътища за частиците (чисти функции, без DOM — тестват се отделно). */
export type Pt = (u: number) => [number, number]

/** кубична крива Безие */
export const bezPt = (x0: number, y0: number, x1: number, y1: number, x2: number, y2: number, x3: number, y3: number): Pt => (u) => {
  const v = 1 - u
  return [v * v * v * x0 + 3 * v * v * u * x1 + 3 * v * u * u * x2 + u * u * u * x3, v * v * v * y0 + 3 * v * v * u * y1 + 3 * v * u * u * y2 + u * u * u * y3]
}
/** начупена линия през точките (равномерно по дължина) */
export function polyPt(pts: [number, number][]): Pt {
  const seg: number[] = []
  let tot = 0
  for (let i = 1; i < pts.length; i++) { const d = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]); seg.push(d); tot += d }
  return (u) => {
    if (pts.length < 2 || tot <= 0) return pts[0] ?? [0, 0]
    let d = Math.min(1, Math.max(0, u)) * tot
    for (let i = 0; i < seg.length; i++) {
      if (d <= seg[i] || i === seg.length - 1) { const k = seg[i] ? Math.min(1, d / seg[i]) : 0; return [pts[i][0] + (pts[i + 1][0] - pts[i][0]) * k, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * k] }
      d -= seg[i]
    }
    return pts[pts.length - 1]
  }
}
/** на коя част от начупена линия (0…1) е точка с дадено x (за „спира на контролния пункт“) */
export function uAtX(pts: [number, number][], x: number): number {
  let tot = 0, at = 0
  for (let i = 1; i < pts.length; i++) {
    const d = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
    if (at === 0 && ((pts[i - 1][0] <= x && x <= pts[i][0]) || (pts[i][0] <= x && x <= pts[i - 1][0]))) at = tot + d * (pts[i][0] === pts[i - 1][0] ? 0 : (x - pts[i - 1][0]) / (pts[i][0] - pts[i - 1][0])) + 1e-9
    tot += d
  }
  return tot > 0 ? Math.min(1, at / tot) : 0
}
/** u (0…1) на всеки връх на начупена линия — за „спира на ред/пункт № k“ */
export function vertexU(pts: [number, number][]): number[] {
  const acc = [0]
  for (let i = 1; i < pts.length; i++) acc.push(acc[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
  const tot = acc[acc.length - 1] || 1
  return acc.map((v) => v / tot)
}
