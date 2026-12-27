/* Ядрото на слоя за данни — без React, тества се с node:test.
 *
 *  · ДЕДУПЛИКАЦИЯ: N компонента на един и същ endpoint = ЕДНА заявка и ЕДИН таймер
 *    (интервалът е най-малкият от абонатите).
 *  · КЕШ: нов абонат получава последните данни веднага; презарежда се само ако са
 *    по-стари от maxAge (по подразбиране половин интервал) — бърза смяна на страници без бурст.
 *  · ПАУЗА: при скрит таб таймерите спират; при връщане — веднага опресняване на остарялото.
 *  · Грешка не изтрива последните добри данни (error се вдига отделно). */
export interface LiveSnap<T = unknown> {
  data: T | undefined
  error: Error | null
  loading: boolean
  /** ms epoch на последния успех; 0 = още няма */
  updatedAt: number
}

interface Entry {
  key: string
  snap: LiveSnap
  subs: Map<number, { interval: number; maxAge: number }>
  listeners: Set<() => void>
  timer: ReturnType<typeof setTimeout> | null
  inflight: Promise<void> | null
}

export type Fetcher = (endpoint: string) => Promise<unknown>

export class LiveStore {
  private entries = new Map<string, Entry>()
  private visible = true
  private seq = 0
  fetchCount = 0

  private fetcher: Fetcher
  private now: () => number

  constructor(fetcher: Fetcher, now: () => number = () => Date.now()) {
    this.fetcher = fetcher
    this.now = now
  }

  private entry(key: string): Entry {
    let e = this.entries.get(key)
    if (!e) {
      e = { key, snap: { data: undefined, error: null, loading: true, updatedAt: 0 }, subs: new Map(),
        listeners: new Set(), timer: null, inflight: null }
      this.entries.set(key, e)
    }
    return e
  }

  getSnapshot<T = unknown>(endpoint: string): LiveSnap<T> {
    return this.entry(endpoint).snap as LiveSnap<T>
  }

  /** Абонира се; interval 0 = еднократно (с кеш). Връща функция за отписване. */
  subscribe(endpoint: string, interval: number, listener: () => void, maxAge?: number): () => void {
    const e = this.entry(endpoint)
    const id = ++this.seq
    e.subs.set(id, { interval, maxAge: maxAge ?? (interval > 0 ? interval / 2 : 10_000) })
    e.listeners.add(listener)
    const age = this.now() - e.snap.updatedAt
    const need = Math.min(...[...e.subs.values()].map((s) => s.maxAge))
    if (e.snap.updatedAt === 0 || age > need) void this.fetchNow(e)
    this.schedule(e)
    return () => {
      e.subs.delete(id)
      e.listeners.delete(listener)
      if (e.subs.size === 0 && e.timer) { clearTimeout(e.timer); e.timer = null }
      else this.schedule(e)
      if (e.subs.size === 0) {                               // №25: запис без абонати се маха след кратко изчакване
        const gc = setTimeout(() => {
          if (e.subs.size === 0 && !e.inflight && this.entries.get(e.key) === e) this.entries.delete(e.key)
        }, 60_000) as unknown as { unref?: () => void }
        gc.unref?.()
      }
    }
  }

  refresh(endpoint: string): Promise<void> {
    return this.fetchNow(this.entry(endpoint), true)
  }

  setVisible(v: boolean): void {
    if (v === this.visible) return
    this.visible = v
    for (const e of this.entries.values()) {
      if (!v) { if (e.timer) { clearTimeout(e.timer); e.timer = null } continue }
      if (e.subs.size === 0) continue
      const need = Math.min(...[...e.subs.values()].map((s) => s.maxAge))
      if (this.now() - e.snap.updatedAt > need) void this.fetchNow(e)
      this.schedule(e)
    }
  }

  private emit(e: Entry, snap: LiveSnap): void {
    e.snap = snap
    e.listeners.forEach((l) => l())
  }

  private fetchNow(e: Entry, force = false): Promise<void> {
    if (e.inflight) {                                       // дедупликация на заявките в полет
      // №16: принудително обновяване след действие на потребителя — не връщаме заявка, тръгнала преди него
      return force ? e.inflight.then(() => this.fetchNow(e, true)) : e.inflight
    }
    if (!this.visible && !force) return Promise.resolve()
    this.fetchCount++
    e.inflight = this.fetcher(e.key)
      .then((data) => this.emit(e, { data, error: null, loading: false, updatedAt: this.now() }))
      .catch((err) => this.emit(e, { ...e.snap, error: err instanceof Error ? err : new Error(String(err)), loading: false }))
      .finally(() => { e.inflight = null })
    return e.inflight
  }

  private schedule(e: Entry): void {
    if (e.timer) { clearTimeout(e.timer); e.timer = null }
    if (!this.visible || e.subs.size === 0) return
    const ivs = [...e.subs.values()].map((s) => s.interval).filter((n) => n > 0)
    if (!ivs.length) return
    const iv = Math.min(...ivs)
    e.timer = setTimeout(() => {
      e.timer = null
      void this.fetchNow(e).finally(() => this.schedule(e))
    }, iv)
  }
}
