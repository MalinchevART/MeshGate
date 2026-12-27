/* Е1ж — „сянката“ на манометъра: къде е била стрелката ПРЕДИ ЧАС (чиста функция, тества се отделно).
 * Кофите са [t, t+step) с получени/спрени; делът преди час = същият прозорец, но свършващ в now − 1 ч
 * (кофата, през която минава границата, се взема пропорционално — недовършеният текущ час не се брои за „преди час“).
 * Сянката е върху същата основа като стрелката: shown + (делът преди час − делът сега по същите кофи). */
export type Bucket = { t: number; step: number; recv: number; blk: number }
export function ghostShare(buckets: Bucket[], now: number, shown: number | null, back = 3600e3): number | null {
  if (shown == null) return null
  const cut = now - back
  let R = 0, B = 0, r = 0, b = 0
  for (const k of buckets) {
    if (k.t >= now) continue
    R += k.recv; B += k.blk
    const f = Math.max(0, Math.min(1, (cut - k.t) / k.step))
    r += k.recv * f; b += k.blk * f
  }
  if (R <= 0 || r <= 0) return null
  return Math.max(0, Math.min(100, shown + (b / r - B / R) * 100))
}
