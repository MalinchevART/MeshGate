/* Формата „Нов мост“ → тялото на POST /v1/bridges. Чиста логика (node:test). */
export type Direction = 'inbound' | 'outbound' | 'bidirectional'
export type Preset = 'public_feed_safe' | 'peer' | 'lab'
export interface BridgeForm { name: string; preset: Preset; direction: Direction; host: string; port: number; user: string; password: string; topic: string; internal: boolean; rate: number; tls?: string; owner?: string | null }

export const bridgeNameOk = (n: string): boolean => /^[a-zA-Z0-9_.-]{2,64}$/.test(n)

/** „msh/EU_868/#“, „ msh/EU_868/ “ → „msh/EU_868“: сървърът сам добавя /# към абонамента. */
export const topicPrefix = (s: string): string => s.trim().replace(/\/?#$/, '').replace(/^\/+|\/+$/g, '')

export function bridgeBody(f: BridgeForm) {
  const p = topicPrefix(f.topic)
  return {
    name: f.name, direction: f.direction, guards_preset: f.preset,
    remote_host: f.host.trim().replace(/^mqtts?:\/\//i, '').replace(/\/+$/, ''), remote_port: f.port,
    remote_username: f.user.trim() || null, remote_password: f.password || null,
    tls_mode: f.tls ?? 'plain', owner: f.owner ?? null,
    allow_internal: f.internal, rate_limit_per_min: Math.min(100000, Math.max(1, Math.round(f.rate) || 600)),
    topic_map: [{ from_prefix: p, to_prefix: p }],
    // изходящата половина праща само разрешеното изрично: без правило не излиза нищо
    rules: f.direction === 'inbound' ? [] : [{ kind: 'allow', topic_pattern: `${p}/#`, priority: 100, reason: null }],
  }
}
