/* №12 / №18: маркери на промени и „дупки в данните“ за графиките на времето.
 * Един общ източник (/v1/timeline/overlays) за всички графики — една заявка, колкото и графики да са на екрана. */
import { useLive } from './live'
import { t } from '../i18n'

export interface ChangeMark { id: number; ts: string; kind: 'filter' | 'guard' | 'bridge' | 'zone'; action: string; subject: string | null; name: string | null; username: string | null; detail: { mode?: string; guard?: string; ttl_hours?: number } }
export interface DataGap { from: string; to: string | null; reason: string }
export interface Overlays { marks: ChangeMark[]; gaps: DataGap[] }

const EMPTY: Overlays = { marks: [], gaps: [] }

export function useOverlays(): Overlays {
  const o = useLive<Overlays>('/v1/timeline/overlays?days=365', { interval: 60_000 })
  return o.data ?? EMPTY
}

/** Какво е сменено — на езика на потребителя; името е името на филтъра/моста (не ID). */
export function markText(m: ChangeMark): string {
  const k = `mark.${m.action}`
  const guard = m.detail.guard ? t(`noc.g.${m.detail.guard}`) : ''
  const mode = m.detail.mode ? t(`mark.mode.${m.detail.mode}`) : ''
  const v = t(k, { name: m.name ?? '—', guard, mode })
  return v === k ? m.action : v
}
