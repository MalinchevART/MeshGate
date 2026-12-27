/* Е1ж — малки куки на живия език за графиките (евтини при стотици пакети в секунда: броене в ref, опресняване на 1 s). */
import { useEffect, useRef, useState } from 'react'
import { motionBus } from './bus'
import { liveNow } from './ticker'
import { newIdsStep } from './newIds'
import type { NewIds } from './newIds'

/** колко пакета са чути, откакто данните на графиката са се опреснили (resetKey = самите данни като обект:
 *  ново опресняване = нов обект, дори със същите стойности). Нулира се още при рендера — без двойно броене за кадър. */
export function useHeardTail(resetKey: unknown): number {
  const cnt = useRef(0)
  const key = useRef(resetKey)
  const [, tick] = useState(0)
  if (key.current !== resetKey) { key.current = resetKey; cnt.current = 0 }
  useEffect(() => {
    const off = motionBus.subscribe((e) => { if (e.k === 'heard' && !e.replay) cnt.current++ })
    let last = 0
    const iv = setInterval(() => { if (cnt.current !== last) { last = cnt.current; tick((x) => x + 1) } }, 1000)
    return () => { off(); clearInterval(iv) }
  }, [])
  return cnt.current
}

/** коя защита току-що е хванала пакет (за 1,2 s) — за пулса на сектора ѝ */
export function useGuardPulse(): string | null {
  const [g, setG] = useState<string | null>(null)
  const tm = useRef<ReturnType<typeof setTimeout> | null>(null)
  const raf = useRef(0)
  useEffect(() => {
    const off = motionBus.subscribe((e) => {
      if (e.k !== 'block' || !e.guard) return
      setG(null)
      cancelAnimationFrame(raf.current)
      raf.current = requestAnimationFrame(() => setG(e.guard))
      if (tm.current) clearTimeout(tm.current)
      tm.current = setTimeout(() => setG(null), 1200)
    })
    return () => { off(); cancelAnimationFrame(raf.current); if (tm.current) clearTimeout(tm.current) }
  }, [])
  return g
}

/** Обвивка: дава „опашката“ (чутите от последното опресняване) само на графиката, която я ползва */
export function WithTail({ resetKey, children }: { resetKey: unknown; children: (tail: number) => JSX.Element }) {
  return children(useHeardTail(resetKey))
}

/** кои мостове току-що са спрели пакет (за ~1 s) — за червения пулс на реда/плочката/линията на моста */
export function useBlockFlash(): Record<string, number> {
  const [m, setM] = useState<Record<string, number>>({})
  useEffect(() => {
    const tms = new Set<ReturnType<typeof setTimeout>>()
    const last: Record<string, number> = {}, cnt: Record<string, number> = {}
    let seq = 0
    const off = motionBus.subscribe((e) => {
      if (e.k !== 'block') return
      if (!liveNow()) return
      const n0 = ++seq
      last[e.bridge] = n0
      const c = (cnt[e.bridge] = (cnt[e.bridge] ?? 0) + 1)   // свой брояч на моста: четността рестартира пулса само на него
      setM((p) => ({ ...p, [e.bridge]: c }))
      // изтрива се само ако междувременно не е дошло ново спиране за същия мост (иначе пулсът се къса)
      const tm = setTimeout(() => { tms.delete(tm); if (last[e.bridge] !== n0) return; delete last[e.bridge]; setM((p) => { const n = { ...p }; delete n[e.bridge]; return n }) }, 1000)
      tms.add(tm)
    })
    return () => { off(); tms.forEach(clearTimeout) }
  }, [])
  return m
}

/** нещо, което се появява за първи път, ДОКАТО екранът е отворен (първото зареждане не се брои) — за „строене“ на нова спирка/гейт */
export function useNewIds(ids: string[], ready: boolean): Set<string> {
  const st = useRef<NewIds>({ known: null, fresh: new Map() })
  return newIdsStep(st.current, ids, ready, Date.now())
}

/** ключ за „плъзгане наляво“: мени се САМО когато времевата ос порасне с нова колона при същата стъпка и прозорец, който следва „сега“
 *  (смяна на обхвата/стъпката, местене на четката или опресняване без нова колона не плъзгат) */
export function useSlideKey(t1: number, step: number, follow: boolean): number {
  const r = useRef({ t1, step, k: 0 })
  const c = r.current
  if (step !== c.step || !follow) { c.step = step; c.t1 = t1 }
  else if (t1 > c.t1) { c.t1 = t1; c.k++ }
  return c.k
}
