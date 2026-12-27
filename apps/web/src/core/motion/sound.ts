/* Е1ж — звукова сцена (по избор, ИЗКЛЮЧЕНА по подразбиране; за стенния режим): тих тик за спрян пакет, мек тон за нов гейт.
 * Само на този браузър (localStorage), само при движение „пълно“ и видим раздел, най-много 4 тика в секунда. */
// (без импорти — модулът се тества направо в node; копие на liveNow от ticker.ts — пазете ги еднакви)
const liveNow = (): boolean => typeof document !== 'undefined' && !document.hidden && document.documentElement.getAttribute('data-motion') === 'full'

const KEY = 'mg.sound'
let ctx: AudioContext | null = null
let last = 0, inSec = 0
const lis = new Set<() => void>()

export const soundOn = (): boolean => { try { return localStorage.getItem(KEY) === '1' } catch { return false } }
export function setSound(on: boolean): void {
  try { localStorage.setItem(KEY, on ? '1' : '0') } catch { /* private mode */ }
  if (on) audio()?.resume?.().then(() => lis.forEach((f) => f())).catch(() => { /* без звук */ })   // включването е клик — браузърът позволява звук
  lis.forEach((f) => f())
}
export const subscribeSound = (f: () => void): (() => void) => { lis.add(f); return () => { lis.delete(f) } }

function audio(): AudioContext | null {
  if (ctx) return ctx
  try { const A = window.AudioContext ?? (window as any).webkitAudioContext; ctx = A ? new A() : null } catch { ctx = null }
  // браузърът може да спре звука по-късно (заключен екран, iOS) → бутонът се обновява и следващият клик го събужда пак
  if (ctx) ctx.onstatechange = () => { lis.forEach((f) => f()); if (ctx && ctx.state !== 'running') armSound(false) }
  return ctx
}
function beep(freq: number, dur: number, vol: number, type: OscillatorType): void {
  if (!soundOn() || !liveNow()) return
  const now = Date.now()
  if (Math.floor(now / 1000) !== Math.floor(last / 1000)) inSec = 0
  if (inSec >= 4) return
  inSec++; last = now
  const a = audio()
  if (!a || a.state !== 'running') return
  const o = a.createOscillator(), g = a.createGain()
  o.type = type; o.frequency.value = freq
  g.gain.setValueAtTime(0, a.currentTime)
  g.gain.linearRampToValueAtTime(vol, a.currentTime + 0.01)
  g.gain.exponentialRampToValueAtTime(0.0001, a.currentTime + dur)
  o.connect(g).connect(a.destination); o.start(); o.stop(a.currentTime + dur + 0.02)
}
/** спрян пакет */ export const tick = (): void => beep(1800, 0.05, 0.05, 'square')
let lastChime = 0
/** нов гейт — един тон, дори ако няколко графики показват същото събитие (не по-често от 1 s) */
export const chime = (): void => { const n = Date.now(); if (n - lastChime < 1000) return; lastChime = n; beep(660, 0.6, 0.08, 'sine') }

/** браузърът пуска звук само след жест: включен ли е звукът при зареждане — първият клик/клавиш на страницата го събужда */
export const audioWaiting = (): boolean => soundOn() && (!ctx || ctx.state !== 'running')
export function armSound(withStorage = true): void {
  if (typeof window === 'undefined') return
  const wake = () => { if (soundOn()) audio()?.resume?.().then(() => lis.forEach((f) => f())).catch(() => { /* без звук */ }) }
  window.addEventListener('pointerdown', wake, { once: true, capture: true })
  window.addEventListener('keydown', wake, { once: true, capture: true })
  // друг раздел е включил/изключил звука → бутонът тук се обновява
  if (withStorage) window.addEventListener('storage', (e) => { if (e.key === KEY) lis.forEach((f) => f()) })
}

/** Профил → „Звук при аларма“: двоен тон при ново критично събитие. Отделен от звуковата сцена — има своя отметка
 * и не зависи от „Движение“. Връща false, ако браузърът не пуска звук; закъснял тон не се свири (освен пробата при отмятане — тя е след клик). */
export function alarmTone(sample = false): boolean {
  const a = audio()
  if (!a) return false
  const play = () => [880, 660].forEach((f, i) => {
    const o = a.createOscillator(), g = a.createGain(), at = a.currentTime + i * 0.22
    o.type = 'sine'; o.frequency.value = f
    g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(0.18, at + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.2)
    o.connect(g).connect(a.destination); o.start(at); o.stop(at + 0.21)
  })
  if (a.state === 'running') { play(); return true }
  if (sample) a.resume?.().then(play).catch(() => { /* без звук */ })
  return false
}
/** всеки клик/клавиш държи звука отключен (браузърът може да го спре и по-късно); връща почистване */
export function armAlarm(): () => void {
  const wake = () => { const a = audio(); if (a && a.state !== 'running') a.resume?.().catch(() => { /* без звук */ }) }
  window.addEventListener('pointerdown', wake, { capture: true })
  window.addEventListener('keydown', wake, { capture: true })
  return () => { window.removeEventListener('pointerdown', wake, { capture: true }); window.removeEventListener('keydown', wake, { capture: true }) }
}
if (typeof window !== 'undefined') armSound()
