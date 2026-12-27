/* Състояние „спокойно“ / „тревога“, за NOC и Метро. При тревога се отбелязва само засегнатото (клас `mood-hit`) и числото
 * до „Мониторинг“. Екранът като цяло не се оцветява и не пулсира: сменя цветовете на всичко и пречи да се чете. */
import { useShell } from '../shellContext'
import './mood.css'

export type Mood = 'calm' | 'alarm'

/** тревога = има отворени сигнали в прозореца на тревогата (същото число като бутона „Тревога“ в шела) */
export function useMood(): Mood {
  const { alarm } = useShell()
  return (alarm?.alarm ?? 0) > 0 ? 'alarm' : 'calm'
}

export const moodClass = (m: Mood): string => `mood mood--${m}`
