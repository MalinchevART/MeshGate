/* „Схема“: MeshGate → мост → гейт → възел, без география. Тук се виждат и обектите без позиция. */
import { behind, bridgeTone, healthTone, wallGateways } from '../../../core/mon'
import type { MonNet, MonNode, WallView } from '../../../core/mon'
import { Link } from '../../../core/router'
import { t } from '../../../i18n'
import { GwIcon, SnrBar, Who, pk24 } from './common'

export default function Schema({ net, by, view, sel, pick }: { net: MonNet; by: Map<string, MonNode>; view: WallView; sel: string | null; pick: (id: string | null) => void }) {
  const gws = wallGateways(net.nodes, view).sort((a, b) => b.g!.packets - a.g!.packets)
  const of = (id: string) => gws.filter((g) => g.g!.bridges.includes(id))
  const none = gws.filter((g) => g.g!.bridges.length === 0)
  const rows: { key: string; head: React.ReactNode; tone: string; list: MonNode[] }[] = [
    ...net.bridges.filter((b) => b.enabled || of(b.id).length).map((b) => ({ key: b.id, tone: bridgeTone[b.health], list: of(b.id),
      head: <><Link to={`/bridges/${b.id}`} className="mo-who"><i className={`mo-br mo-br--${b.health}`} /><span>{b.name}</span></Link><small>{t(`mo.b.${b.health}`)} · {pk24(b.n24)}</small></> })),
    { key: 'direct', tone: 'ok', list: none, head: <><strong>{t('mo.straight')}</strong><small>{t('mo.sch.direct')}</small></> },
  ]
  const s = sel ? by.get(sel) : undefined
  return (
    <div className="mo-sch">
      <div className="mo-sch__core">MeshGate</div>
      <div className="mo-sch__rows">{rows.map((r) => (
        <section key={r.key} className={`mo-sch__r mo-sch__r--${r.tone}`}>
          <header>{r.head}</header>
          <div className="mo-sch__g">{!r.list.length ? <em className="mo-dim">{t('mo.sch.none')}</em> : r.list.map((g) => (
            <button key={g.id} type="button" className={`mo-chip mo-chip--${healthTone[g.g!.health]}${sel === g.id ? ' on' : ''}`} aria-pressed={sel === g.id} title={t(`mo.h.${g.g!.health}`)} onClick={() => pick(sel === g.id ? null : g.id)}><GwIcon h={g.g!.health} /><span>{g.name}</span><b>{g.g!.behind}</b></button>))}</div>
          {s?.g && r.list.some((g) => g.id === s.id) && behind(s.id, net.nodes).length > 0 && <div className="mo-sch__n">{behind(s.id, net.nodes).slice(0, 60).map(({ n, v }) => <span key={n.id} className="mo-chip"><Who n={n} id={n.id} gw={false} /><SnrBar v={v.snr} /></span>)}</div>}
        </section>))}</div>
    </div>)
}
