/* „Мрежа и трафик“ — чиста логика (node:test), обща за двата облика: дървото ядро → bridge → гейт → възел, пътищата на един възел,
 * връзките между канали (като крос-конекция в мултиплексор) и готовите шаблони. Без React и без думи: връща ключове и числа. */
import { behind } from './mon.ts'
import type { MonNet, MonNode } from './mon.ts'

export type Owner = 'mine' | 'friend' | 'unknown' | 'public'
export const OWNERS: Owner[] = ['mine', 'friend', 'unknown', 'public']
export const OWNER_LEVEL: Record<Owner, number> = { mine: 1, friend: 3, unknown: 4, public: 6 }

/* ---------- дървото ---------- */
export interface TreeGw { n: MonNode; heard: number }
export interface TreeBranch { id: string; name: string; tone: 'ok' | 'warn' | 'bad' | 'off'; n24: number; gws: TreeGw[]; suite?: string }
/** Гейт, чут през два bridges, стои в двата клона; радио зад MeshControl стои само в неговия сектор. */
export function branches(net: MonNet, show: (g: MonNode) => boolean = () => true): TreeBranch[] {
  const gws = net.nodes.filter((n) => n.g && show(n)).map((n) => ({ n, heard: behind(n.id, net.nodes).length })).sort((a, b) => b.heard - a.heard || b.n.g!.packets - a.n.g!.packets)
  const sum = (L: TreeGw[]) => L.reduce((a, g) => a + g.n.g!.packets, 0), free = gws.filter((g) => !g.n.g!.sid)
  const progs: TreeBranch[] = (net.suites ?? []).map((x) => { const L = gws.filter((g) => g.n.g!.sid === x.id); return { id: x.id, name: x.name, suite: x.product, tone: x.up ? 'ok' as const : x.last ? 'bad' as const : 'off' as const, n24: sum(L), gws: L } })
  const out: TreeBranch[] = net.bridges.map((b) => ({ id: b.id, name: b.name, n24: b.n24, gws: free.filter((g) => g.n.g!.bridges.includes(b.id)),
    tone: !b.enabled || b.health === 'off' ? 'off' as const : b.health === 'down' ? 'bad' as const : b.health === 'quiet' ? 'warn' as const : 'ok' as const }))
  const direct = free.filter((g) => g.n.g!.direct || !g.n.g!.bridges.length)
  return [...progs, ...out.filter((b) => b.tone !== 'off' || b.gws.length), ...(direct.length ? [{ id: 'direct', name: '', tone: 'ok' as const, n24: sum(direct), gws: direct }] : [])]
}
export interface TreePath { nodes: Set<string>; gws: Set<string>; bridges: Set<string> }
/** Какво свети при избор на възел, гейт или bridge (вкл. програма): целият път до ядрото и всичко зад избраното. */
export function pathOf(id: string | null, by: ReadonlyMap<string, MonNode>, tree: TreeBranch[] = []): TreePath {
  const p: TreePath = { nodes: new Set(), gws: new Set(), bridges: new Set() }
  if (!id) return p
  const up = (g: string) => { p.gws.add(g); const x = by.get(g)?.g; if (!x) return; if (x.sid) p.bridges.add(x.sid); else { x.bridges.forEach((b) => p.bridges.add(b)); if (x.direct || !x.bridges.length) p.bridges.add('direct') } }
  const down = (g: string) => { for (const x of by.values()) if (!x.g && (x.via ?? []).some((v) => v.gw === g)) p.nodes.add(x.id) }
  const n = by.get(id), br = tree.find((b) => b.id === id)
  if (br) { p.bridges.add(id); br.gws.forEach((g) => { p.gws.add(g.n.id); down(g.n.id) }) } else if (n?.g) { up(id); down(id) } else if (n) { p.nodes.add(id); (n.via ?? []).forEach((v) => up(v.gw)) }
  return p
}

/* ---------- права на акаунт ---------- */
export interface Acc { id: string; username: string; label: string | null; owner: Owner | null; kind: string; product: string | null; up: boolean; per_min: number | null; level: number | null }
export type AccGroup = Owner | 'suite'
export const accGroup = (a: Pick<Acc, 'owner' | 'kind'>): AccGroup => (a.owner ? a.owner : a.kind === 'gateway' ? 'mine' : a.kind === 'client' ? 'unknown' : 'suite')
