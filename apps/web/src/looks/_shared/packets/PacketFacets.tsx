/* Подредбата на „Пакети“ от Swiss („организацията е супер, за основа“): отгоре една лента с фасети с броячи —
 * Типове · Канали · Възли · Търсене (+PKI) — под нея редът с активните филтри, после списък (8/12) + досие (4/12) отстрани.
 * Тук е общата лента; списъкът и досието си остават на облика (живите редове, „ушите“, анимацията на Метро). Само токени. */
import type { ReactNode } from 'react'
import { NodeLabelText, Tip } from '../../../components/kit'
import { entityColor } from '../../../core/colors'
import { t } from '../../../i18n'
import { short } from '../pano/util'
import './packets.css'

export interface PkFacets {
  pki?: { count: number; share: number }
  types: { type: string; count: number }[]
  channels: { channel: string; count: number }[]
  nodes: { node: string; count: number }[]
}
export interface PkSel { type: string; channel: string; node: string; pki: boolean; text: string }
export interface PkSet { type: (v: string) => void; channel: (v: string) => void; node: (v: string) => void; pki: (v: boolean) => void; text: (v: string) => void }

function Chip({ on, label, n, max, col, tip, onClick }: { on: boolean; label: ReactNode; n: number; max: number; col?: string; tip: string; onClick: () => void }) {
  return (
    <Tip text={tip}>
      <button type="button" className={`pkf-chip${on ? ' on' : ''}`} style={col ? { ['--c' as any]: col } : undefined} aria-pressed={on} onClick={onClick}>
        <i style={{ width: `${Math.max(4, (n / max) * 100)}%` }} /><span>{label}</span><b>{short(n)}</b>
      </button>
    </Tip>)
}

export default function PacketFacets({ facets, sel, set, typeLabel, total, hours = 24, hideNodes }: { hideNodes?: boolean; facets?: PkFacets; sel: PkSel; set: PkSet; typeLabel: (ty: string) => string; total?: number; hours?: number }) {
  const f = facets
  const maxT = Math.max(1, ...(f?.types ?? []).map((x) => x.count))
  const maxC = Math.max(1, ...(f?.channels ?? []).map((x) => x.count))
  const maxN = Math.max(1, ...(f?.nodes ?? []).map((x) => x.count))
  const h = (k: string) => t(`pkf.${k}`)
  const tip = (what: string, n: number) => t('pkf.chip_h', { what, n, h: hours })
  return (
    <section className="pkf" aria-label={t('pkf.title')}>
      <div className="pkf-col pkf-col--types">
        <h3>{h('types')}{total != null && <small> · {short(total)} {t('noc.packets')}</small>}</h3>
        <div className="pkf-chips">
          {(f?.types ?? []).map((x) => <Chip key={x.type} on={sel.type === x.type} label={typeLabel(x.type)} n={x.count} max={maxT} tip={tip(typeLabel(x.type), x.count)} onClick={() => set.type(sel.type === x.type ? '' : x.type)} />)}
          {f?.pki && <Chip on={sel.pki} label={t('pki.facet')} n={f.pki.count} max={Math.max(1, ...(f.types ?? []).map((x) => x.count))} col="var(--status-info)" tip={t('pki.hint')} onClick={() => set.pki(!sel.pki)} />}
        </div>
      </div>
      <div className="pkf-col">
        <h3>{h('channels')}</h3>
        <div className="pkf-chips">{(f?.channels ?? []).map((x) => <Chip key={x.channel} on={sel.channel === x.channel} label={`#${x.channel}`} n={x.count} max={maxC} col={entityColor('channel', x.channel)} tip={tip(`#${x.channel}`, x.count)} onClick={() => set.channel(sel.channel === x.channel ? '' : x.channel)} />)}</div>
      </div>
      {!hideNodes && <div className="pkf-col">
        <h3>{h('nodes')}</h3>
        <div className="pkf-chips">{(f?.nodes ?? []).slice(0, 6).map((x) => <Chip key={x.node} on={sel.node === x.node} label={<NodeLabelText id={x.node} />} n={x.count} max={maxN} col={entityColor('node', x.node)} tip={tip(x.node, x.count)} onClick={() => set.node(sel.node === x.node ? '' : x.node)} />)}</div>
      </div>}
      <div className="pkf-col pkf-col--q">
        <h3>{h('search')}</h3>
        <input className="pkf-in" type="search" value={sel.text} onChange={(e) => set.text(e.target.value)} placeholder={h('search_ph')} aria-label={h('search')} />
      </div>
    </section>
  )
}

/** редът с активните филтри (Swiss): „Активни: [тип ✕] [канал ✕]…“ */
export function PacketActive({ items, clear }: { items: [string, ReactNode, () => void][]; clear?: () => void }) {
  if (!items.length) return null
  return (
    <p className="pkf-active"><span>{t('pkf.active')}:</span>
      {items.map(([k, l, off]) => <button key={k} type="button" className="pkf-x" onClick={off}>{l} ✕</button>)}
      {clear && items.length > 1 && <button type="button" className="pkf-x pkf-x--all" onClick={clear}>{t('flt2.clear')}</button>}
    </p>)
}
