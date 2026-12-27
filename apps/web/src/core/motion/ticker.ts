/* Е1ж — ЕДНА анимационна верига за целия екран (пести процесора): всички живи графики се абонират тук.
 * Върти се само докато има абонати, само при движение „пълно“ (data-motion на <html>, което вече уважава
 * „намалено движение“ на Windows) и само при видим раздел (скритият раздел не получава кадри). */
type Tick = (dt: number, now: number) => void
const subs = new Set<Tick>()
let raf = 0
let last = 0

/** текущото ниво на движение: full | calm | off */
export const motionLevel = (): string => (typeof document === 'undefined' ? 'off' : document.documentElement.getAttribute('data-motion') || 'full')
export const motionFull = (): boolean => motionLevel() === 'full'

/** живо ли е сега: движение „пълно“ и видим раздел (иначе събитията не раждат частици/капки) */
export const liveNow = (): boolean => typeof document !== 'undefined' && !document.hidden && motionFull()

function loop(now: number): void {
  raf = 0
  const dt = Math.min(0.1, Math.max(0, (now - last) / 1000))
  last = now
  if (!motionFull()) return                                 // „спокойно“/„изключено“: веригата спира изцяло; рестартира я наблюдателят на data-motion
  if (!document.hidden) subs.forEach((f) => { try { f(dt, now) } catch { /* една графика не спира другите */ } })
  if (subs.size) raf = requestAnimationFrame(loop)
}
function start(): void { if (!raf && subs.size && motionFull()) { last = performance.now(); raf = requestAnimationFrame(loop) } }
let watch: { disconnect: () => void } | null = null

export function onTick(f: Tick): () => void {
  subs.add(f)
  if (!watch && typeof MutationObserver !== 'undefined') {
    const mo = new MutationObserver(() => start())
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-motion'] })
    watch = mo
  }
  start()
  return () => {
    subs.delete(f)
    if (!subs.size && raf) { cancelAnimationFrame(raf); raf = 0 }
  }
}

/** за React: промяна на data-motion (настройката или „намалено движение“ на Windows) — за useSyncExternalStore */
const mlis = new Set<() => void>()
let mobs: { disconnect: () => void } | null = null
export function subscribeMotion(cb: () => void): () => void {
  mlis.add(cb)
  if (!mobs && typeof MutationObserver !== 'undefined') {
    const mo = new MutationObserver(() => mlis.forEach((f) => f()))
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-motion'] })
    mobs = mo
  }
  return () => { mlis.delete(cb); if (!mlis.size && mobs) { mobs.disconnect(); mobs = null } }
}

/** за тестовете */
export const tickerSubs = (): number => subs.size
