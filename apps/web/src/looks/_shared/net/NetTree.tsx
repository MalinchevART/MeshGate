/* Дървото на мрежата: MeshGate → bridge (или MeshControl) → гейт → възел, всичко наведнъж. Тук са изборът „Покажи“, включвателите и мащабът;
 * рисунката е на облика (Draw). Подредбата се смята в core/nettree и не се мести, докато не се появи или изчезне устройство. */
import { useEffect, useMemo, useState } from 'react'
import type { ComponentType, ReactNode } from 'react'
import { snrTone, snrVar } from '../../../core/mon'
import type { MonNet, MonNode } from '../../../core/mon'
import { branches, pathOf } from '../../../core/net'
import type { TreeBranch, TreePath } from '../../../core/net'
import { layoutTree } from '../../../core/nettree'
import type { TCell, TLayout } from '../../../core/nettree'
import { Link } from '../../../core/router'
import { netUrl, setWin, useWin } from '../../../core/active'
import { useLive } from '../../../core/live'
import ActiveSwitch from '../ActiveSwitch'
import { useScope } from '../../../core/scope'
import { t, useLang } from '../../../i18n'
import { HelpQ } from '../help'
import ZoomBox from './ZoomBox'
import { n0 } from './parts'

export interface DrawProps { L: TLayout; br: Map<string, TreeBranch>; by: ReadonlyMap<string, MonNode>; heard: ReadonlyMap<string, number>; sel: string | null; onSel: (id: string) => void; lit: TreePath; names: boolean; lines: boolean; color: (snr: number | null | undefined) => string; width: (n: number) => number; /** гейтът или възелът, избран от полетата */ main?: string | null }
export type TreeDraw = ComponentType<DrawProps> & { cell: TCell; look: string }
type Sw = { names: boolean; lines: boolean; solo: boolean; all: boolean }
const DEF: Sw = { names: true, lines: true, solo: true, all: false }, KEY = 'mg.tree.sw'
const load = (): Sw => { try { return { ...DEF, ...JSON.parse(localStorage.getItem(KEY) || '{}') } } catch { return DEF } }
/** нивата на картината: всичко · само горните (MeshGate → bridge → гейт) · само гейтове и възли */
const LV = ['all', 'top', 'low'] as const
type Lv = (typeof LV)[number]
const GO: Record<string, string> = { mine: '/points', net: '/points', suite: '/integrations', fav: '/nodes' }
const GR = ['all', 'net', 'mine', 'suite', 'fav'] as const
/** самият гейт е в групата; чуждите, които моят гейт чува, не са моя мрежа */
const ownIn = (n: MonNode, g: (typeof GR)[number]) => g === 'all' || (g === 'net' ? !!(n.mine || n.suite) : !!n[g])
export const brName = (b: TreeBranch): string => (b.id === 'direct' ? t('noc.direct') : b.suite ? progName(b.suite) : b.name)
export const progName = (p: string): string => { const k = `nt.prog.${p}`, v = t(k); return v === k ? p : v }

