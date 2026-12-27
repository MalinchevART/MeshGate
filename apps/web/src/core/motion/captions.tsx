/* Е1ж — „субтитри на мрежата“: събитието се обяснява НА МЯСТОТО СИ в мига, в който се случва.
 *  · начинаещ: пълен текст първите 3 пъти за вид събитие (броят се в браузъра), после само иконка; посочване на иконката = целият текст
 *  · опитен: само иконка;  движение „изключено“: без субтитри
 *  · най-много 4 едновременно и един и същ вид най-често веднъж на 1,5 s — за да не стане шум */
import { chime } from './sound'
import { motionBus } from './bus'
import { useCallback, useEffect, useRef, useState } from 'react'
import { usePrefs } from '../prefs'
import './motion.css'

type Cap = { id: number; x: number; y: number; text: string; full: boolean; icon: string; tone: string }
const SEEN = 'mg.cap.seen.'
const seen = (k: string) => { try { return Number(localStorage.getItem(SEEN + k) || 0) } catch { return 99 } }
const bump = (k: string) => { try { localStorage.setItem(SEEN + k, String(seen(k) + 1)) } catch { /* частен режим */ } }
/** за бутона „Обяснявай ми отначало“ */
export function resetSeen(): void { try { Object.keys(localStorage).filter((k) => k.startsWith(SEEN)).forEach((k) => localStorage.removeItem(k)) } catch { /* */ } }

let nextId = 1
export function useCaptions(): { say: (x: number, y: number, kind: string, text: string, icon: string, tone?: 'bad' | 'ok' | 'new' | 'info') => void; layer: JSX.Element } {
  const { motion, explain } = usePrefs()
  const [caps, setCaps] = useState<Cap[]>([])
  const last = useRef<Record<string, number>>({})
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>())
  useEffect(() => () => { timers.current.forEach(clearTimeout); timers.current.clear() }, [])
  const say = useCallback((x: number, y: number, kind: string, text: string, icon: string, tone: 'bad' | 'ok' | 'new' | 'info' = 'info') => {
    if (motion === 'off') return
    const now = Date.now()
    if (now - (last.current[kind] ?? 0) < 1500) return
    last.current[kind] = now
    if (tone === 'new' && !motionBus.replaying) chime()   // звуковата сцена (ако е включена): мек тон за нов гейт; не и при ⟲
    const full = explain !== 'expert' && seen(kind) < 3
    if (full) bump(kind)
    const id = nextId++
    setCaps((c) => [...c.slice(-3), { id, x, y, text, full, icon, tone }])
    const tm = setTimeout(() => { timers.current.delete(tm); setCaps((c) => c.filter((q) => q.id !== id)) }, full ? 4200 : 2600)
    timers.current.add(tm)
  }, [motion, explain])
  const layer = (
    <div className="mv-caps" aria-live="polite">
      {caps.map((c) => (
        <div key={c.id} className={`mv-cap mv-cap--${c.tone}${c.full ? '' : ' mv-cap--icon'}`} style={{ left: c.x, top: c.y }} title={c.text}>
          <span aria-hidden="true">{c.icon}</span>{c.full ? <span>{c.text}</span> : <span className="mv-sr">{c.text}</span>}
        </div>
      ))}
    </div>
  )
  return { say, layer }
}
