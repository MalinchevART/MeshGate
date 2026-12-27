/* „Наблюдение“ — чиста логика (node:test): четирите цвята на сигнала, състоянията, групите устройства, какво казва пакетът,
 * кой какво вижда на картата. Без React и без думи: връща ключове и числа, думите са в речника. */
export type Snr = 'good' | 'fair' | 'poor' | 'bad' | 'none'
/** Скалата на MeshControl, в dB: зелено от 5, жълто 0…5, оранжево −7…0, червено под −7. Същите прагове дава и сървърът. */
export const SNR_STEPS = { good_db: 5, fair_db: 0, poor_db: -7 }
export function snrTone(v: number | null | undefined, s = SNR_STEPS): Snr {
  if (v == null) return 'none'
  return v >= s.good_db ? 'good' : v >= s.fair_db ? 'fair' : v >= s.poor_db ? 'poor' : 'bad'
}
export const snrVar = (x: Snr): string => `var(--snr-${x})`

export type LiveState = 'online' | 'idle' | 'offline'
export type GwHealth = 'up' | 'quiet' | 'deaf' | 'down' | 'gone'
export interface Via { gw: string; n: number; direct: number; snr: number | null }
export interface GwInfo { health: GwHealth; last: string; behind: number; only: number; packets: number; recent: number; usual: number; bridges: string[]; direct: boolean; sid?: string | null }
export interface MonNode {
  id: string; uuid?: string; name: string; short?: string; named?: boolean; why?: 'waiting' | 'own_key' | 'relay_only' | 'silent'
  state: LiveState; last?: string; first?: string; muted?: boolean; ch?: string; hw?: string; role?: string; fw?: string; batt?: number
  mine?: boolean; suite?: boolean; fav?: boolean; via?: Via[]; gws: number; n24: number
  lat?: number; lng?: number; approx?: boolean; pos_ts?: number; g?: GwInfo
}
export type BrHealth = 'up' | 'down' | 'quiet' | 'off'
export interface MonBridge { id: string; name: string; enabled: boolean; direction: string; health: BrHealth; error: string | null; n24: number; last: string | null }
/** Програма със собствен акаунт (MeshControl, Вигито, Окото): нейните радиа стоят зад нея. */
export interface MonSuite { id: string; product: string; name: string; last: string | null; up: boolean }
export interface MonNet { nodes: MonNode[]; bridges: MonBridge[]; suites?: MonSuite[]; ts: string; watched: number; groups: Record<string, number> }

const GONE_MS = 7 * 86400e3
export const isGone = (n: MonNode, now: number): boolean => !n.last || now - Date.parse(n.last) > GONE_MS

/* ---------- групи ---------- */
export type Group = 'all' | 'net' | 'mine' | 'suite' | 'fav' | 'pick'
export const GROUPS: Group[] = ['all', 'net', 'mine', 'suite', 'fav', 'pick']
/** Възел е в групата, ако самият той или гейт, през който идва, е в нея („моите гейтове“ значи и чутото от тях). */
export function inGroup(n: MonNode, g: Group, picked: ReadonlySet<string>, by: ReadonlyMap<string, MonNode>): boolean {
  if (g === 'all') return true
  const own = (x: MonNode | undefined) => !!x && (g === 'pick' ? picked.has(x.id) : g === 'net' ? !!(x.mine || x.suite) : !!x[g])
  return own(n) || (n.via ?? []).some((v) => own(by.get(v.gw)))
}

/** Сгънатите групи във „Възли“: всеки възел е само в една, първата подходяща. */
export type Shelf = 'mine' | 'fav' | 'suite' | 'known' | 'unnamed' | 'gone'
export const SHELVES: Shelf[] = ['mine', 'fav', 'suite', 'known', 'unnamed', 'gone']
export function shelfOf(n: MonNode, now: number): Shelf {
  return n.mine ? 'mine' : n.fav ? 'fav' : n.suite ? 'suite' : isGone(n, now) ? 'gone' : n.named ? 'known' : 'unnamed'
}

/** Възлите зад един гейт, най-активните отпред. */
export function behind(gw: string, nodes: MonNode[]): { n: MonNode; v: Via }[] {
  return nodes.flatMap((n) => (n.id === gw ? [] : (n.via ?? []).filter((v) => v.gw === gw).map((v) => ({ n, v })))).sort((a, b) => b.v.n - a.v.n)
}

/* ---------- какво казва пакетът ---------- */
export interface Say { text?: string; battery?: number; lat?: number; lng?: number; temperature?: number; voltage?: number; neighbors?: number; route?: number; name?: string
  snr?: number; rssi?: number; hop_start?: number; hop_limit?: number; ack_request_id?: number; ack_error_reason?: string }