export default function NetTree({ net: net24, sel, onSel, Draw }: { net: MonNet; sel: string | null; onSel: (id: string | null) => void; Draw: TreeDraw }) {
  useLang()
  const win = useWin(), q = useLive<MonNet>(netUrl(win), { interval: 15_000 }), net = q.data ?? net24
  const [sw, setSw] = useState<Sw>(load), [bId, setB] = useState(''), [gId, setG] = useState(''), [nId, setN] = useState(''), [lv, setLv] = useState<Lv>('all'), scope = useScope(), [grp, setGrp] = useState<(typeof GR)[number]>(scope)
  useEffect(() => { setGrp(scope) }, [scope])
  const flip = (k: keyof Sw) => { const n = { ...sw, [k]: !sw[k] }; setSw(n); try { localStorage.setItem(KEY, JSON.stringify(n)) } catch { /* само за този път */ } }
  const by = useMemo(() => new Map(net.nodes.map((n) => [n.id, n])), [net])
  const T = useMemo(() => branches(net), [net])
  const inB = useMemo(() => new Set(bId ? T.find((b) => b.id === bId)?.gws.map((g) => g.n.id) : undefined), [T, bId])
  const view = useMemo(() => {
    const live = (n: MonNode) => n.g!.packets > 0               // нищо, пратено в избраното време → не се рисува
    const vias = (n: MonNode) => (n.via ?? []).map((v) => v.gw)
    // избран възел → всички гейтове, които го чуват; избран гейт → възлите му и другите гейтове, които чуват същите възли
    const mineN = nId ? net.nodes.filter((n) => n.id === nId) : gId ? net.nodes.filter((n) => !n.g && vias(n).includes(gId)) : null
    const only = mineN ? new Set([...(gId && !nId ? [gId] : []), ...mineN.flatMap(vias)]) : null
    const B = T.map((b) => ({ ...b, gws: b.gws.filter((g) => (only ? only.has(g.n.id) : (!bId || b.id === bId) && live(g.n) && ownIn(g.n, grp))) })).filter((b) => b.gws.length || (!only && (bId ? b.id === bId : !!b.suite && (grp === 'all' || grp === 'net' || grp === 'suite') || (grp === 'all' && b.id !== 'direct'))))
    const at = new Set(B.flatMap((b) => b.gws.map((g) => g.n.id)))
    const N = lv === 'top' ? [] : (mineN ?? net.nodes.filter((n) => !n.g)).map((n) => ({ id: n.id, via: vias(n).filter((g) => at.has(g)) })).filter((n) => n.via.length && (sw.solo || mineN || n.via.length > 1))
    return { B, N, br: new Map(lv === 'low' ? [] : B.map((b) => [b.id, b])), gw: at.size }
  }, [net, T, by, bId, gId, nId, lv, grp, sw.solo])
  const one = gId || nId
  const full = !!one || sw.all
  const sig = `${win}|${bId}|${gId}|${nId}|${lv}|${grp}|${full}|${view.B.map((b) => `${b.id}:${b.gws.map((g) => g.n.id).sort().join()}`).join(';')}|${view.N.map((n) => n.id + (n.via.length > 1 ? '+' : '')).sort().join()}`
  const memo = useMemo(() => new Map<string, TLayout>(), [sig, Draw])       // eslint-disable-line react-hooks/exhaustive-deps
  const heard = useMemo(() => { const m = new Map<string, number>(); view.N.forEach((n) => n.via.forEach((v) => m.set(v, (m.get(v) ?? 0) + 1))); return m }, [view])
  const lit = pathOf(sel, by, view.B), max = Math.max(1, ...net.nodes.map((n) => n.n24)), s = sel ? by.get(sel) : undefined
  const pick = (id: string) => onSel(id === sel ? null : id)
  const nm = (id: string) => by.get(id)?.name ?? id
  const says = !sel ? (nId ? t('nt.tr.say_n', { n: nm(nId), g: view.gw }) : gId ? t('nt.tr.say_g', { n: nm(gId), c: lv === 'top' ? heard.get(gId) ?? 0 : view.N.length, m: view.N.filter((n) => n.via.length > 1).length, g: Math.max(0, view.gw - 1) }) : t('nt.tr.how')) : s?.g ? t('nt.tr.say_gw', { n: s.name, c: heard.get(s.id) ?? 0, b: [...lit.bridges].map((b) => { const x = T.find((o) => o.id === b); return x ? brName(x) : b }).join(', ') })
    : s ? t('nt.tr.say_node', { n: s.name, c: (s.via ?? []).length, g: (s.via ?? []).slice(0, 8).map((v) => nm(v.gw)).join(', ') + ((s.via ?? []).length > 8 ? ' …' : ''), b: [...lit.bridges].map((b) => { const x = T.find((o) => o.id === b); return x ? brName(x) : b }).join(', ') })
    : t('nt.tr.say_br', { n: brName(T.find((b) => b.id === sel) ?? T[0]), g: lit.gws.size, c: lit.nodes.size })
  const az = (a: MonNode, b: MonNode) => a.name.localeCompare(b.name)
  const allGw = useMemo(() => net.nodes.filter((n) => n.g && n.g.packets > 0 && (!bId || inB.has(n.id)) && ownIn(n, grp)).sort(az), [net, bId, inB, grp])
  const allN = useMemo(() => { const ok = new Set(gId ? [gId] : allGw.map((g) => g.id)); return net.nodes.filter((n) => !n.g && (n.via ?? []).some((v) => ok.has(v.gw))).sort(az) }, [net, gId, allGw])
  const cnt = useMemo(() => Object.fromEntries(GR.map((g) => [g, net.nodes.filter((n) => n.g && n.g.packets > 0 && ownIn(n, g)).length])), [net])
  const hasGrp = net.nodes.some((n) => n.g && ownIn(n, grp))          // има такива, но в това време не са пращали
  const clear = () => { setB(''); setG(''); setN(''); onSel(null) }
  const gone = (L: MonNode[], id: string) => (id && !L.some((n) => n.id === id) ? by.get(id) : undefined)            // избраното остава в списъка, дори да излезе от него
  const field = (k: 'b' | 'g' | 'n', v: string, on: (x: string) => void, kids: ReactNode) => <label className={`tr-f${v ? ' on' : ''}`}><b>{t(`nt.tr.f.${k}`)}</b><select className="nt-in" value={v} onChange={(e) => { on(e.target.value); onSel(null) }}><option value="">{t(`nt.tr.f.${k}0`)}</option>{kids}</select>{v && <button type="button" className="tr-x" aria-label={t('nt.tr.f.x')} title={t('nt.tr.f.x')} onClick={() => { on(''); onSel(null) }}>×</button>}</label>
  const sws: (keyof Sw)[] = ['names', 'lines', 'solo', 'all']
  const make = (vw: number, vh: number) => {
    const k = `${Math.round(vw / 20)}x${Math.round(vh / 20)}`
    let L = memo.get(k)
    if (!L) { L = lv === 'low' ? { ...layoutTree([{ id: '_', gws: [...new Set(view.B.flatMap((b) => b.gws.map((g) => g.n.id)))].sort() }], view.N, { ...Draw.cell, top: 16 }, vw, vh, full), br: [] } : layoutTree(view.B.map((b) => ({ id: b.id, gws: b.gws.map((g) => g.n.id).sort() })), view.N, Draw.cell, vw, vh, full); memo.set(k, L) }
    const P = sel ? [...L.gws.filter((g) => lit.gws.has(g.id)), ...L.nodes.filter((n) => lit.nodes.has(n.id)), ...L.dots.filter((n) => lit.nodes.has(n.id))] : []
    const lay = L, w = Draw.cell.gw / 2
    return { W: L.W, H: L.H, focus: P.length ? { x0: Math.min(...P.map((p) => p.x)) - w, x1: Math.max(...P.map((p) => p.x)) + w, y0: Math.min(...P.map((p) => p.y)) - 20, y1: Math.max(...P.map((p) => p.y)) + 50 } : null,
      mini: <>{L.gws.map((g) => <rect key={g.id} x={g.x - w + 6} y={g.y} width={w * 2 - 12} height={34} fill="var(--status-success)" />)}{L.nodes.map((n) => <rect key={n.id} x={n.x - w + 10} y={n.y} width={w * 2 - 20} height={20} fill="var(--text-muted)" />)}</>,
      body: (z: number) => <Draw L={lay} br={view.br} by={by} heard={heard} sel={sel} onSel={pick} lit={lit} names={sw.names && z > .34} lines={sw.lines} main={one || null} color={(v) => snrVar(snrTone(v))} width={(n) => 1.2 + 3.2 * Math.sqrt(n / max)} /> }
  }
  return (
    <div className="nt">
      <div className="nt-row tr-top">
        {field('b', bId, (x) => { setB(x); setG(''); setN('') }, <>{T.some((b) => b.suite) && <optgroup label={t('nt.tr.s_prog')}>{T.filter((b) => b.suite).map((b) => <option key={b.id} value={b.id}>{progName(b.suite!)} · {b.name}</option>)}</optgroup>}
          <optgroup label="Bridges">{T.filter((b) => !b.suite).map((b) => <option key={b.id} value={b.id}>{brName(b)}</option>)}</optgroup></>)}
        {field('g', gId, (x) => { setG(x); setN('') }, [gone(allGw, gId), ...allGw].map((g) => g && <option key={g.id} value={g.id}>{g.name}</option>))}
        {field('n', nId, setN, [gone(allN, nId), ...allN].map((n) => n && <option key={n.id} value={n.id}>{n.name}</option>))}
        {(bId || gId || nId) && <button type="button" className="nt-btn" onClick={clear}>{t('nt.tr.back')}</button>}
        <span className="nt-sp" /><span className="nt-row" role="group" aria-label={t('nt.tr.lv')}><b>{t('nt.tr.lv')}</b>{LV.map((k) => <button key={k} type="button" className={`nt-btn${lv === k ? ' on' : ''}`} aria-pressed={lv === k} onClick={() => { setLv(k); onSel(null) }}>{t(`nt.tr.lv.${k}`)}</button>)}<HelpQ text={t('nt.tr.lv_h')} /></span></div>
      <div className="nt-row"><span className="nt-row" role="group" aria-label={t('act.title')}><b>{t('act.title')}</b><ActiveSwitch cls="nt-btn" /><HelpQ text={t('act.h')} /></span><span className="nt-row"><b>{t('nt.tr.grp')}</b>{GR.map((g) => <button key={g} type="button" className={`nt-btn${grp === g ? ' on' : ''}`} aria-pressed={grp === g} onClick={() => { setGrp(g); clear() }}>{t(`nt.gw.g.${g}`)} · {cnt[g]}</button>)}<HelpQ text={t('nt.tr.grp_h')} /></span></div>
      <div className="nt-row tr-say" aria-live="polite"><span>{says}</span>{s && s.id !== (s.g ? gId : nId) && <button type="button" className="nt-btn" onClick={() => { if (s.g) { setG(s.id); setN('') } else setN(s.id); onSel(null) }}>{t('nt.tr.only')}</button>}</div>
      {!view.gw ? <div className="nt-empty">{t(grp === 'all' || hasGrp ? 'nt.tr.empty' : `nt.tr.none.${grp}`)}{hasGrp && win !== 'all' && <> <button type="button" className="nt-btn" onClick={() => setWin('all')}>{t('act.all')}</button></>}{grp !== 'all' && !hasGrp && <> <Link to={GO[grp]} className="nt-btn">{t(`nt.tr.go.${grp}`)} →</Link></>}</div> : <ZoomBox look={Draw.look} label={t('nt.tr.title')} resetKey={`${win}|${bId}|${gId}|${nId}|${lv}|${grp}|${full}`} onClear={() => onSel(null)} make={make}
        tools={sws.map((k) => <label key={k} className="tr-sw"><input type="checkbox" checked={sw[k]} onChange={() => flip(k)} />{t(`nt.tr.sw.${k}`)}<HelpQ text={t(`nt.tr.sw.${k}_h`)} /></label>)} />}
      <p className="nt-dim">{t('nt.tr.count', { w: t(`act.${win}_w`), g: n0(view.gw), n: n0(view.N.length), m: n0(view.N.filter((n) => n.via.length > 1).length) })}</p>
    </div>)
}
