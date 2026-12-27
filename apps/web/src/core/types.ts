import type { Perms } from './perms.ts'
import type { DashLayout, Prefs } from './prefs.ts'

/** Текущият потребител (GET /v1/auth/me). perms идва от сървъра (матрица модул × действие). */
export type Me = {
  id: string
  username: string
  /** базово ниво (viewer|operator|admin) — за старите страници, които гледат me.role */
  role: string
  role_id: string
  role_name: string
  kind: 'human' | 'service' | 'suite_product' | 'guest'
  perms: Perms
  must_change_password: boolean
  expires_at: string | null
  /** не е влизал над 24 часа: оттогава са новините в „Докато те нямаше“ */
  away_from?: string | null
  prefs: Partial<Prefs>
  /** Е1ж: фабричната подредба на таблото, записана от админа (по облик) */
  dash_defaults?: Record<string, DashLayout>
  default_password: boolean
  /** програмите около MeshGate, които се ползват (отметките в „Съветници“) */
  modules?: string[]
}