export interface SayKey { k: string; v?: Record<string, string | number> }
export function sayOf(type: string, say: Say | undefined, pki: boolean, topic = ''): SayKey {
  const s = say ?? {}, ty = type.replace('meshtastic-', '')
  if (pki) return { k: 'pki' }
  if (ty === 'encrypted') return { k: 'closed' }
  if (s.text != null && ty !== 'telemetry') return { k: 'text', v: { t: s.text } }
  if (s.name) return { k: ty === 'map' ? 'map_name' : 'name', v: { n: s.name } }
  if (ty === 'position' || (s.lat != null && s.lng != null)) return s.lat != null && s.lng != null ? { k: 'pos', v: { a: s.lat.toFixed(4), b: s.lng.toFixed(4) } } : { k: 'pos0' }
  if (ty === 'telemetry') {
    if (s.battery != null) return s.battery > 100 ? { k: 'power' } : { k: 'batt', v: { n: Math.round(s.battery) } }
    return s.temperature != null ? { k: 'temp', v: { n: s.temperature.toFixed(1) } } : { k: 'tele' }
  }
  if (ty.startsWith('neighbor')) return s.neighbors ? { k: 'nb', v: { n: s.neighbors } } : { k: 'nb0' }
  if (ty === 'traceroute') return s.route ? { k: 'route', v: { n: s.route } } : { k: 'route0' }
  if (ty === 'routing') return { k: s.ack_error_reason ? 'nack' : 'ack' }
  if (ty === 'map') return { k: 'map' }
  if (ty === 'nodeinfo') return { k: 'name0' }
  return topic.startsWith('msh/') ? { k: 'other', v: { t: ty } } : { k: 'plain', v: { t: topic || '?' } }
}
/** Скокове по пътя; null = неизвестно. */
export const hopsOf = (s?: Say): number | null => (s?.hop_start != null && s.hop_limit != null && s.hop_start > 0 && s.hop_start >= s.hop_limit ? s.hop_start - s.hop_limit : null)

/* ---------- карта ---------- */
export type WallTone = 'ok' | 'warn' | 'bad' | 'off'
export const healthTone: Record<GwHealth, WallTone> = { up: 'ok', quiet: 'warn', deaf: 'warn', down: 'bad', gone: 'off' }
export const bridgeTone: Record<BrHealth, WallTone> = { up: 'ok', quiet: 'off', down: 'bad', off: 'off' }
export const watched = (n: MonNode): boolean => !!(n.mine || n.fav || n.suite)
/** Мига само паднал обект, за който отговаряме: моят, предпочитаният, от MeshControl. */
export const blinks = (n: MonNode): boolean => n.g?.health === 'down' && watched(n)
export type WallView = 'all' | 'mine' | 'bad'
export function wallGateways(nodes: MonNode[], v: WallView, gone = false): MonNode[] {
  return nodes.filter((n) => n.g && (gone || n.g.health !== 'gone' || watched(n)) && (v === 'all' || (v === 'mine' ? watched(n) : n.g.health !== 'up' && n.g.health !== 'gone')))
}
export interface Problem { kind: 'bridge' | 'gw_down' | 'gw_deaf' | 'gw_quiet'; id: string; name: string; since: string | null; behind: number; only: number; ours: boolean; tone: WallTone; g?: GwInfo; error?: string | null }
const ORDER = { bridge: 0, gw_down: 1, gw_deaf: 2, gw_quiet: 3 }
/** Какво не е наред: първо нашето, после по тежест и по колко възела губят връзка. */
export function problems(net: MonNet): Problem[] {
  const br: Problem[] = net.bridges.filter((b) => b.enabled && b.health === 'down').map((b) => ({ kind: 'bridge', id: b.id, name: b.name, since: b.last, behind: 0, only: 0, ours: true, tone: 'bad', error: b.error }))
  const gw: Problem[] = net.nodes.filter((n) => n.g && healthTone[n.g.health] !== 'ok' && n.g.health !== 'gone').map((n) => ({
    kind: `gw_${n.g!.health}` as Problem['kind'], id: n.id, name: n.name, since: n.g!.last, behind: n.g!.behind, only: n.g!.only, ours: watched(n), tone: healthTone[n.g!.health], g: n.g }))
  return [...br, ...gw].sort((a, b) => Number(b.ours) - Number(a.ours) || ORDER[a.kind] - ORDER[b.kind] || b.behind - a.behind)
}
export interface Counts { up: number; warn: number; down: number }
export function counts(net: MonNet): Counts {
  const c = { up: 0, warn: 0, down: 0 }
  for (const n of net.nodes) if (n.g && n.g.health !== 'gone') c[healthTone[n.g.health] === 'ok' ? 'up' : healthTone[n.g.health] === 'bad' ? 'down' : 'warn']++
  for (const b of net.bridges) if (b.enabled && b.health !== 'quiet') c[b.health === 'up' ? 'up' : 'down']++
  return c
}
/** Близки точки се събират в един кръг: всяка влиза при първата купчина, чийто център е на под `r` пиксела. */
export function cluster<T extends { x: number; y: number }>(pts: T[], r: number): T[][] {
  const out: { x: number; y: number; l: T[] }[] = []
  for (const p of pts) {
    const c = out.find((q) => Math.hypot(q.x - p.x, q.y - p.y) < r)
    if (!c) { out.push({ x: p.x, y: p.y, l: [p] }); continue }
    c.l.push(p); c.x += (p.x - c.x) / c.l.length; c.y += (p.y - c.y) / c.l.length
  }
  return out.map((c) => c.l)
}
/** Общият знак на купчина гейтове е най-лошото в нея. */
export const worst = (L: WallTone[]): WallTone => (L.includes('bad') ? 'bad' : L.includes('warn') ? 'warn' : L.includes('ok') ? 'ok' : 'off')
