/* Е1ж — настройката „Движение“ → data-motion на <html> (чиста функция).
 * auto (по подразбиране) следва „намалено движение“ на Windows; изричното „full“ е живо винаги. */
export type MotionPref = 'auto' | 'full' | 'calm' | 'off'
export function motionAttr(p: MotionPref | undefined, reduce: boolean): 'full' | 'calm' | 'off' {
  const m = p ?? 'auto'
  return m === 'auto' ? (reduce ? 'calm' : 'full') : m
}
