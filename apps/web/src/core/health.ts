/* Критичните събития — чиста логика (node:test). */
export type CStatus = 'open' | 'acked' | 'silenced' | 'resolved'
export interface CEvent { event_key: string; kind: string; severity: string; status: CStatus; payload: Record<string, any>; first_seen_at: string; last_seen_at: string; occurrences: number; acked_by: string | null; silenced_until: string | null; resolved_at: string | null }
export type CTab = 'open' | 'quiet' | 'resolved'
export const inTab = (e: CEvent, tab: CTab): boolean => (tab === 'quiet' ? e.status === 'acked' || e.status === 'silenced' : e.status === tab)

/** Къде се вижда причината на събитието. */
export function eventPath(e: CEvent): string | null {
  const p = e.payload ?? {}
  if (p.node) return `/nodes/${encodeURIComponent(String(p.node))}`
  if (e.kind === 'deadletter') return '/packets?topic=deadletter%2F'
  if (e.kind === 'system') return p.check === 'backup' ? '/admin/system#backup' : null
  return null
}
