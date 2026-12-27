/* Данните на шела — обликът ги чете с useShell(), без да знае откъде идват. */
import { createContext, useContext } from 'react'
import type { NavSection } from '../core/nav'
import type { Me } from '../core/types'
import type { LiveState } from '../components/ui'
import type { AnomalySummary } from '../hooks/useAnomalyCount'

export interface ShellData {
  me: Me
  /** чете пак профила (след смяна на модул или парола) */
  refreshMe: () => Promise<void>
  /** меню по права на потребителя */
  nav: NavSection[]
  alarm: AnomalySummary | null
  alarmError: string | null
  live: { state: LiveState; pulsing: boolean }
  logout: () => void
  openPassword: () => void
  openPalette: () => void
  /** банер „начална парола“ */
  defaultPassword: boolean
}

export const ShellContext = createContext<ShellData | null>(null)

export function useShell(): ShellData {
  const v = useContext(ShellContext)
  if (!v) throw new Error('useShell() outside the shell')
  return v
}
