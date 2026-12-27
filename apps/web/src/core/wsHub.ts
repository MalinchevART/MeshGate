/* Единствената WS връзка на приложението (singleton).
 * Всички консуматори (шел LIVE точка, Табло, Пакети …) се абонират тук; връзката се отваря при
 * първия абонат и се затваря ~5 s след последния. Backoff 1→10 s; heartbeat не се брои за данни. */
export type WsState = 'live' | 'reconnect' | 'idle'
export type WsHandler = (msg: unknown) => void

function wsUrl(): string {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}/api/v1/packets/ws`
}

class WsHub {
  private ws: WebSocket | null = null
  private handlers = new Set<WsHandler>()
  private stateListeners = new Set<() => void>()
  private retry: ReturnType<typeof setTimeout> | null = null
  private closeTimer: ReturnType<typeof setTimeout> | null = null
  private attempts = 0
  state: WsState = 'reconnect'
  /** Брой отворени сокети — за тест/диагностика: трябва да е 0 или 1. */
  opened = 0

  subscribe(handler: WsHandler): () => void {
    this.handlers.add(handler)
    if (this.closeTimer) { clearTimeout(this.closeTimer); this.closeTimer = null }
    if (!this.ws && !this.retry) this.connect()
    return () => {
      this.handlers.delete(handler)
      if (this.handlers.size === 0 && !this.closeTimer) {
        this.closeTimer = setTimeout(() => this.shutdown(), 5000)
      }
    }
  }

  onState(l: () => void): () => void {
    this.stateListeners.add(l)
    return () => { this.stateListeners.delete(l) }
  }

  private setState(s: WsState) {
    if (s === this.state) return
    this.state = s
    this.stateListeners.forEach((l) => l())
  }

  private connect() {
    this.retry = null
    let ws: WebSocket
    try { ws = new WebSocket(wsUrl()) } catch { this.scheduleRetry(); return }
    this.ws = ws
    this.opened++
    ws.onopen = () => { this.attempts = 0; this.setState('live') }
    ws.onmessage = (ev) => {
      let msg: unknown = ev.data
      if (typeof ev.data === 'string') { try { msg = JSON.parse(ev.data) } catch { /* суров низ */ } }
      this.handlers.forEach((h) => h(msg))
    }
    ws.onclose = (ev) => {
      if (this.ws !== ws) return                           // №22: затворен стар сокет не пипа новия
      this.ws = null
      this.setState('reconnect')
      if (ev && ev.code === 4401) return                   // №F09: изтекла сесия — без безкрайни опити
      if (this.handlers.size > 0) this.scheduleRetry()
    }
    ws.onerror = () => { try { ws.close() } catch { /* вече затворен */ } }
  }

  private scheduleRetry() {
    const delay = Math.min(1000 * 2 ** this.attempts, 10_000)
    this.attempts++
    this.retry = setTimeout(() => this.connect(), delay)
  }

  private shutdown() {
    this.closeTimer = null
    if (this.retry) { clearTimeout(this.retry); this.retry = null }
    const ws = this.ws
    this.ws = null
    try { ws?.close() } catch { /* вече затворен */ }
    this.setState('reconnect')
  }
}

export const wsHub = new WsHub()
