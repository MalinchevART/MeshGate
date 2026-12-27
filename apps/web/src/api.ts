import { getLang, t } from './i18n/core.ts'
import { ensureServerPairs, serverData, serverText } from './i18n/serverText.ts'

export const UNAUTHORIZED_EVENT = 'mg:unauthorized'

// API клиент — cookie сесия; base '' (същият произход през Traefik, /api се реже)
export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (r.status === 401) {
    // сесията е изтекла/прекратена (или не е вписан): App чува това и води към вход.
    // Самият вход (грешна парола) не е „изтичане“.
    if (!path.startsWith('/v1/auth/login')) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    throw new Unauthorized()
  }
  const body = await r.json().catch(() => ({}))
  const english = getLang() === 'en'
  if (english) await ensureServerPairs()
  if (!r.ok) {
    let msg: string = body?.error?.message || body?.detail || r.statusText
    // сурово „forbidden“ (английски) не стига до потребителя — човешко съобщение на текущия език
    if (r.status === 403 && /^forbidden/i.test(String(msg))) {
      const why = String(msg).replace(/^forbidden:?\s*/i, '')
      msg = why ? t('err.forbidden', { msg: english ? serverText(why) : why }) : t('err.forbidden_plain')
    }
    // машинният код отпред („validation_failed: …“) е за програмите; човекът вижда само изречението след него
    const code = /^(validation_failed|conflict|not_found|broker_unavailable|ssrf_blocked|health_failed|confirm_required|ticket_invalid|must_change_password|factory_rule|not_deployable|job_in_progress|deployer_disabled):\s+(?=\S)/.exec(String(msg))
    if (code) msg = String(msg).slice(code[0].length)
    if (english) msg = serverText(String(msg))
    throw new ApiError(msg, r.status, code?.[1] ?? body?.error?.code)
  }
  const data = english && !path.startsWith('/v1/auth/') ? serverData(body.data ?? body) : body.data ?? body
  if (path.startsWith('/v1/auth/me') || path.startsWith('/v1/admin/roles')) nameRoles(data)
  return data
}

/** Вградените роли идват с английско име от базата — показват се на езика на интерфейса. */
const BUILTIN: Record<string, string> = { admin: 'role.admin', operator: 'role.operator', viewer: 'role.viewer' }
function nameRoles(d: any): void {
  if (Array.isArray(d)) { for (const r of d) if (r?.builtin && BUILTIN[r.id]) r.name = t(BUILTIN[r.id]) }
  else if (d && BUILTIN[d.role_id]) {
    // смята се при показване: профилът идва, преди да е избран езикът
    const k = BUILTIN[d.role_id]
    Object.defineProperty(d, 'role_name', { get: () => t(k), enumerable: true, configurable: true })
  }
}

export class ApiError extends Error {
  code?: string
  status: number
  constructor(message: string, status: number, code?: string) {
    super(message)
    this.status = status
    this.code = code
  }
}
export class Unauthorized extends Error {}

export function fmtTime(iso: string): string {
  return new Date(iso).toLocaleTimeString('bg-BG')
}
