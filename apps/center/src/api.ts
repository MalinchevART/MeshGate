// Същият origin като MeshGate: /api/* през Traefik, сесийната бисквитка mg_session.
export class Unauthorized extends Error {}
export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (r.status === 401) throw new Unauthorized()
  const body = await r.json().catch(() => ({}))
  if (!r.ok) throw new ApiError(body?.error?.message || r.statusText, r.status)
  return (body.data ?? body) as T
}

export type Me = { id: string; username: string; role: string }

export type Service = {
  id: string
  product: string
  instance: string
  version: string | null
  ui_url: string | null
  api_url: string | null
  status: string
  health: string | null
  reason: string | null
  last_seen: string | null
  deploy_mode: 'managed' | 'external'
  source: string
  has_token: boolean
}

export type Job = {
  id: string
  product: string
  action: string
  state: string
  requested_by: string | null
  manual_cmd: string | null
  progress: { ts: string; line: string }[]
  error: string | null
  created_at: string
  finished_at: string | null
}

export type NmEvent = {
  id: string
  ts: string
  product: string
  instance: string
  kind: string
  severity: 'info' | 'warn' | 'critical'
  title: string | null
}

export type Product = {
  key: string
  name: string
  role: string
  kind: 'self' | 'managed' | 'external' | 'planned' | 'discovered'
  note: string | null
  deployable: boolean
  status: 'up' | 'degraded' | 'down' | 'absent' | 'planned'
  reasons: string[]
  version: string | null
  links: { ui: string | null; api: string | null }
  instances: Service[]
  open_alarms: number
  last_event: { ts: string; kind: string; severity: string; title: string | null } | null
  last_job: Job | null
  actions: string[]
}

export type Overview = {
  suite: { status: string; name: string }
  generated_at: string
  deployer: { alive: boolean; configured: boolean }
  bus: { connected: boolean }
  products: Product[]
  last_events: NmEvent[]
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleString('bg-BG', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return 'никога'
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  if (s < 60) return `преди ${s} с`
  if (s < 3600) return `преди ${Math.round(s / 60)} мин`
  if (s < 86400) return `преди ${Math.round(s / 3600)} ч`
  return `преди ${Math.round(s / 86400)} д`
}
