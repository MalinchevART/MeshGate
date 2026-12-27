/* Метро: всеки bridge е перон, всеки гейт е спирка на своя линия до него (гейтовете не са свързани един с друг), възел, чут от няколко гейта, е прекачване; MeshControl е кръгова линия с двоен контур. */
import type { DrawProps, TreeDraw } from '../_shared/net/NetTree'
import { brName } from '../_shared/net/NetTree'
import { blinks } from '../../core/mon'
import { t } from '../../i18n'
import { n0 } from '../_shared/net/parts'
import { fitText } from '../_shared/net/fitText'
import { lineColor } from './kit'

const YB = 70, R = 7
const NetLines = (({ L, br, by, heard, sel, onSel, lit, names, lines, color, width, main }: DrawProps) => {
  const gy = new Map(L.gws.map((g) => [g.id, g])), on = (b: boolean) => (b ? ' lit' : '')
  const col = (id: string) => { const b = br.get(id)!; return b.suite ? 'var(--ml-prog)' : b.tone === 'off' || id === 'direct' ? 'var(--text-muted)' : lineColor(id) }
  const act = (id: string, tip: string) => ({ tabIndex: 0, role: 'button', 'data-tip': tip, 'aria-label': tip, 'aria-pressed': sel === id, onClick: (e: { stopPropagation: () => void }) => { e.stopPropagation(); onSel(id) }, onKeyDown: (e: { key: string; preventDefault: () => void }) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSel(id) } } })
  // bridge-ът е перон на цялата ширина на своя сектор; всеки гейт виси на своя собствена линия от него. Никоя линия не минава през друг гейт.
  const drop = (g: { x: number; y: number }) => `M${g.x} ${YB + 17}V${g.y}`
  return (
    <g className={`ml${sel ? ' focus' : ''}`}>
      {L.br.map((b) => <path key={b.id} className={`ml-t${on(lit.bridges.has(b.id))}`} d={`M${L.core.x} 24H${b.x}V${YB}`} stroke={col(b.id)} strokeWidth={4} strokeLinejoin="round" />)}
      {(lines || sel) && L.nodes.flatMap((n) => (by.get(n.id)!.via ?? []).filter((v) => gy.has(v.gw)).map((v) => { const g = gy.get(v.gw)!, l = lit.nodes.has(n.id) && lit.gws.has(v.gw), m = L.yN - 26 - (g.row % 4) * 5; return lines || l ? <path key={n.id + v.gw} className={`ml-t ml-rf${on(l)}${main && gy.has(main) && v.gw !== main ? ' oth' : ''}`} d={`M${g.x} ${g.y + R}V${m}L${n.x} ${Math.max(m + 8, n.y - 24)}V${n.y - 8}`} stroke={color(v.snr)} strokeWidth={width(v.n)} strokeLinejoin="round" /> : null }))}
      {L.br.map((b) => { const x = br.get(b.id)!; return <path key={b.id} className={`ml-t ml-plat${on(lit.bridges.has(b.id))}${x.tone === 'bad' ? ' ml-bad' : ''}`} d={`M${b.x0 + 14} ${YB}H${b.x1 - 14}`} stroke={col(b.id)} strokeWidth={x.suite ? 12 : 8} /> })}
      {L.gws.map((g) => { const h = by.get(g.id)!.g!, down = h.health === 'down' || h.health === 'gone', s = !!br.get(g.b)?.suite, l = lit.gws.has(g.id); return <g key={g.id}>{s && <path d={drop(g)} className={`ml-t ml-ring${on(l)}`} strokeWidth={6} />}<path d={drop(g)} className={`ml-t ml-drop${on(l)}${sel && l ? ' ml-flow' : ''}`} stroke={down ? 'var(--status-danger)' : col(g.b)} strokeWidth={sel && l ? 5 : 2.6} strokeDasharray={down ? '7 6' : undefined} /></g> })}
      {sel && L.gws.filter((g) => lit.gws.has(g.id)).flatMap((g) => (by.get(g.id)!.g!.sid ? [] : [...by.get(g.id)!.g!.bridges, ...(by.get(g.id)!.g!.direct ? ['direct'] : [])]).filter((b) => b !== g.b && br.has(b)).map((b) => { const x = L.br.find((o) => o.id === b)!.x; return <path key={g.id + b} className="ml-t lit" d={`M${x} ${YB + 17}V${g.y - 22}H${g.x}V${g.y}`} stroke={col(b)} strokeWidth={3} strokeDasharray="3 8" /> }))}
      {L.br.length > 0 && <g className="ml-g lit"><rect x={L.core.x - 84} y={4} width={168} height={40} rx={20} fill="var(--text-primary)" /><text x={L.core.x} y={30} textAnchor="middle" className="lm-h" style={{ fill: 'var(--bg-base, #111)' }}>MeshGate</text></g>}
      {L.br.map((b) => { const x = br.get(b.id)!, st = x.tone === 'bad' ? 'DOWN' : x.tone === 'off' ? '—' : 'UP', tip = `${brName(x)}${x.suite ? ` · ${x.name}` : ''}: ${st} · ${n0(x.n24)} ${t('nt.tr.pk24')}`; return (
        <g key={b.id} className={`ml-g${on(lit.bridges.has(b.id))}${sel === b.id ? ' sel' : ''}`} {...act(b.id, tip)}><rect x={b.x - 110} y={YB - 17} width={220} height={34} rx={17} fill={col(b.id)} stroke={x.suite ? 'var(--text-primary)' : undefined} strokeWidth={x.suite ? 3 : 0} /><text x={b.x} y={YB + 6} textAnchor="middle" className="lm-h">{x.suite ? '◎ ' : ''}{fitText(brName(x), 13)} · {st}</text></g>) })}
      {L.gws.map((g) => { const n = by.get(g.id)!, h = n.g!, bad = h.health === 'down' || h.health === 'gone', tip = `${n.name}: ${h.health === 'up' ? 'UP' : bad ? 'DOWN' : t(`nt.tr.h.${h.health}`)} · ${t('nt.tr.heard_n', { n: heard.get(g.id) ?? 0 })}`; return (
        <g key={g.id} className={`ml-g${on(lit.gws.has(g.id))}${sel === g.id || main === g.id ? ' sel' : ''}${blinks(n) ? ' ml-bad' : ''}`} {...act(g.id, tip)}><rect x={g.x - 60} y={g.y - 14} width={120} height={46} fill="transparent" />{main === g.id && <circle cx={g.x} cy={g.y} r={R + 8} className="mainr" />}<circle cx={g.x} cy={g.y} r={R} stroke={bad ? 'var(--status-danger)' : h.health === 'up' ? 'var(--text-primary)' : 'var(--status-warning)'} />{h.sid && <circle cx={g.x} cy={g.y} r={3} className="dot" />}{names && <text x={g.x} y={g.y + 27} textAnchor="middle">{fitText(n.name, 15)}</text>}</g>) })}
      {L.dots.map((d) => { const n = by.get(d.id)!, v = (n.via ?? []).find((x) => x.gw === d.gw); return <g key={d.id} className={`ml-g ml-d${on(lit.nodes.has(d.id))}${sel === d.id || main === d.id ? ' sel' : ''}`} {...act(d.id, `${n.name}: ${t('nt.tr.by1', { g: by.get(d.gw!)!.name })}`)}><rect x={d.x - 3.4} y={d.y - 3} width={6.8} height={6.8} rx={1.5} fill={color(v?.snr)} /></g> })}
      {L.more.map((m) => <text key={m.gw} className="ml-more" x={m.x + 60} y={m.y + 50} textAnchor="end">+{m.n}</text>)}
      {L.nodes.map((d) => { const n = by.get(d.id)!, k = (n.via ?? []).length; return <g key={d.id} className={`ml-g ml-x${on(lit.nodes.has(d.id))}${sel === d.id || main === d.id ? ' sel' : ''}`} {...act(d.id, `${n.name}: ${t('nt.tr.by_n', { n: k })}`)}><rect x={d.x - 62} y={d.y - 10} width={126} height={34} fill="transparent" /><rect className="pin" x={d.x - (k > 1 ? 12 : 6)} y={d.y - 6} width={k > 1 ? 24 : 12} height={12} rx={6} />{names && <text x={d.x} y={d.y + 21} textAnchor="middle">{fitText(n.name, 15)}</text>}</g> })}
    </g>)
}) as TreeDraw
NetLines.cell = { gw: 134, gh: 72, nw: 130, nh: 42, dot: 9, dots: 2, top: 162, gap: 40, pad: 60 }
NetLines.look = 'metro'
export default NetLines
