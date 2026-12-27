/* Чистата логика на екрана „N&M Control“ (тества се без React). */
export interface Control {
  id: string; host: string; port: number; tls: boolean; any_cert: boolean; ui_url: string
  online: boolean; code: string; last_seen: string | null; checked_at: string | null; since: string | null
}
export interface Found { ok: boolean; code: string; ui_url: string | null; title: string | null; ms: number | null }
export interface Reply { found: Found; address: { host: string; port: number; tls: boolean } | null; control?: Control | null }
/** none — няма адрес · search — търси · found — намерен, още не е свързан · fail — не е намерен · on/lost — свързан */
export type LinkState = 'none' | 'search' | 'found' | 'fail' | 'on' | 'lost'

/** Полето „порт“: празно → null (по подразбиране), 1–65535 → число, друго → false (грешно). */
export function portOf(s: string): number | null | false {
  const x = s.trim()
  if (!x) return null
  if (!/^\d{1,5}$/.test(x)) return false
  const n = Number(x)
  return n >= 1 && n <= 65535 ? n : false
}

export function shownAddress(a: { host: string; port: number; tls: boolean }): string {
  if (a.host.includes('://')) return a.host
  const h = a.host.includes(':') && !a.host.startsWith('[') && a.host.split(':').length > 2 ? `[${a.host}]` : a.host
  // портът вече е написан в самия адрес
  if (/^[^:]+:\d+$/.test(a.host) || a.host.includes('/')) return a.host
  return `${a.tls ? 'https' : 'http'}://${h}:${a.port}`
}

/** Заглавието на съобщението за причината. */
export function headKey(code: string): string {
  if (code === 'empty' || code === 'bad_host' || code === 'bad_port') return 'nmc.h.address'
  if (code === 'tls') return 'nmc.h.tls'
  if (code === 'not_control') return 'nmc.h.not_control'
  return 'nmc.h.not_found'
}
