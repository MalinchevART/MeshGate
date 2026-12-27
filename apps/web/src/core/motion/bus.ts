/* Е1ж „Живият език“ — шина на живите събития (едно място за всички графики).
 *  · heard  — пакет, чут от гейт (WS „packet“: гейтът е възелът от темата)
 *  · block  — мост е спрял пакети между две отчитания (WS „bridge.counters“ на 2 s: разлика в since_start.blocked;
 *             защитата е тази, чийто брояч за последната минута е пораснал най-много)
 * Пази последните 30 s за „⟲ Какво стана току-що“ (повторение при ½ скорост, събитията носят replay: true).
 * Отваря WS само докато има абонати (през wsHub — пак една връзка за цялото приложение). */
import { wsHub } from '../wsHub'

export type MEv =
  | { k: 'heard'; gw: string; ch?: string; from?: string | null; t: number; replay?: boolean }
  | { k: 'block'; bridge: string; name: string; guard: string | null; n: number; t: number; replay?: boolean }
type Snap = { blocked: number; g: Record<string, number> }
type Fn = (e: MEv) => void

const KEEP_MS = 30_000

class MotionBus {
  private subs = new Set<Fn>()
  private ring: MEv[] = []
  private prev: Record<string, Snap> = {}
  private off: (() => void) | null = null
  private timers: ReturnType<typeof setTimeout>[] = []
  replaying = false
  private replayL = new Set<() => void>()

  subscribe(fn: Fn): () => void {
    this.subs.add(fn)
    if (!this.off) this.off = wsHub.subscribe((m) => this.onWs(m))
    return () => {
      this.subs.delete(fn)
      if (!this.subs.size && this.off) { this.off(); this.off = null; this.prev = {} }   // при връщане първото отчитане е ново начало, не „спря 4800“
    }
  }

  /** WS съобщение → събития (публично заради тестовете) */
  onWs(m: unknown): void {
    const msg = m as { type?: string; data?: any } | null
    if (!msg || !msg.data) return
    const now = Date.now()
    if (msg.type === 'packet') {
      const d = msg.data
      if (typeof d.node === 'string' && d.node) this.emit({ k: 'heard', gw: d.node.toLowerCase(), ch: d.channel ?? undefined, from: typeof d.from === 'string' ? d.from.toLowerCase() : null, t: now })
      return
    }
    if (msg.type === 'bridge.counters' && msg.data.bridges) {
      for (const [id, b] of Object.entries<any>(msg.data.bridges)) {
        if (b?.since_start?.blocked == null) continue      // липсващ брояч не е 0 (иначе следващото отчитане ще е лъжливо събитие)
        const blocked = Number(b.since_start.blocked)
        const g: Record<string, number> = {}
        for (const [gn, w] of Object.entries<any>(b?.guards ?? {})) g[gn] = Number(w?.m1?.block ?? 0)
        const p = this.prev[id]
        this.prev[id] = { blocked, g }
        if (!p) continue                                   // първото отчитане е само начало, не събитие
        const n = blocked - p.blocked
        if (n <= 0) continue                               // рестарт на api нулира броячите → няма събитие
        let guard: string | null = null, best = 0
        for (const [gn, v] of Object.entries(g)) { const dv = v - (p.g[gn] ?? 0); if (dv > best) { best = dv; guard = gn } }
        if (!guard) for (const [gn, v] of Object.entries(g)) if (v > best) { best = v; guard = gn }
        this.emit({ k: 'block', bridge: id, name: String(b?.name ?? id), guard, n, t: now })
      }
    }
  }

  private emit(e: MEv): void {
    if (!e.replay) {
      this.ring.push(e)
      const cut = Date.now() - KEEP_MS
      while (this.ring.length && this.ring[0].t < cut) this.ring.shift()
      if (this.ring.length > 600) this.ring.splice(0, this.ring.length - 600)
    }
    this.subs.forEach((f) => { try { f(e) } catch { /* една графика не спира другите */ } })
  }

  /** колко събития има за повторение */
  recentCount(): number { const cut = Date.now() - KEEP_MS; return this.ring.filter((e) => e.t >= cut).length }

  /** пакети в секунда за последните 10 s (за „дишането“) */
  rate(): number { const cut = Date.now() - 10_000; return this.ring.filter((e) => e.k === 'heard' && e.t >= cut).length / 10 }

  /** ⟲ повтаря последните 30 s при ½ скорост; връща продължителността в ms */
  replay(speed = 0.5): number {
    this.stopReplay()
    const cut = Date.now() - KEEP_MS
    const list = this.ring.filter((e) => e.t >= cut)
    if (!list.length) return 0
    const t0 = list[0].t
    this.replaying = true; this.replayL.forEach((l) => l())
    list.forEach((e) => this.timers.push(setTimeout(() => this.emit({ ...e, replay: true }), (e.t - t0) / speed)))
    const total = (list[list.length - 1].t - t0) / speed + 400
    this.timers.push(setTimeout(() => { this.replaying = false; this.timers = []; this.replayL.forEach((l) => l()) }, total))
    return total
  }
  stopReplay(): void { this.timers.forEach(clearTimeout); this.timers = []; if (this.replaying) { this.replaying = false; this.replayL.forEach((l) => l()) } }
  onReplay(l: () => void): () => void { this.replayL.add(l); return () => { this.replayL.delete(l) } }
}

export const motionBus = new MotionBus()

// за проверките в браузъра при разработка (не влиза в изградения продукт)
if ((import.meta as any).env?.DEV) (globalThis as any).__mgMotion = motionBus
