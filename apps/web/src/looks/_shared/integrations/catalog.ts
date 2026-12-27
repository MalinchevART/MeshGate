/* Какво може да се свърже с MeshGate: ред в „Съветници“ и квадратче в хъба. Състоянието идва от /v1/integrations/overview (живи данни).
 * Нова връзка = нов ред тук + състояние в integr_overview.py + текстове itx.<id>.d в речника. */
import type { WizKind } from '../../../components/WizardPanel'

export type State = 'ok' | 'wait' | 'bad' | 'off' | 'plan'
export interface Item { id: string; state: State; n: number | null; of: number | null; url?: string | null; kinds?: string[] }
export interface Overview { core: { up: boolean; clients: number | null; rate: number | null; packets_1h: number }; items: Item[]; planned: string[] }

export interface Def { id: string; group: 'base' | 'own' | 'net' | 'auto'; icon: string; name?: string; to: string; add: string; module: string; wiz?: WizKind; hub?: boolean; /** включва се с отметка от „Модули“ (app/modules.py) */ mod?: boolean }
export const DEFS: Def[] = [
  { id: 'password', group: 'base', icon: 'profiles', to: '/me', add: '/me', module: 'accounts' },
  { id: 'users', group: 'base', icon: 'profiles', to: '/admin/users', add: '/admin/users', module: 'accounts' },
  { id: 'super', group: 'base', icon: 'system', to: '/admin/roles', add: '/admin/roles', module: 'accounts' },
  { id: 'gateway', group: 'own', icon: 'gateways', to: '/gateways', add: '/broker#mqtt-users', module: 'gateways', wiz: 'gateway', hub: true },
  { id: 'meshcontrol', group: 'own', icon: 'center', name: 'MeshControl', to: '/points', add: '/points?add=meshcontrol', module: 'zones', hub: true, mod: true },
  { id: 'mesheye', group: 'own', icon: 'monitor', to: '/points', add: '/points?add=mesheye', module: 'zones', hub: true, mod: true },
  { id: 'vigito', group: 'own', icon: 'monitor', to: '/points', add: '/points?add=vigito', module: 'zones', hub: true, mod: true },
  { id: 'nm', group: 'own', icon: 'center', name: 'N&M Control', to: '/nm-control', add: '/nm-control', module: 'integrations', hub: true, mod: true },
  { id: 'meshgate', group: 'net', icon: 'overview', to: '/bridges', add: '/bridges?add=1&kind=peer', module: 'bridges', hub: true, mod: true },
  { id: 'bridge', group: 'net', icon: 'bridges', to: '/bridges', add: '/bridges?add=1', module: 'bridges', wiz: 'bridge', hub: true },
  { id: 'ha', group: 'auto', icon: 'integrations', name: 'Home Assistant', to: '/automation/home-assistant', add: '/automation/home-assistant', module: 'integrations', wiz: 'ha', hub: true, mod: true },
  { id: 'n8n', group: 'auto', icon: 'routing', name: 'n8n', to: '/automation/n8n', add: '/automation/n8n', module: 'automation', wiz: 'n8n', hub: true, mod: true },
  { id: 'grafana', group: 'auto', icon: 'monitor-time', name: 'Grafana', to: '/automation/grafana', add: '/automation/grafana', module: 'automation', hub: true, mod: true },
  { id: 'telegram', group: 'auto', icon: 'notifications', name: 'Telegram', to: '/automation#notify', add: '/automation#notify', module: 'automation', wiz: 'telegram' },
  { id: 'notify', group: 'auto', icon: 'notifications', to: '/automation#notify', add: '/automation#notify', module: 'automation', hub: true },
]
export const GROUPS = ['base', 'own', 'net', 'auto'] as const

/* ---------- хъбът: места по подразбиране (дял от ширината/височината, център на квадратчето) ---------- */
export type XY = [number, number]
export const PLACES: Record<string, XY> = {
  core: [0.5, 0.5], gateway: [0.09, 0.14], meshcontrol: [0.09, 0.38], mesheye: [0.09, 0.62], vigito: [0.09, 0.86],
  bridge: [0.29, 0.86], nm: [0.5, 0.09], notify: [0.29, 0.14], meshgate: [0.5, 0.91],
  web2: [0.29, 0.5], link: [0.675, 0.5], core2: [0.84, 0.5], ha: [0.71, 0.14], n8n: [0.9, 0.14], grafana: [0.9, 0.86],
}
export const clamp = (v: number): number => Math.min(0.97, Math.max(0.03, v))
/** местата на човека върху началните; непознато или счупено място се пропуска */
export function placesOf(saved: Record<string, unknown> | undefined): Record<string, XY> {
  const out: Record<string, XY> = { ...PLACES }
  for (const [k, v] of Object.entries(saved ?? {})) if (k in PLACES && Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === 'number' && x >= 0 && x <= 1)) out[k] = [clamp(v[0]), clamp(v[1])]
  return out
}
/** колко от всичко е свързано; предстоящото не се брои */
export const progress = (items: Item[]) => ({ ok: items.filter((x) => x.state === 'ok').length, all: items.length })
/** показва се: без отметка за избор (гейт, мост, известия) — винаги; програма — само ако е включена */
export const shown = (d: Def, modules: string[] | undefined): boolean => !d.mod || !modules || modules.includes(d.id)
