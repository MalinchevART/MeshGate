import type { ComponentType, ReactNode } from 'react'
import type { RouteDef } from '../core/routes'
import type { Me } from '../core/types'

/** Какво получава страница-компонент на маршрут. */
export interface PageProps {
  me: Me
  route: RouteDef
  params: Record<string, string>
  query: URLSearchParams
}

/** Обвивката (меню/хедър/рамка). Данните (меню по права, аларми, live, действия) идват от useShell(). */
export interface ShellProps {
  route: RouteDef | null
  params: Record<string, string>
  /** текущата страница */
  children: ReactNode
}

/** Настройки за графики на облика (по подразбиране се четат токените на палитрата). */
export interface ChartTheme {
  lineWidth?: number
  gridOpacity?: number
  fontSize?: number
  /** замества --cat-1..12 за този облик (по редове); пропусни = палитрата решава */
  series?: string[]
}

export interface Look {
  /** a-z0-9- , ≤ 32 знака; пази се в профила (prefs.look) */
  id: string
  name: { bg: string; en: string }
  description?: { bg: string; en: string }
  Shell: ComponentType<ShellProps>
  /** подмяна на страници по id на маршрут; липсващите падат към обликa по подразбиране (noc) */
  pages?: Record<string, ComponentType<PageProps>>
  chartTheme?: ChartTheme
  /** скрит от превключвателя */
  hidden?: boolean
}
