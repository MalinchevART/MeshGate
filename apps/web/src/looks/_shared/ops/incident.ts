/* Режим „инцидент“ и една аномалия — общата логика за NOC и Метро (разметката е на облика). */
import { useCallback, useEffect, useState } from 'react'
import { api } from '../../../api'
import { t } from '../../../i18n'

export type Inc = { id: string; title: string; started_at: string; window_from: string; ended_at: string | null; started_by: string | null; ended_by: string | null; summary: string | null }
export type Note = { id: number; ts: string; author: string | null; kind: string; text: string }

function download(name: string, mime: string, body: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([body], { type: mime }))
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

export function useIncident() {
  const [list, setList] = useState<Inc[]>([])
  const [sel, setSel] = useState<string | null>(null)
  const [notes, setNotes] = useState<Note[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const ping = () => window.dispatchEvent(new Event('mg-incident'))
  const load = useCallback(async () => {
    try {
      const l = await api<Inc[]>('/v1/incidents')
      setList(l); setSel((s) => s ?? l.find((x) => !x.ended_at)?.id ?? l[0]?.id ?? null); setErr(null)
    } catch (e: any) { setErr(e.message) } finally { setLoaded(true) }
  }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => {
    if (!sel) { setNotes([]); return }
    api<{ notes: Note[] }>(`/v1/incidents/${sel}`).then((d) => setNotes(d.notes)).catch((e) => setErr(e.message))
  }, [sel, list])
  const act = async (f: () => Promise<unknown>) => { try { await f(); await load(); ping() } catch (e: any) { setErr(e.message) } }
  const cur = list.find((x) => x.id === sel) ?? null
  const active = list.find((x) => !x.ended_at) ?? null
  return {
    list, sel, setSel, notes, cur, active, err, loaded, reload: load,
    start: (title: string, lookback_min: number) => act(async () => { const r = await api<Inc>('/v1/incidents/start', { method: 'POST', body: JSON.stringify({ title: title || t('inc.default_title'), lookback_min }) }); setSel(r.id) }),
    addNote: (text: string) => act(() => api(`/v1/incidents/${sel}/notes`, { method: 'POST', body: JSON.stringify({ text }) })),
    end: (summary: string) => act(() => api(`/v1/incidents/${sel}/end`, { method: 'POST', body: JSON.stringify({ summary: summary || null }) })),
    pack: async (fmt: 'json' | 'txt') => {
      try {
        const r = await fetch(`/api/v1/incidents/${sel}/pack.${fmt}`, { credentials: 'include' })
        if (!r.ok) throw new Error(r.statusText)
        if (fmt === 'json') download(`incident-${sel!.slice(0, 8)}.json`, 'application/json', JSON.stringify((await r.json()).data, null, 2))
        else download(`incident-${sel!.slice(0, 8)}.txt`, 'text/plain', await r.text())
      } catch (e: any) { setErr(e.message) }
    },
  }
}

export type Anomaly = {
  id: number; kind: string; subject: string; score: number; explain: string; status: 'open' | 'ack' | 'resolved'
  first_ts: string; last_ts: string; occurrences: number; ack_by: string | null
  culprit: { type: 'node' | 'gateway' | 'bridge' | 'port'; id: string; name?: string | null } | null
  details: Record<string, unknown>
}

export function useAnomalyOne(id: string) {
  const [a, setA] = useState<Anomaly | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => api<Anomaly>(`/v1/analytics/anomalies/${encodeURIComponent(id)}`).then((x) => { setA(x); setErr(null) }).catch((e) => setErr(e.message)), [id])
  useEffect(() => { setA(null); void load() }, [load])
  const act = async (action: 'ack' | 'resolve') => { try { await api(`/v1/analytics/anomalies/${a!.id}/${action}`, { method: 'POST' }); await load() } catch (e: any) { setErr(e.message) } }
  return { a, err, act }
}

/** №26: „непознат порт“ е за порт, не за възел: името му се дава в таблицата с портовете (администратор) */
export const PORTS_PATH = '/admin/system#ports'
export const portOf = (a: { kind: string; subject?: string }): number | null => (a.kind === 'unknown_port' && /^\d+$/.test(String(a.subject)) ? Number(a.subject) : null)

export const culpritPath = (cp: Anomaly['culprit']): string | null =>
  cp ? (cp.type === 'port' ? PORTS_PATH : cp.type === 'gateway' ? `/gateways/${encodeURIComponent(cp.id)}` : cp.type === 'node' ? `/nodes/${encodeURIComponent(cp.id)}` : `/bridges/${encodeURIComponent(cp.id)}`) : null

/* ---------- n8n и Grafana ---------- */
export type N8nStatus = { enabled: boolean; reachable: boolean; version: string | null; url: string; state: 'ok' | 'unreachable' | 'disabled' }
export type GrafanaStatus = { enabled: boolean; reachable: boolean; version: string | null; url: string; state: 'ok' | 'disabled' }
export type Secret = { title: string; lines: string[] }

export async function makeN8nToken(): Promise<Secret> {
  const r = await api<any>('/v1/integrations/n8n/token', { method: 'POST' })
  return { title: t('ops.n8n.tok_title'), lines: [t('ops.n8n.tok_l1', { t: r.token }), t('ops.n8n.tok_l2', { topics: r.publish_topics.join(', ') }), t('ops.n8n.tok_l3')] }
}
export async function makeN8nMqtt(): Promise<Secret> {
  const r = await api<any>('/v1/integrations/n8n/mqtt-credential', { method: 'POST' })
  return { title: t('ops.n8n.mq_title'), lines: [t('ops.n8n.mq_l1', { host: r.host, port: r.port, user: r.username, pass: r.password }), t('ops.n8n.mq_l2', { read: r.read.join(', '), pub: r.publish.join(', ') }), t('ops.n8n.mq_l3')] }
}

/** вид аномалия → име на облика; непознатият се показва както е */
export function kindName(kind: string): string {
  const k = `sp2.kind.${kind}`
  const v = t(k as any)
  return v === k ? kind.replace(/_/g, ' ') : v
}
