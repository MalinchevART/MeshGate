/* NOC: дървото с полета. MeshControl е отделен сектор: шестоъгълник, двойни рамки и лилава зона. */
import type { DrawProps, TreeDraw } from '../_shared/net/NetTree'
import { brName } from '../_shared/net/NetTree'
import { blinks, healthTone } from '../../core/mon'
import { t } from '../../i18n'
import { n0 } from '../_shared/net/parts'
import { fitText } from '../_shared/net/fitText'

const TONE = { ok: 'var(--status-success)', warn: 'var(--status-warning)', bad: 'var(--status-danger)', off: 'var(--text-muted)' }
const link = (x1: number, y1: number, x2: number, y2: number) => { const m = (y1 + y2) / 2; return `M${x1} ${y1}C${x1} ${m} ${x2} ${m} ${x2} ${y2}` }
const GH = 26, NH = 22, YB = 84, BH = 32
const NetTreeNoc = (({ L, br, by, heard, sel, onSel, lit, names, lines, color, width, main }: DrawProps) => {
  const gy = new Map(L.gws.map((g) => [g.id, g])), bx = new Map(L.br.map((b) => [b.id, b]))
  const act = (id: string, tip: string) => ({ tabIndex: 0, role: 'button', 'data-tip': tip, 'aria-label': tip, 'aria-pressed': sel === id, onClick: (e: { stopPropagation: () => void }) => { e.stopPropagation(); onSel(id) }, onKeyDown: (e: { key: string; preventDefault: () => void }) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSel(id) } } })
  const gw = NetTreeNoc.cell.gw - 10, nw = NetTreeNoc.cell.nw - 8, on = (b: boolean) => (b ? ' lit' : '')
  const ups = L.gws.flatMap((g) => { const x = by.get(g.id)!.g!; return (x.sid ? [x.sid] : [...x.bridges, ...(x.direct || !x.bridges.length ? ['direct'] : [])]).filter((b) => bx.has(b)).map((b) => ({ g, b })) })
  const rel = sel && by.get(sel)?.g && gy.has(sel) ? (by.get(sel)!.via ?? []).filter((v) => gy.has(v.gw)) : []
  return (
    <g className={`nx${sel ? ' focus' : ''}`}>
      {L.br.filter((b) => br.get(b.id)?.suite).map((b) => <rect key={b.id} className="nx-sec" x={b.x0 + 4} y={56} width={b.x1 - b.x0 - 8} height={L.yN - 66} rx={10} />)}
      {L.br.map((b) => <path key={b.id} className={`nx-l nx-up${on(lit.bridges.has(b.id))}`} d={link(L.core.x, 42, b.x, YB)} stroke={br.get(b.id)?.suite ? 'var(--nx-prog)' : TONE[br.get(b.id)!.tone]} strokeWidth={3.5} />)}
      {ups.map(({ g, b }) => <path key={g.id + b} className={`nx-l nx-up${on(lit.gws.has(g.id) && lit.bridges.has(b))}`} d={link(bx.get(b)!.x, YB + BH, g.x, g.y)} stroke={br.get(b)?.suite ? 'var(--nx-prog)' : TONE[healthTone[by.get(g.id)!.g!.health]]} strokeWidth={1.4} />)}
      {(lines || sel) && L.nodes.flatMap((n) => (by.get(n.id)!.via ?? []).filter((v) => gy.has(v.gw)).map((v) => { const g = gy.get(v.gw)!, l = lit.nodes.has(n.id) && lit.gws.has(v.gw); return lines || l ? <path key={n.id + v.gw} className={`nx-l nx-rf${on(l)}${main && gy.has(main) && v.gw !== main ? ' oth' : ''}`} d={link(g.x, g.y + GH, n.x, n.y)} stroke={color(v.snr)} strokeWidth={width(v.n)} /> : null }))}
      {rel.map((v) => { const a = gy.get(sel!)!, g = gy.get(v.gw)!; return <path key={v.gw} className="nx-l nx-rel" d={`M${a.x} ${a.y + GH / 2}Q${(a.x + g.x) / 2} ${Math.min(a.y, g.y) - 40} ${g.x} ${g.y + GH / 2}`} stroke={color(v.snr)} strokeWidth={2} /> })}
      {L.br.length > 0 && <g className="nx-n nx-core lit"><rect x={L.core.x - 80} y={6} width={160} height={36} rx={5} /><text x={L.core.x} y={30} textAnchor="middle">MeshGate</text></g>}
      {L.br.map((b) => { const x = br.get(b.id)!, s = !!x.suite, w = 216, tip = `${brName(x)}${s ? ` · ${x.name}` : ''}: ${x.tone === 'bad' ? 'DOWN' : x.tone === 'off' ? '—' : 'UP'} · ${n0(x.n24)} ${t('nt.tr.pk24')}`; return (
        <g key={b.id} className={`nx-n nx-b${s ? ' nx-prog' : ''}${on(lit.bridges.has(b.id))}${sel === b.id ? ' sel' : ''}${x.tone === 'bad' ? ' nx-bad' : ''}`} style={{ ['--c' as string]: s ? 'var(--nx-prog)' : TONE[x.tone] }} {...act(b.id, tip)}>
          {s ? <polygon points={`${b.x - w / 2} ${YB + BH / 2} ${b.x - w / 2 + 18} ${YB} ${b.x + w / 2 - 18} ${YB} ${b.x + w / 2} ${YB + BH / 2} ${b.x + w / 2 - 18} ${YB + BH} ${b.x - w / 2 + 18} ${YB + BH}`} /> : <rect x={b.x - w / 2} y={YB} width={w} height={BH} rx={5} />}
          <text x={b.x} y={YB + 22} textAnchor="middle">{fitText(brName(x), 14)} <tspan className="s">{x.tone === 'bad' ? 'DOWN' : x.tone === 'off' ? '' : 'UP'}</tspan></text></g>) })}
      {L.gws.map((g) => { const n = by.get(g.id)!, h = n.g!, s = !!h.sid, c = heard.get(g.id) ?? 0, tip = `${n.name}: ${h.health === 'up' ? 'UP' : h.health === 'down' || h.health === 'gone' ? 'DOWN' : t(`nt.tr.h.${h.health}`)} · ${t('nt.tr.heard_n', { n: c })}`; return (
        <g key={g.id} className={`nx-n${s ? ' nx-prog' : ''}${on(lit.gws.has(g.id))}${sel === g.id || main === g.id ? ' sel' : ''}${blinks(n) ? ' nx-bad' : ''}`} style={{ ['--c' as string]: TONE[healthTone[h.health]] }} {...act(g.id, tip)}>
          <rect x={g.x - gw / 2} y={g.y} width={gw} height={GH} rx={s ? 13 : 4} />{s && <rect x={g.x - gw / 2 + 3} y={g.y + 3} width={gw - 6} height={GH - 6} rx={10} className="in" />}{names && <text x={g.x} y={g.y + 18} textAnchor="middle">{fitText(n.name, 15)}</text>}</g>) })}
      {L.dots.map((d) => { const n = by.get(d.id)!, v = (n.via ?? []).find((x) => x.gw === d.gw); return <g key={d.id} className={`nx-n nx-d${on(lit.nodes.has(d.id))}${sel === d.id || main === d.id ? ' sel' : ''}`} {...act(d.id, `${n.name}: ${t('nt.tr.by1', { g: by.get(d.gw!)!.name })}`)}><circle cx={d.x} cy={d.y} r={4.2} fill={color(v?.snr)} /></g> })}
      {L.more.map((m) => <text key={m.gw} className="nx-more" x={m.x + gw / 2} y={m.y + GH + 26} textAnchor="end">+{m.n}</text>)}
      {L.nodes.map((d) => { const n = by.get(d.id)!; return <g key={d.id} className={`nx-n nx-node${on(lit.nodes.has(d.id))}${sel === d.id || main === d.id ? ' sel' : ''}`} {...act(d.id, `${n.name}: ${t('nt.tr.by_n', { n: (n.via ?? []).length })}`)}><rect x={d.x - nw / 2} y={d.y} width={nw} height={NH} rx={11} />{names && <text x={d.x} y={d.y + 16} textAnchor="middle">{fitText(n.name, 15)}</text>}</g> })}
    </g>)
}) as TreeDraw
NetTreeNoc.cell = { gw: 134, gh: 60, nw: 128, nh: 30, dot: 10, dots: 2, top: 152, gap: 34, pad: 26 }
NetTreeNoc.look = 'noc'
export default NetTreeNoc
