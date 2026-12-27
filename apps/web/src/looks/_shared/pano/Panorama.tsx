/* „Мрежова панорама“ — живата героична сцена на Таблото (идея от облика „Неон“, пренесена общо за NOC и Метро).
 *  · гейтове = върхове (височина = трафик), подредени по зони; зоните са оцветени територии
 *  · мостове = кули; ядрото (MeshGate) е триъгълникът най-горе
 *  · пакетите = импулси по дъгите гейт → мост → ядро; червените са спрени от защитите на моста и угасват в него
 *  · клик върху връх / кула / ядро → профил в страничния панел; клик върху импулс → „Досие на импулса“
 *  · „Машина на времето“ отдолу: плъзни към минал час — планините растат и падат
 * Цветовете и фоновете идват САМО от токените на палитрата (нула hex), шрифтът е дребен (13 px, A−/A+ го мащабират със зума на страницата).
 * Имената на гейтовете — през резолвера (безименен = ID-то му). prefers-reduced-motion → статична сцена. */
import { ptIn, uiZoom } from '../../../core/zoom'
import { useEffect, useMemo, useRef, useState } from 'react'
import { EntityChip, Glyph, Tip } from '../../../components/kit'
import { FilterButton } from '../../../components/FilterModal'
import { entityColor, entityColorValue, tokenValue } from '../../../core/colors'
import { navigate } from '../../../core/router'
import { wsHub } from '../../../core/wsHub'
import { setPref, usePrefs } from '../../../core/prefs'
import { can } from '../../../core/perms'
import type { Perms } from '../../../core/perms'
import { ZoneAsk } from './ZoneAsk'
import { motionBus } from '../../../core/motion/bus'
import { useCaptions } from '../../../core/motion/captions'
import { echoOff, echoOn, isEcho, useEcho } from '../../../core/motion/echo'
import { useToast } from '../../../components/ui'
import type { Band } from './ZoneAsk'
import { useNodeTitle } from '../../../names'
import { t, useLang } from '../../../i18n'
import { useBridges, useGuardsMany, useMatrix, useAnoms, usePano, useTimeline, tlSeries } from './data'
import type { Bridge, GuardsData, MGateway } from './data'
import { noise1 } from './terrain'
import { ago, num, pct, reducedMotion, short, useSize } from './util'
import { liveNow, onTick } from '../../../core/motion/ticker'
import { Dossier, TimeMachine } from './PanoParts'
import { dayHhmm } from '../fmt'
import { useLive } from '../../../core/live'
import { netUrl, useWin, winHours } from '../../../core/active'
import ActiveSwitch from '../ActiveSwitch'
import { snrTone, snrVar } from '../../../core/mon'
import type { MonNet, MonNode } from '../../../core/mon'
import { frontRow, layoutRoots } from '../../../core/roots'
import { HelpQ } from '../help'
import { fitText } from '../net/fitText'
import '../mon/mon.css'
import './pano.css'

const guardName = (id: string) => t(`noc.g.${id}`)

/** число с обяснение при посочване (правило: всяко число се обяснява) */
function Fact({ v, label, hint, tone }: { v: React.ReactNode; label: string; hint: string; tone?: 'danger' }) {
  return <Tip text={hint}><span className="pn-fact" tabIndex={0}><b className={tone}>{v}</b>{label}</span></Tip>
}

type P = { x: number; y: number }
type Bez = [P, P, P, P]
const bez = (b: Bez, u: number): P => {
  const v = 1 - u
  return { x: v * v * v * b[0].x + 3 * v * v * u * b[1].x + 3 * v * u * u * b[2].x + u * u * u * b[3].x, y: v * v * v * b[0].y + 3 * v * v * u * b[1].y + 3 * v * u * u * b[2].y + u * u * u * b[3].y }
}
const bezD = (b: Bez) => `M${b[0].x.toFixed(1)},${b[0].y.toFixed(1)} C${b[1].x.toFixed(1)},${b[1].y.toFixed(1)} ${b[2].x.toFixed(1)},${b[2].y.toFixed(1)} ${b[3].x.toFixed(1)},${b[3].y.toFixed(1)}`
const arc = (a: P, b: P, bow = 0.5): Bez => [a, { x: a.x, y: a.y + (b.y - a.y) * bow }, { x: b.x, y: b.y - (b.y - a.y) * bow }, b]

const ZONE_ORDER = ['own', 'external', 'unknown']
type Peak = { id: string; name: string; zone: string; packets: number; cells: Record<string, { packets: number }>; g?: MGateway; wf: number; x: number; ph: number }
export type Seg = { id: string; pk: string; gw: string; br: string; bez: Bez; color: string; rate: number; blk: number; w: number; kind: 'gb' | 'bc' | 'gc' | 'ng'; back?: boolean }
type Sel = { kind: 'gateway' | 'bridge' | 'core' | 'node'; id: string } | null
type Pulse = { s: Seg; u: number; kill: boolean; sp: number; pkt?: any; real: boolean; chain?: boolean }
export type Dos = { seg: Seg; kill: boolean; pkt?: any; real: boolean } | null

/** externalAt: ако облик има ГЛОБАЛНА машина на времето (Метро), панорамата я следва — `ms` начало на час или null = сега; без пропа показва собствената си лента. */
/** roots: как се рисуват възлите под гейтовете — „корени“ (NOC) или „спирки“ (Метро); tabs: другите изгледи на облика, на същия ред. */
export default function Panorama({ me, externalAt, roots = 'root', tabs }: { me: { role: string; perms: Perms }; externalAt?: number | null; roots?: 'root' | 'stop'; tabs?: React.ReactNode }) {
  useLang()
  const prefs = usePrefs()
  const palette = prefs.palette
  const pins = prefs.pano ?? {}
  /* Е1ж: режим „Подреди“ — влачене на обекти, закачане в профила, мащаб/местене на изгледа, смяна на зона през ярко потвърждение */
  const [arr, setArr] = useState(false)
  const [drag, setDrag] = useState<{ k: string; x: number; y: number; dx: number; dy: number; x0: number; y0: number; overBand: Band | null } | null>(null)
  const toast = useToast()
  const [pan, setPan] = useState<{ sx: number; sy: number; tx: number; ty: number } | null>(null)
  const [view, setView] = useState({ k: 1, tx: 0, ty: 0 })
  const [focusZ, setFocusZ] = useState<string | null>(null)
  const [zoneAsk, setZoneAsk] = useState<{ gw: string; name: string; band: Band } | null>(null)
  const canZone = can(me.perms, 'zones', 'configure')
  const [ref, sz] = useSize<HTMLDivElement>(300)
  const win = useWin(), hours = winHours[win]
  const mx = useMatrix(hours)
  const [atOwn, setAt] = useState<number | null>(null)
  const tl0 = useTimeline(48)
  const at = externalAt === undefined ? atOwn : externalAt == null ? null : (() => { const i = (tl0.data?.hours ?? []).findIndex((h) => new Date(h).getTime() === externalAt); return i < 0 || i >= (tl0.data?.hours.length ?? 0) - 1 ? null : i })()
  const [playing, setPlaying] = useState(false)
  const pm0 = usePano(hours, at), mon = useLive<MonNet>(netUrl(win), { interval: 15_000 })
  // „сега“ се мери по часовника на сървъра, не по този на браузъра
  const pm = useMemo(() => { if (at != null || win !== 'now') return pm0; const ok = new Set((mon.data?.nodes ?? []).filter((n) => n.g && n.g.packets > 0).map((n) => n.id)); return { ...pm0, gateways: pm0.gateways.filter((g) => ok.has(g.gateway_id.toLowerCase())) } }, [pm0, at, win, mon.data])
  const anAll = useAnoms(60)
  const alarmGw = new Set((anAll.data?.anomalies ?? []).filter((a) => a.status === 'open' && a.culprit?.type === 'gateway').map((a) => a.culprit!.id))
  const br = useBridges(6000)
  const zog = pm.zog
  const bridges = br.data ?? []
  const guards = useGuardsMany(bridges.map((b) => b.id), 6000)
  const [sel, setSel] = useState<Sel>(null)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [dos, setDos] = useState<Dos>(null)
  const [call, setCall] = useState<string | null>(null)          // гейт, извикан от задната планина
  const [hov, setHov] = useState<string | null>(null)
  const [wide, setWide] = useState(false)
  const [nodesOn, setNodesOn] = useState(() => { try { return localStorage.getItem('mg.pano.nodes') !== '0' } catch { return true } })
  const nodeBy = useMemo(() => new Map((mon.data?.nodes ?? []).map((n) => [n.id, n])), [mon.data])
  const canvas = useRef<HTMLCanvasElement | null>(null)
  const box = useRef<HTMLDivElement | null>(null)
  const hit = useRef<(x: number, y: number) => Pulse | null>(() => null)
  const lastPkt = useRef<any>(null)
  const tls = useMemo(() => tlSeries(pm.tl), [pm.tl])
  const nameOf = useNodeTitle()
  const w = Math.max(320, sz.w), h = Math.max(260, sz.h)

  /* ——— геометрия ——— (до ~100 гейта: най-силните са върхове, останалите — „вериги“ по зона; клик върху верига = разгъване) ——— */
  const geo = useMemo(() => {
    const all = [...pm.gateways]
    const zOf = (g: MGateway) => pm.zog[g.gateway_id] ?? 'unknown'
    const zRank = (z: string) => { const i = ZONE_ORDER.indexOf(z); return i < 0 ? 2 : i }
    const maxG = Math.max(3, Math.floor((w - 60) / 104))
    const groups = ZONE_ORDER.map((z) => ({ z, list: all.filter((g) => zOf(g) === z).sort((a, b) => b.total.packets - a.total.packets) })).filter((x) => x.list.length)
    const mk = (g: MGateway): Peak => ({ id: g.gateway_id, name: nameOf(g.gateway_id, g.name), zone: zOf(g), packets: g.total.packets, cells: g.cells, g, wf: 1, x: 0, ph: 0 })
    const split = frontRow(groups.map((g) => ({ z: g.z, list: g.list.map(mk) })), maxG, expanded, call)
    const list: Peak[] = split.front.flatMap((g) => g.list)
    const pad = 30, tw = list.reduce((a, p) => a + p.wf, 0) || 1, unit = (w - 2 * pad) / tw
    let cx = pad
    list.forEach((p) => { p.x = cx + (p.wf * unit) / 2; cx += p.wf * unit })
    const maxP = Math.max(1, ...list.map((p) => p.packets))
    list.forEach((p) => { p.ph = (0.04 + 0.12 * Math.sqrt(p.packets / maxP)) * h })
    const rowsN = unit < 78 ? 3 : unit < 100 ? 2 : 1   // редове за имената под върховете (при гъсто — на стъпала, за да не се припокриват)
    const y0 = nodesOn ? h * 0.49 : Math.min(h * 0.82, h - (rowsN > 2 ? 84 : 70)), hs = nodesOn ? 1 : 1.7
    const ridgeRaw = (x: number) => {
      let m = 0
      for (const p of list) { const d = Math.abs(x - p.x) / (unit * p.wf * 1.25); if (d < 1) m = Math.max(m, p.ph * Math.pow(1 - d, 1.35)) }
      return m * hs + h * 0.04 + (noise1(x / 70, 3) + 1) * h * 0.012
    }
    const ridgeY = (x: number) => y0 - ridgeRaw(x)
    const pts: string[] = []
    for (let x = -8; x <= w + 8; x += 6) pts.push(`${x.toFixed(0)},${ridgeY(x).toFixed(1)}`)
    const ridge = `M${pts.join(' L')}`
    const farY = (x: number) => y0 - h * 0.17 * hs - (noise1(x / 130, 8) + 1) * h * 0.028 * hs
    const farPts: string[] = []
    for (let x = -8; x <= w + 8; x += 8) farPts.push(`${x.toFixed(0)},${farY(x).toFixed(1)}`)
    const far = `M${farPts.join(' L')}`
    const gx: Record<string, P> = {}
    list.forEach((p) => { gx[p.id] = { x: p.x, y: ridgeY(p.x) } })
    // кули: по средно x на чутите върхове
    const bs = pm.bridges.filter((b) => !b.direct)
    const raw = bs.map((b, i) => { const xs = list.filter((p) => p.cells[b.id]).map((p) => p.x); return { b, x: xs.length ? xs.reduce((a, c) => a + c, 0) / xs.length : pad + ((i + 0.5) / bs.length) * (w - 2 * pad) } })
    raw.sort((a, b) => a.x - b.x)
    const minGap = Math.min(150, (w - 160) / Math.max(1, raw.length))
    for (let i = 1; i < raw.length; i++) if (raw[i].x - raw[i - 1].x < minGap) raw[i].x = raw[i - 1].x + minGap
    const over = raw.length ? raw[raw.length - 1].x - (w - 90) : 0
    if (over > 0) raw.forEach((r, i) => { r.x -= over * ((i + 1) / raw.length) })
    const bx: Record<string, P> = {}
    raw.forEach((r, i) => { bx[r.b.id] = { x: r.x, y: h * (0.15 + (i % 2) * 0.045) } })
    const core: P = { x: w / 2, y: Math.max(44, h * 0.062) }
    // територии (по зона)
    const terr: { z: string; x0: number; x1: number; n: number }[] = []
    list.forEach((p) => {
      const n = 1
      const last = terr[terr.length - 1]
      if (last && last.z === p.zone) { last.x1 = p.x + (p.wf * unit) / 2; last.n += n } else terr.push({ z: p.zone, x0: p.x - (p.wf * unit) / 2, x1: p.x + (p.wf * unit) / 2, n })
    })
    if (terr.length) { terr[0].x0 = 0; terr[terr.length - 1].x1 = w }
    terr.forEach((z) => { z.n = groups.find((g) => g.z === z.z)?.list.length ?? z.n })
    // задната планина: останалите гейтове, всеки е светлинка над своята зона
    const back: Peak[] = split.back.flatMap((g) => { const z = terr.find((q) => q.z === g.z)!; return g.list.map((p, i) => { let x = z.x0 + 10 + ((i + 0.5) / g.list.length) * (z.x1 - z.x0 - 20); const near = list.find((q) => Math.abs(q.x - x) < 11); if (near) x = near.x + (x < near.x ? -13 : 13); gx[p.id] = { x, y: farY(x) - 2 }; return { ...p, x } }) })
    // сегменти
    const segs: Seg[] = []
    const perH = at == null ? hours : 1
    const rate = (pk: number) => 0.18 + 1.5 * Math.min(1, Math.log10(1 + pk / perH) / 4.6)
    const bsum: Record<string, { rate: number }> = {}
    const isBack = new Set(back.map((p) => p.id))
    ;[...list, ...back].forEach((p) => {
      const a = gx[p.id], bk = isBack.has(p.id)
      const cells = Object.entries(p.cells).filter(([id]) => bx[id])
      const gid = p.g ? p.id : ''
      if (!cells.length) { segs.push({ id: `${p.id}>core`, pk: p.id, gw: gid, br: '', bez: arc(a, core, 0.35), color: 'direct', rate: rate(p.packets) * (bk ? 0.15 : 0.6), blk: 0, w: bk ? 0.8 : 1.4, kind: 'gc', back: bk }); return }
      for (const [bid, c] of cells) {
        const r = rate(c.packets) * (bk ? 0.18 : nodesOn ? 0.45 : 1)
        segs.push({ id: `${p.id}>${bid}`, pk: p.id, gw: gid, br: bid, bez: arc(a, bx[bid], 0.55), color: bid, rate: r, blk: 0, w: bk ? 0.8 : 1.3 + Math.min(2.2, Math.log10(1 + c.packets) / 2.2), kind: 'gb', back: bk })
        bsum[bid] = { rate: (bsum[bid]?.rate ?? 0) + r }
      }
    })
    Object.keys(bx).forEach((bid) => segs.push({ id: `${bid}>core`, pk: '', gw: '', br: bid, bez: arc(bx[bid], core, 0.5), color: bid, rate: Math.min(4.5, (bsum[bid]?.rate ?? 0.3) * 0.7), blk: 0, w: 2.2, kind: 'bc' }))
    const peakOf = Object.fromEntries([...list, ...back].map((p) => [p.id, p.id]))
    return { peakOf, rowsN, peaks: list, back, ridge, far, ridgeY, gx, bx, core, terr, segs, y0, unit, pad, rawN: all.length, groups: groups.map((g) => ({ z: g.z, n: g.list.length })) }
  }, [pm.gateways, pm.bridges, pm.zog, w, h, hours, at, expanded, call, nodesOn, nameOf]) // eslint-disable-line react-hooks/exhaustive-deps

  /* ——— Е1ж: закачени позиции (профил) + текущото влачене → крайните позиции и дъгите ——— */
  const pos = useMemo(() => {
    const gx: Record<string, P> = { ...geo.gx }, bx: Record<string, P> = { ...geo.bx }
    let core = geo.core
    const put = (k: string): P | undefined => {
      if (drag?.k === k) return { x: drag.x, y: drag.y }
      const f = pins[k]
      return f ? { x: f[0] * w, y: f[1] * h } : undefined
    }
    [...geo.peaks, ...geo.back].forEach((p) => { if (p.g) { const q = put(`g:${p.id}`); if (q) gx[p.id] = q } })
    Object.keys(bx).forEach((id) => { const q = put(`b:${id}`); if (q) bx[id] = q })
    const qc = put('core'); if (qc) core = qc
    const segs = geo.segs.map((s) => ({ ...s, bez: s.kind === 'bc' ? arc(bx[s.br], core, 0.5) : s.kind === 'gb' ? arc(gx[s.pk], bx[s.br], 0.55) : arc(gx[s.pk], core, 0.35) }))
    return { gx, bx, core, segs }
  }, [geo, pins, drag, w, h])
  /* ——— възлите: под гейта, който ги чува най-много; един възел е само на едно място ——— */
  const nod = useMemo(() => {
    const id = new Map([...geo.peaks, ...geo.back].map((p) => [p.id.toLowerCase(), p.id])), front = new Set(geo.peaks.map((p) => p.id))
    const all = (mon.data?.nodes ?? []).filter((n) => !n.g).map((n) => ({ id: n.id, n: n.n24, via: (n.via ?? []).flatMap((v) => { const gw = id.get(v.gw); return gw ? [{ gw, n: v.n, snr: v.snr }] : [] }) })).filter((n) => n.via.length)
    const L = layoutRoots(geo.peaks.map((p) => ({ id: p.id, x: p.x, w: geo.unit })), nodesOn ? all : [], geo.y0 + 26 + geo.rowsN * 14, h - 46)
    return { ...L, via: new Map(all.map((n) => [n.id, n.via])), total: all.length, many: all.filter((n) => n.via.length > 1).length, far: all.filter((n) => !n.via.some((v) => front.has(v.gw))).length, at: new Map(L.items.map((i) => [i.id, i])) }
  }, [geo, mon.data, nodesOn, h])
  const tone = (id: string, pk: string) => snrTone(nod.via.get(id)?.find((v) => v.gw === pk)?.snr)
  const nodeSegs = useMemo<Seg[]>(() => { const sum = Math.max(1, nod.items.reduce((a, i) => a + (nodeBy.get(i.id)?.n24 ?? 0), 0)); return nod.items.map((i) => ({ id: `n:${i.id}`, pk: i.pk, gw: i.pk, br: '', bez: arc({ x: i.x, y: i.y }, pos.gx[i.pk], 0.5), color: `snr-${tone(i.id, i.pk)}`, rate: Math.min(0.35, (6 * (nodeBy.get(i.id)?.n24 ?? 0)) / sum), blk: 0, w: 1, kind: 'ng' as const })) }, [nod, pos.gx, nodeBy]) // eslint-disable-line react-hooks/exhaustive-deps
  const segsAll = useMemo(() => [...pos.segs, ...nodeSegs], [pos.segs, nodeSegs])
  const geoRef = useRef(geo)
  geoRef.current = geo
  const zoneOfPeak = useMemo(() => Object.fromEntries([...geo.peaks, ...geo.back].map((p) => [p.id, p.zone])), [geo])
  const segKey = geo.segs.map((s) => s.id).join('|')
  // при „намалено движение“ платното е статично → прерисува се и при мащаб/местене/влачене, за да съвпада със SVG-то
  const stillKey = reducedMotion() ? `${view.k}|${view.tx}|${view.ty}|${pos.segs.map((s) => `${s.bez[0].x | 0},${s.bez[0].y | 0},${s.bez[3].x | 0},${s.bez[3].y | 0}`).join(';')}` : ''
  const pinned = (k: string) => !!pins[k]

  /* ——— импулси (canvas) ——— */
  const stat = useRef({ peakOf: geo.peakOf, segs: segsAll, items: nod.at, gx: pos.gx, hits: {} as Record<string, number>, map: {} as Record<string, Seg>, core: pos.core, view, focus: null as string | null, zop: zoneOfPeak, blk: {} as Record<string, number>, cols: {} as Record<string, string>, flash: 0, bursts: [] as { x: number; y: number; age: number; c: string }[], sel: null as Sel })
  stat.current.segs = segsAll
  stat.current.items = nod.at
  stat.current.gx = pos.gx
  stat.current.peakOf = geo.peakOf
  stat.current.map = Object.fromEntries(segsAll.map((s) => [s.id, s]))
  stat.current.core = pos.core
  stat.current.view = view
  stat.current.focus = focusZ
  stat.current.zop = zoneOfPeak
  stat.current.sel = sel
  useEffect(() => {
    const blk: Record<string, number> = {}
    for (const b of bridges) { const g: GuardsData | undefined = guards[b.id]; const m = g?.totals.m15; blk[b.id] = at != null ? pm.blockedShare[b.id] ?? 0 : m && m.received > 0 ? m.blocked / m.received : 0 }
    stat.current.blk = blk
    const cols: Record<string, string> = { direct: tokenValue('--text-muted'), danger: tokenValue('--status-danger'), core: tokenValue('--accent-primary') }
    for (const k of ['good', 'fair', 'poor', 'bad', 'none']) cols[`snr-${k}`] = tokenValue(`--snr-${k}`) || tokenValue('--text-muted')
    for (const b of bridges) cols[b.id] = entityColorValue('bridge', b.id)
    stat.current.cols = cols
  }, [bridges.map((b) => `${b.id}:${guards[b.id]?.totals.m15.blocked ?? 0}`).join('|'), palette, at, pm.blockedShare]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const cv = canvas.current
    if (!cv) return
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    cv.width = w * dpr; cv.height = h * dpr
    const ctx = cv.getContext('2d')
    if (!ctx) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    type Pt = Pulse
    const pts: Pt[] = []
    const cur = (p: Pt) => stat.current.map[p.s.id] ?? p.s
    hit.current = (x, y) => { let best: Pt | null = null, bd = 18; for (const p of pts) { const q = bez(cur(p).bez, p.u); const d = Math.hypot(q.x - x, q.y - y); if (d < bd) { bd = d; best = p } } return best }
    const acc: Record<string, number> = {}
    const still = reducedMotion()
    const draw = (dt: number) => {
      const S = stat.current
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, w, h)
      ctx.setTransform(dpr * S.view.k, 0, 0, dpr * S.view.k, dpr * S.view.tx, dpr * S.view.ty)
            for (const p of pts) {
        const col = p.kill ? S.cols.danger : S.cols[p.s.color] ?? S.cols.core
        const dim = (S.sel && S.sel.kind === 'gateway' && p.s.gw && p.s.gw !== S.sel.id) || (S.focus && p.s.pk && S.zop[p.s.pk] !== S.focus) ? 0.2 : 1
        const sb = cur(p).bez
        for (let k = 0; k < 7; k++) {
          const q = bez(sb, Math.max(0, p.u - k * 0.012))
          ctx.globalAlpha = (1 - k / 7) * 0.85 * dim
          ctx.fillStyle = col
          ctx.beginPath(); ctx.arc(q.x, q.y, (p.kill ? 3.6 : p.s.kind === 'ng' ? 2.4 : p.s.back ? 1.8 : 3.2) * (1 - k / 11), 0, 7); ctx.fill()
        }
        const q = bez(sb, p.u)
        ctx.globalAlpha = 0.28 * dim; ctx.beginPath(); ctx.arc(q.x, q.y, p.s.kind === 'ng' || p.s.back ? 5 : 8, 0, 7); ctx.fill()
      }
      for (const id in S.hits) { const it = S.items.get(id), a = S.hits[id]; if (!it || a <= 0) continue; ctx.globalAlpha = a; ctx.strokeStyle = S.cols.core; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(it.x, it.y, 6 + (1 - a) * 16, 0, 7); ctx.stroke() }
      for (const b of S.bursts) {
        ctx.globalAlpha = Math.max(0, 0.9 - b.age * 1.6); ctx.strokeStyle = b.c; ctx.lineWidth = 2.2
        ctx.beginPath(); ctx.arc(b.x, b.y, 6 + b.age * 46, 0, 7); ctx.stroke()
      }
      if (S.flash > 0) {
        ctx.globalAlpha = Math.min(0.8, S.flash); ctx.strokeStyle = S.cols.core ?? '#0ff'; ctx.lineWidth = 3
        ctx.beginPath(); ctx.arc(S.core.x, S.core.y, 34 + (1 - S.flash) * 40, 0, 7); ctx.stroke()
      }
      ctx.globalAlpha = 1
      void dt
    }
    if (still) {
      for (const s of stat.current.segs) if (s.kind !== 'ng' && !s.back) for (const u of [0.22, 0.5, 0.78]) pts.push({ s, u, kill: false, sp: 0, real: false, pkt: lastPkt.current })
      const tmo = setTimeout(() => draw(0), 120)
      return () => clearTimeout(tmo)
    }
    const spawn = (s: Seg, kill: boolean, pkt?: any, chain = false) => { if (pts.length < 300 && liveNow()) pts.push({ s, u: 0, kill, sp: (s.kind === 'ng' ? 0.5 : 0.3) + Math.random() * 0.12, real: !!pkt, pkt: pkt ?? lastPkt.current, chain }) }
    // пакетът продължава нагоре: възел → гейт → bridge → MeshGate; спреният свършва в bridge-а
    const onward = (p: Pt) => {
      const S = stat.current
      if (p.s.kind === 'ng') { const L = S.segs.filter((s) => s.pk === p.s.pk && (s.kind === 'gb' || s.kind === 'gc')), s = L[Math.floor(Math.random() * L.length)]; if (s) spawn(s, s.kind === 'gb' && Math.random() < (S.blk[s.br] ?? 0), p.real ? p.pkt : undefined, true) }
      else if (p.s.kind === 'gb' && p.chain) { const s = S.map[`${p.s.br}>core`]; if (s) spawn(s, false, p.real ? p.pkt : undefined) }
    }
    // Е1ж: истинските събития — пакетът тръгва от СВОЯ гейт; спрените се пръскат в моста, който ги спря (и при ⟲ повторение)
    const unsub = wsHub.subscribe((msg) => {
      const m = msg as { type?: string; data?: any } | null
      if (m?.type === 'packet' && m.data) lastPkt.current = m.data
    })
    const unsub2 = motionBus.subscribe((e) => {
      if (at != null) return
      const S = stat.current
      const it = e.k === 'heard' && e.from ? S.items.get(e.from) : undefined
      if (e.k === 'heard' && it && S.gx[S.peakOf[e.gw] ?? '']) {
        const gw = S.peakOf[e.gw]
        S.hits[e.from!] = 1
        spawn({ id: `x:${e.from}>${gw}`, pk: gw, gw, br: '', bez: arc({ x: it.x, y: it.y }, S.gx[gw], 0.5), color: 'core', rate: 0, blk: 0, w: 1, kind: 'ng' }, false, e.replay ? undefined : lastPkt.current)
        if (liveNow()) S.flash = 1
      } else if (e.k === 'heard') {
        const pk = S.peakOf[e.gw]
        const mine = pk ? S.segs.filter((s) => (s.kind === 'gb' || s.kind === 'gc') && s.pk === pk) : []
        const pool = mine.length ? mine : S.segs.filter((s) => s.kind === 'gb' || s.kind === 'gc')
        if (pool.length) spawn(pool[Math.floor(Math.random() * pool.length)], false, e.replay ? undefined : lastPkt.current)
        if (liveNow()) S.flash = 1
      } else {
        const cand = S.segs.filter((s) => s.kind === 'gb' && s.br === e.bridge)
        for (let i = 0; i < Math.min(3, e.n); i++) if (cand.length) spawn(cand[Math.floor(Math.random() * cand.length)], true)
      }
    })
    // Е1ж: общата анимационна верига на екрана (ticker) — не своя; тя спира при скрит раздел и при движение ≠ „пълно“
    const off = onTick((dt) => {
      const S = stat.current
      {
        for (const s of S.segs) {
          if (s.kind === 'ng' && at != null) continue              // в минал час няма данни за възлите
          const f = s.kind === 'gb' ? S.blk[s.br] ?? 0 : 0
          acc[s.id] = (acc[s.id] ?? Math.random()) + dt * s.rate
          while (acc[s.id] >= 1) { acc[s.id] -= 1; const k = f > 0 && Math.random() < f; spawn(s, k) }   // истинският дял спрени
        }
        for (let i = pts.length - 1; i >= 0; i--) {
          const p = pts[i]
          p.u += dt * p.sp * (p.s.kind === 'bc' ? 1.2 : 1)
          if (p.kill && p.u > 0.97) { const e = cur(p).bez[3]; S.bursts.push({ x: e.x, y: e.y, age: 0, c: S.cols.danger }); pts.splice(i, 1) } else if (p.u >= 1) { pts.splice(i, 1); onward(p) }
        }
        S.bursts.forEach((b) => (b.age += dt * 1.1)); S.bursts = S.bursts.filter((b) => b.age < 0.6)
        for (const id in S.hits) { S.hits[id] -= dt * 0.8; if (S.hits[id] <= 0) delete S.hits[id] }
        S.flash = Math.max(0, S.flash - dt * 2.2)
        draw(dt)
      }
    })
    return () => { off(); unsub(); unsub2() }
  }, [w, h, segKey, palette, at, stillKey]) // eslint-disable-line react-hooks/exhaustive-deps

  /* ——— Е1ж: субтитри на мрежата върху сцената ——— */
  const cap = useCaptions()
  const mxDay = useMatrix(24)                         // „нов гейт“ = не е чут нито веднъж за 24 ч (не само в прозореца от 2 ч)
  const echo = useEcho()
  const capRef = useRef({ pos, view, known: new Set<string>(), explain: prefs.explain, say: cap.say, names: {} as Record<string, string>, nameOf })
  capRef.current = { pos, view, known: new Set((mxDay.data?.gateways ?? []).map((g) => g.gateway_id)), explain: prefs.explain, say: cap.say, names: Object.fromEntries(pm.gateways.map((g) => [g.gateway_id, g.name])), nameOf }   // винаги текущите (режим, обяснения)
  const said = useRef(new Set<string>())
  useEffect(() => motionBus.subscribe((e) => {
    if (at != null) return
    const C = capRef.current
    const scr = (p: P) => ({ x: p.x * C.view.k + C.view.tx, y: p.y * C.view.k + C.view.ty })
    if (e.k === 'block') {
      const b = C.pos.bx[e.bridge]; if (!b) return
      const q = scr(b), g = e.guard ? guardName(e.guard) : '—'
      C.say(q.x, q.y - 34, 'block', e.n > 1 ? t('mv.c.block', { b: e.name, g, n: e.n }) : t('mv.c.block1', { b: e.name, g }), '⛔', 'bad')
    } else if (C.known.size && !C.known.has(e.gw) && !said.current.has(e.gw)) {
      said.current.add(e.gw)
      const q = scr(C.pos.core)
      C.say(q.x, q.y + 80, 'new', t('mv.c.new', { g: e.gw }), '✦', 'new')
    } else if (C.explain !== 'expert') {
      const pk = geoRef.current.peakOf[e.gw], p = pk ? C.pos.gx[pk] : undefined
      const nm = C.names[e.gw]
      if (p) { const q = scr(p); C.say(q.x, q.y - 40, 'heard', t('mv.c.heard', { g: C.nameOf(e.gw, nm ?? ''), c: e.ch ? ` · ${e.ch}` : '' }), '📡', 'ok') }
    }
  }), [at]) // eslint-disable-line react-hooks/exhaustive-deps
  const gSel = sel?.kind === 'gateway' ? pm.gateways.find((g) => g.gateway_id === sel.id) : undefined
  const nSel = sel?.kind === 'node' ? nodeBy.get(sel.id) : undefined
  const bSel = sel?.kind === 'bridge' ? bridges.find((b) => b.id === sel.id) : undefined
  const zoneName = (z: string) => t(`pano.zone.${z}`)
  const eye = sel?.kind === 'node' ? sel.id : !sel ? hov : null                     // избраният или посоченият възел
  const eyeGw = new Set((eye ? nod.via.get(eye) : undefined)?.map((v) => v.gw)), cellsOf = (id: string) => pm.gateways.find((g) => g.gateway_id === id)?.cells ?? {}
  const eyeBr = new Set([...eyeGw].flatMap((g) => Object.keys(cellsOf(g))))
  const litNode = (id: string) => (eye ? id === eye : sel?.kind === 'gateway' ? !!nod.via.get(id)?.some((v) => v.gw === sel.id) : sel?.kind === 'bridge' ? !!nod.via.get(id)?.some((v) => cellsOf(v.gw)[sel.id]) : true)
  const links = eye || sel?.kind === 'gateway' ? nod.items.filter((i) => litNode(i.id)).flatMap((i) => (nod.via.get(i.id) ?? []).filter((v) => (eye || v.gw === sel!.id) && pos.gx[v.gw]).map((v) => ({ k: `${i.id}>${v.gw}`, d: bezD(arc({ x: i.x, y: i.y }, pos.gx[v.gw], 0.5)), c: snrVar(snrTone(v.snr)) }))) : []
  const flipNodes = () => { setNodesOn(!nodesOn); try { localStorage.setItem('mg.pano.nodes', nodesOn ? '0' : '1') } catch { /* само за този път */ } }
  const zoneTo = (z: string | null) => { setFocusZ(z); setExpanded(z); setCall(null) }
  const isSelEdge = (s: Seg) => (eye ? (s.kind === 'bc' ? eyeBr.has(s.br) : eyeGw.has(s.gw)) : !sel || (sel.kind === 'gateway' && s.gw === sel.id) || (sel.kind === 'bridge' && s.br === sel.id) || (sel.kind === 'gateway' && s.kind === 'bc' && gSel?.cells[s.br]) || sel.kind === 'core')
  const live = (g: MGateway) => g.last_heard != null && Date.now() - new Date(g.last_heard).getTime() < 90_000

  const blk24 = bridges.reduce((a, b) => a + (guards[b.id]?.totals.h24.blocked ?? 0), 0)
  /** точка на екрана (спрямо кутията) → координати на сцената (обратно на мащаба и местенето) */
  const toWorld = (cx: number, cy: number) => { const q = ptIn(box.current!, { clientX: cx, clientY: cy }); return { x: (q.x - view.tx) / view.k, y: (q.y - view.ty) / view.k, sy: q.y, sx: q.x } }
  const STRIP = 78
  const bandAt = (sx: number, sy: number): Band | null => (canZone && sy > h - STRIP ? (sx < w / 3 ? 'in' : sx < (2 * w) / 3 ? 'dmz' : 'out') : null)
  const startDrag = (e: React.PointerEvent, k: string, p: P) => {
    if (!arr) return
    e.stopPropagation(); e.preventDefault()
    const q = toWorld(e.clientX, e.clientY)
    box.current?.setPointerCapture(e.pointerId)
    setDrag({ k, x: p.x, y: p.y, dx: p.x - q.x, dy: p.y - q.y, x0: p.x, y0: p.y, overBand: null })
  }
  const onDown = (e: React.PointerEvent) => {
    if (!arr || drag || (e.target as Element).closest('.pn-pano__panel,button,a,.pn-zstrip,.pn-zlabel,.pn-za')) return
    box.current?.setPointerCapture(e.pointerId)
    setPan({ sx: e.clientX, sy: e.clientY, tx: view.tx, ty: view.ty })
  }
  const onUp = () => {
    if (pan) { setPan(null); return }
    if (!drag) return
    const d = drag
    setDrag(null)
    if (d.overBand && d.k.startsWith('g:')) {
      const id = d.k.slice(2)
      setZoneAsk({ gw: id, name: pm.gateways.find((p) => p.gateway_id === id)?.name ?? id, band: d.overBand })
      return
    }
    if (Math.hypot(d.x - d.x0, d.y - d.y0) < 4) return            // клик без местене не закача обекта
    const fx = Math.min(1, Math.max(0, d.x / w)), fy = Math.min(1, Math.max(0, d.y / h))
    // чистят се закачанията на обекти, които ги няма в данните ИЗОБЩО (всички гейтове, и тези в агрегатите „+N“; мостовете без преките);
    // в минал час (Машината на времето) не се чисти нищо — там липсват гейтовете, мълчали в този час
    const live = new Set(['core', ...pm.gateways.map((g) => `g:${g.gateway_id}`), ...pm.bridges.filter((b) => !b.direct).map((b) => `b:${b.id}`)])
    const next = at != null || !pm.gateways.length || Object.keys(pins).length < 250 ? { ...pins }   // чисти се само близо до тавана 300 (мълчащ гейт не губи мястото си)
       : Object.fromEntries(Object.entries(pins).filter(([k]) => live.has(k)))
    next[d.k] = [Number(fx.toFixed(4)), Number(fy.toFixed(4))]
    setPref({ pano: next }, { strict: true }).catch(() => toast.push('danger', t('pano.pin_err')))
  }
  const onCancel = () => { setDrag(null); setPan(null) }
  const zoomBy = (f: number, cx = w / 2, cy = h / 2) => setView((v) => {
    const k = Math.min(4, Math.max(0.5, v.k * f))
    return { k, tx: cx - ((cx - v.tx) * k) / v.k, ty: cy - ((cy - v.ty) * k) / v.k }
  })
  useEffect(() => {
    const el = box.current
    if (!el) return
    const wheel = (e: WheelEvent) => {
      if (!arr && !e.ctrlKey) return            // в преглед колелцето мести страницата; мащаб — с Ctrl или в „Подреди“
      e.preventDefault()
      const q = ptIn(el, e)
      zoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15, q.x, q.y)
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [arr, w, h]) // eslint-disable-line react-hooks/exhaustive-deps
  const onPanoClick = (e: React.MouseEvent) => {
    if (arr) return
    if ((e.target as Element).closest('.pn-peak,.pn-tower,.pn-core,.pn-nd,.pn-bk,.pn-pano__panel,button,a')) return
    const q0 = toWorld(e.clientX, e.clientY)
    const pu = hit.current(q0.x, q0.y)
    if (pu?.s.kind === 'ng') { const id = pu.s.id.slice(2).split('>')[0]; setDos(null); setSel({ kind: 'node', id }) } else if (pu) { setSel(null); setDos({ seg: pu.s, kill: pu.kill, pkt: pu.pkt, real: pu.real }) } else { setDos(null); setSel(null) }
  }
  const onPanoMove = (e: React.PointerEvent) => {
    const el = box.current; if (!el) return
    if (pan) { setView((v) => ({ ...v, tx: pan.tx + (e.clientX - pan.sx) / uiZoom(), ty: pan.ty + (e.clientY - pan.sy) / uiZoom() })); return }
    if (drag) {
      const q = toWorld(e.clientX, e.clientY)
      setDrag({ ...drag, x: q.x + drag.dx, y: q.y + drag.dy, overBand: drag.k.startsWith('g:') ? bandAt(q.sx, q.sy) : null })
      return
    }
    if (arr) { el.style.cursor = (e.target as Element).closest('.pn-peak,.pn-tower,.pn-core') ? 'grab' : 'move'; return }
    const q = toWorld(e.clientX, e.clientY)
    el.style.cursor = (e.target as Element).closest('.pn-peak,.pn-tower,.pn-core') || hit.current(q.x, q.y) ? 'pointer' : ''
  }
  return (
    <div className={`pn pn--${roots}${wide ? ' pn--wide' : ''}`}>
    <div className="pn-head">
      {tabs ?? <h2>{t('pano.title')}</h2>}<HelpQ text={t('pano.help')} />
      <span className="pn-sub">{pm.live ? t('pano.count', { g: geo.rawN, n: nod.total, m: nod.many }) : t('pano.past', { t: tls[at ?? 0] ? dayHhmm(tls[at ?? 0].t) : '' })}</span>
      {arr && <span className="pn-sub">{t('pano.arr_say')}</span>}
      <div className="pn-arrbar">
        <span className="pn-seg" role="group" aria-label={t('act.title')}><em>{t('act.title')}</em><ActiveSwitch /></span>
        <span className="pn-seg" role="group" aria-label={t('pano.focus')}>
          <button type="button" className={focusZ ? 'z' : 'on'} aria-pressed={!focusZ} onClick={() => zoneTo(null)}>{t('pano.all')}</button>
          {geo.groups.map((g) => <button key={g.z} type="button" className={focusZ === g.z ? 'on' : ''} aria-pressed={focusZ === g.z} title={t('pano.focus_h', { z: zoneName(g.z) })} onClick={() => zoneTo(focusZ === g.z ? null : g.z)}><i style={{ background: entityColor('zone', g.z) }} />{t(`pano.z.${g.z}`)} {g.n}</button>)}</span>
        <button type="button" className={`pn-btn${nodesOn ? ' pn-btn--accent' : ''}`} aria-pressed={nodesOn} onClick={flipNodes}>{t('pano.nodes')}</button>
        <button type="button" className={`pn-btn${arr ? ' pn-btn--accent' : ''}`} onClick={() => { setArr(!arr); setSel(null); setDos(null) }} title={t('pano.arr_h')}>{arr ? `✓ ${t('pano.arr_done')}` : `✥ ${t('pano.arr')}`}</button>
        {arr && Object.keys(pins).length > 0 && <button type="button" className="pn-btn" onClick={() => setPref({ pano: {} })} title={t('pano.auto_h')}>↺ {t('pano.auto')}</button>}
        <span className="pn-seg"><button type="button" className="z" onClick={() => zoomBy(1 / 1.25)} aria-label={t('pano.zoom_out')}>−</button>
          {(view.k !== 1 || view.tx !== 0 || view.ty !== 0) && <button type="button" className="z" onClick={() => setView({ k: 1, tx: 0, ty: 0 })} title={t('pano.view_reset_h')}>1:1</button>}
          <button type="button" className="z" onClick={() => zoomBy(1.25)} aria-label={t('pano.zoom_in')}>+</button>
          <button type="button" className={wide ? 'on' : ''} aria-pressed={wide} onClick={() => setWide(!wide)}>{t(wide ? 'nt.z.unwide' : 'nt.z.wide')}</button></span>
      </div>
    </div>
    <div className={`pn-pano${arr ? ' pn-pano--arr' : ''}`} ref={(el) => { box.current = el; ref(el) }} onClick={onPanoClick} onPointerMove={onPanoMove}
      onPointerDown={onDown} onPointerUp={onUp} onPointerCancel={onCancel} onDoubleClick={(e) => { if (!(e.target as Element).closest('.pn-pano__panel,button')) setView({ k: 1, tx: 0, ty: 0 }) }}>
      <svg className="pn-pano__a" width={w} height={h} aria-hidden="true">
        <g transform={`translate(${view.tx},${view.ty}) scale(${view.k})`}>
        <defs>
          {geo.terr.map((z, i) => (
            <linearGradient id={`pnz${i}`} key={i} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={entityColor('zone', z.z)} stopOpacity="0" /><stop offset="0.75" stopColor={entityColor('zone', z.z)} stopOpacity="0.2" /><stop offset="1" stopColor={entityColor('zone', z.z)} stopOpacity="0.42" />
            </linearGradient>
          ))}
          <linearGradient id="pnfloor" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="var(--bg-canvas)" stopOpacity="0.15" /><stop offset="1" stopColor="var(--bg-canvas)" stopOpacity="0.95" /></linearGradient>
        </defs>
        <path d={`${geo.far} L${w + 8},${h} L-8,${h} Z`} className="pn-pano__far" />
        <path d={geo.far} className="pn-pano__farline" />
        {geo.terr.map((z, i) => <rect key={i} x={z.x0} y={h * 0.32} width={z.x1 - z.x0} height={h * 0.68} fill={`url(#pnz${i})`} />)}
        <path d={`${geo.ridge} L${w + 8},${h} L-8,${h} Z`} className="pn-pano__mt" />
        {/* жица на планината (дигитален релеф) */}
        {[0.06, 0.13, 0.22].map((o, i) => <path key={i} d={geo.ridge} className="pn-pano__wire" style={{ transform: `translateY(${o * h}px)`, opacity: (nodesOn ? 0.3 : 0.5) - i * 0.09 }} />)}
        <path d={geo.ridge} className="pn-pano__ridge" />
        <rect x={0} y={geo.y0} width={w} height={h - geo.y0} fill="url(#pnfloor)" />
        {geo.terr.map((z, i) => <line key={i} x1={z.x0 + 6} x2={z.x1 - 6} y1={h - 26} y2={h - 26} stroke={entityColor('zone', z.z)} strokeWidth={3} className="" />)}
        {pos.segs.map((s) => (
          <path key={s.id} d={bezD(s.bez)} className={`pn-pano__edge${isSelEdge(s) && !(focusZ && s.pk && zoneOfPeak[s.pk] !== focusZ) ? '' : ' dim'}${s.kind === 'gc' ? ' dash' : ''}${s.back ? ' back' : ''}`}
            style={{ stroke: s.color === 'direct' ? 'var(--text-muted)' : entityColor('bridge', s.color), strokeWidth: s.w }} />
        ))}
        {nod.stems.map((q, i) => { const g = pos.gx[q.pk], c = entityColor('zone', zoneOfPeak[q.pk]), y1 = geo.y0 + 14 + geo.rowsN * 14, dim = (focusZ && zoneOfPeak[q.pk] !== focusZ) || (sel?.kind === 'gateway' && sel.id !== q.pk)
          return <path key={i} className={`pn-stem${dim ? ' dim' : ''}`} style={{ stroke: c }} d={roots === 'stop' ? `M${g.x} ${g.y}V${y1 - 8}L${q.x} ${y1}V${q.y1}` : `M${g.x} ${g.y}C${g.x} ${y1 - 10} ${q.x} ${y1 - 30} ${q.x} ${y1}${Array.from({ length: Math.max(0, Math.round((q.y1 - y1) / 18)) }, (_, k) => `q${k % 2 ? 3.5 : -3.5} 9 0 18`).join('')}`} /> })}
        {links.map((l) => <path key={l.k} d={l.d} className="pn-link" style={{ stroke: l.c }} />)}
        </g>
      </svg>
      <canvas ref={canvas} className="pn-pano__cv" style={{ width: w, height: h }} aria-hidden="true" />
      {cap.layer}
      <svg className="pn-pano__b" width={w} height={h} role="group" aria-label={t('pano.title')}>
        <g transform={`translate(${view.tx},${view.ty}) scale(${view.k})`}>
        {/* ядро */}
        <g className={`pn-core${sel?.kind === 'core' ? ' sel' : ''}${drag?.k === 'core' ? ' drag' : ''}`} transform={`translate(${pos.core.x},${pos.core.y})`} onPointerDown={(e) => startDrag(e, 'core', pos.core)} onClick={() => { if (!arr) setSel(sel?.kind === 'core' ? null : { kind: 'core', id: 'core' }) }} tabIndex={0} role="button" aria-label="MeshGate"
          onKeyDown={(e) => { if (e.key === 'Enter') setSel({ kind: 'core', id: 'core' }) }}>
          <circle r={30} className="pn-core__halo" />
          <g className="" fill="none" stroke="var(--accent-primary)" strokeWidth={5} strokeLinecap="round" strokeLinejoin="round">
            <path d="M-24 14 L0 -22 L24 14" /><path d="M-10 14 L7 -14 L24 14" opacity="0.7" /></g>
          <circle cx={-12} cy={2} r={4} fill="var(--accent-primary)" /><circle cx={0} cy={-22} r={3.6} fill="var(--accent-primary)" />
          <text y={40} textAnchor="middle" className="pn-svgt pn-svgt--core">MeshGate{pinned('core') && arr ? ' 📌' : ''}</text>
        </g>
        {/* кули */}
        {pm.bridges.filter((b) => !b.direct && pos.bx[b.id]).map((b) => {
          const p = pos.bx[b.id], full = bridges.find((x) => x.id === b.id), g = guards[b.id]
          const on = sel?.kind === 'bridge' && sel.id === b.id
          const bl = g?.totals.m15.blocked ?? 0
          const col = entityColor('bridge', b.id)
          return (
            <g key={b.id} transform={`translate(${p.x},${p.y})`} className={`pn-tower${on || isEcho(echo, 'bridge', b.id) ? ' sel' : ''}${full?.health === 'down' ? ' down' : ''}${drag?.k === `b:${b.id}` ? ' drag' : ''}`} style={{ ['--c' as any]: col }} onMouseEnter={() => echoOn('bridge', b.id)} onMouseLeave={echoOff} onPointerDown={(e) => startDrag(e, `b:${b.id}`, p)} onClick={() => { if (!arr) setSel(on ? null : { kind: 'bridge', id: b.id }) }}
              tabIndex={0} role="button" aria-label={b.name} onKeyDown={(e) => { if (e.key === 'Enter') setSel({ kind: 'bridge', id: b.id }) }}>
              <TipG text={`${t('pano.bridge_tip', { n: b.name, g: b.gateways, b: num(bl) })}`}>
                <g>
                  <polygon points="0,-17 15,-8.5 15,8.5 0,17 -15,8.5 -15,-8.5" className="pn-tower__hex" />
                  <circle r={4.6} className="pn-tower__dot" />
                  {bl > 0 && <path d="M-9 -26 L0 -33 L9 -26 L9 -20 Q0 -14 -9 -20Z" className="pn-tower__shield" />}
                  <text y={36} textAnchor="middle" className="pn-svgt">{b.name.length > 16 ? `${b.name.slice(0, 15)}…` : b.name}{arr && pinned(`b:${b.id}`) ? ' 📌' : ''}</text>
                </g>
              </TipG>
            </g>
          )
        })}
        {/* върхове */}
        {geo.peaks.map((pk, i) => {
          const p = pos.gx[pk.id]
          const g = pk.g
          const fz = focusZ && pk.zone !== focusZ ? ' dim' : ''
          const free = !(pinned(`g:${pk.id}`) || drag?.k === `g:${pk.id}`)   // закачен/влачен връх — името върви под точката
          const ly = free ? geo.y0 + 20 + (i % geo.rowsN) * 14 : p.y + 30
          const on = sel?.kind === 'gateway' && g != null && sel.id === g.gateway_id
          const z = pk.zone
          const cell = geo.unit * pk.wf
          const rn = geo.rowsN
          const row = (i % rn) * 14
          const tight = cell < 150, maxL = Math.max(5, Math.floor((cell * (rn > 1 ? rn - 0.1 : 1) - (tight ? 14 : 60)) / 7.6))
          const gn = pk.name
          const nm = fitText(gn, maxL)
          return (
            <g key={pk.id} className={`pn-peak${fz}${drag?.k === `g:${pk.id}` ? ' drag' : ''}${on || (g && isEcho(echo, 'gateway', g.gateway_id)) ? ' sel' : ''}${g && live(g) ? ' live' : ''}${g?.trust === 'unknown' ? ' unk' : ''}${g && alarmGw.has(g.gateway_id) ? ' alarm' : ''}`} style={{ ['--c' as any]: entityColor('zone', z) }}
              onMouseEnter={() => g && echoOn('gateway', g.gateway_id)} onMouseLeave={echoOff}
              onPointerDown={(e) => g && startDrag(e, `g:${pk.id}`, p)} onClick={() => { if (!arr && g) setSel(on ? null : { kind: 'gateway', id: g.gateway_id }) }} tabIndex={0} role="button" aria-label={pk.name} onKeyDown={(e) => { if (e.key === 'Enter' && g) setSel({ kind: 'gateway', id: g.gateway_id }) }}>
              <TipG text={t('pano.peak_tip', { n: pk.name, p: num(pk.packets), z: zoneName(z) })}>
                <g>
                  <rect x={p.x - cell / 2} y={p.y - 46} width={cell} height={Math.max(90, (free ? geo.y0 + 26 : p.y + 44) - p.y + 46)} fill="transparent" />
                  <line x1={p.x} y1={p.y} x2={p.x} y2={p.y - 22} className="pn-peak__ant" />
                  <path d={`M${p.x - 8},${p.y - 30} Q${p.x},${p.y - 40} ${p.x + 8},${p.y - 30}`} className="pn-peak__wave" />
                  <circle cx={p.x} cy={p.y} r={14} className="pn-peak__ping" />
                  {g && alarmGw.has(g.gateway_id) && <><circle cx={p.x} cy={p.y} r={20} className="pn-peak__alarm" /><text x={p.x + 18} y={p.y - 18} className="pn-svgt pn-svgt--alarm">▲</text></>}
                  <circle cx={p.x} cy={p.y} r={7.5} className="pn-peak__dot" />
                  <text x={p.x} y={ly} textAnchor="middle" className="pn-svgt">{nm}<tspan className="pn-svgt--n" dx={5}>{g?.trust === 'unknown' ? '? ' : ''}{tight ? '' : short(pk.packets)}{arr && pinned(`g:${pk.id}`) ? ' 📌' : ''}</tspan></text>
                </g>
              </TipG>
            </g>
          )
        })}
        {/* задната планина: останалите гейтове */}
        {geo.back.map((b) => { const p = pos.gx[b.id], al = alarmGw.has(b.id); return (
          <g key={b.id} className={`pn-bk${focusZ && b.zone !== focusZ ? ' dim' : ''}${eyeGw.has(b.id) ? ' lit' : ''}${b.g && live(b.g) ? ' live' : ''}`} style={{ ['--c' as any]: al ? 'var(--status-danger)' : entityColor('zone', b.zone) }} transform={`translate(${p.x},${p.y})`} tabIndex={0} role="button" aria-label={b.name}
            onClick={() => { if (!arr) { setCall(b.id); setSel({ kind: 'gateway', id: b.id }) } }} onKeyDown={(e) => { if (e.key === 'Enter') { setCall(b.id); setSel({ kind: 'gateway', id: b.id }) } }}>
            <title>{t('pano.back_tip', { n: b.name, p: num(b.packets) })}</title><circle r={12} fill="transparent" /><circle r={4} className="pn-bk__d" />{eyeGw.has(b.id) && <text y={-9} textAnchor="middle" className="pn-svgt">{b.name}</text>}</g>) })}
        {/* възлите: корени (NOC) или спирки (Метро) */}
        {nod.items.map((i) => { const n = nodeBy.get(i.id)!, max = Math.max(5, Math.floor((nod.colW - 26) / 7.9)), dim = !litNode(i.id) || (focusZ && zoneOfPeak[i.pk] !== focusZ); return (
          <g key={i.id} className={`pn-nd${dim ? ' dim' : ''}${eye === i.id ? ' eye' : ''}${n.state === 'online' ? ' on' : ''}`} style={{ ['--c' as any]: snrVar(tone(i.id, i.pk)) }} transform={`translate(${i.x},${i.y})`} tabIndex={0} role="button" aria-label={n.name}
            onMouseEnter={() => setHov(i.id)} onMouseLeave={() => setHov((x) => (x === i.id ? null : x))} onClick={() => { if (!arr) { setDos(null); setSel(sel?.kind === 'node' && sel.id === i.id ? null : { kind: 'node', id: i.id }) } }} onKeyDown={(e) => { if (e.key === 'Enter') setSel({ kind: 'node', id: i.id }) }}>
            <title>{t('pano.node_tip', { n: n.name, g: (nod.via.get(i.id) ?? []).length, p: num(n.n24) })}</title><rect x={-8} y={-9} width={nod.colW - 6} height={18} fill="transparent" />
            {i.many && <circle r={7.5} className="pn-nd__r" />}<circle r={i.many ? 3.8 : 4.4} className="pn-nd__d" />
            <text x={12} y={4.5} className="pn-nd__t">{fitText(n.name, max)}</text></g>) })}
        {nod.more.map((m) => <text key={m.pk} x={m.x + 12} y={m.y + 5} className="pn-nd__t pn-nd__m" role="button" tabIndex={0} onClick={(e) => { e.stopPropagation(); setSel({ kind: 'gateway', id: m.pk }) }} onKeyDown={(e) => { if (e.key === 'Enter') setSel({ kind: 'gateway', id: m.pk }) }}>{t('pano.more', { n: m.n })}</text>)}
        {geo.terr.map((z, i) => (
          <text key={i} x={(z.x0 + z.x1) / 2} y={h - 6} textAnchor="middle" className={`pn-svgt pn-svgt--z pn-zlabel${focusZ === z.z ? ' on' : ''}`} style={{ fill: entityColor('zone', z.z) }}
            role="button" tabIndex={0} onClick={(e) => { e.stopPropagation(); zoneTo(focusZ === z.z ? null : z.z) }} onKeyDown={(e) => { if (e.key === 'Enter') zoneTo(focusZ === z.z ? null : z.z) }}>
            <title>{t('pano.focus_h', { z: zoneName(z.z) })}</title>{focusZ === z.z ? '◉ ' : ''}{zoneName(z.z)} · {z.n}</text>))}
        </g>
      </svg>
      {arr && (
        <div className="pn-zstrip" style={{ height: STRIP }} aria-label={t('pano.zs')}>
          {canZone ? (['in', 'dmz', 'out'] as Band[]).map((b) => (
            <div key={b} className={`pn-zstrip__b pn-zstrip__b--${b}${drag?.overBand === b ? ' over' : ''}`}><b>{t(`pano.zs_${b}`)}</b><span>{t('pano.zs_drop')}</span></div>
          )) : <div className="pn-zstrip__ro">{t('pano.zs_ro')}</div>}
        </div>
      )}
      {zoneAsk && <ZoneAsk gw={zoneAsk.gw} name={zoneAsk.name} band={zoneAsk.band} onClose={() => setZoneAsk(null)} />}

      <div className="pn-pano__panel pn-gl">
        {dos && !sel && <Dossier d={dos} bridges={bridges} guards={guards} gateways={pm.gateways} onClose={() => setDos(null)} />}
        {sel?.kind === 'core' && <CorePanel mx={mx.data} bridges={bridges} guards={guards} onClose={() => setSel(null)} />}
        {gSel && (
          <div>
            <div className="pn-pano__ph"><EntityChip kind="gateway" id={gSel.gateway_id} name={gSel.name} trust={gSel.trust === 'trusted' ? 'trusted' : gSel.trust === 'observed' ? 'watched' : 'unknown'} />
              <button type="button" className="pn-x" onClick={() => setSel(null)} aria-label={t('ui.close')}>×</button></div>
            <div className="pn-pano__facts">
              <Fact v={short(gSel.total.packets)} label={t('pano.packets')} hint={t('pano.h.gw_packets', { h: hours })} />
              <Fact v={pct(gSel.uniqueness * 100)} label={t('pano.uniq')} hint={t('pano.h.uniq')} />
              <Fact v={pct(gSel.total.first_win_pct)} label={t('pano.first')} hint={t('pano.h.first')} />
            </div>
            <div className="pn-dim">{t('pano.zone')}: <b style={{ color: entityColor('zone', zog[gSel.gateway_id] ?? 'unknown') }}>{zoneName(zog[gSel.gateway_id] ?? 'unknown')}</b> · {t('pano.last')}: {ago(gSel.last_heard)}</div>
            <h4>{t('pano.through')}</h4>
            <div className="pn-chips">{Object.entries(gSel.cells).length ? Object.entries(gSel.cells).map(([bid, c]) => { const bb = mx.data?.bridges.find((x) => x.id === bid); return <EntityChip key={bid} kind="bridge" id={bid} name={bb?.name ?? bid} detail={`${num(c.packets)} ${t('pano.packets')}`} /> }) : <span className="pn-pill">{t('pano.direct')}</span>}</div>
            <NodeList L={(mon.data?.nodes ?? []).filter((n) => !n.g && nod.via.get(n.id)?.some((v) => v.gw === gSel.gateway_id)).map((n) => ({ n, v: nod.via.get(n.id)!.find((v) => v.gw === gSel.gateway_id)! }))} onPick={(id) => setSel({ kind: 'node', id })} />
            <div className="pn-btns">
              <button type="button" className="pn-btn pn-btn--accent" onClick={() => navigate(`/gateways/${encodeURIComponent(gSel.gateway_id)}`)}>{t('pano.open_profile')} →</button>
              <FilterButton context={{ gateway_id: gSel.gateway_id }} me={me} label={`⛔ ${t('pano.filter')}`} />
            </div>
          </div>
        )}
        {nSel && (
          <div>
            <div className="pn-pano__ph"><EntityChip kind="node" id={nSel.id} name={nSel.name} /><button type="button" className="pn-x" onClick={() => setSel(null)} aria-label={t('ui.close')}>×</button></div>
            <p>{t('pano.node_say', { p: num(nSel.n24), a: ago(nSel.last ?? null) })}</p>
            <h4>{t('pano.node_by', { n: (nod.via.get(nSel.id) ?? []).length })}</h4>
            <ul className="pn-pano__gl">{[...(nod.via.get(nSel.id) ?? [])].sort((a, b) => b.n - a.n).map((v) => <li key={v.gw} className="pn-nl"><i style={{ background: snrVar(snrTone(v.snr)) }} /><button type="button" className="b" onClick={() => { setCall(v.gw); setSel({ kind: 'gateway', id: v.gw }) }}>{pm.gateways.find((g) => g.gateway_id === v.gw)?.name ?? v.gw}</button><span>{num(v.n)}{v.snr != null ? ` · ${v.snr.toFixed(0)} dB` : ''}</span></li>)}</ul>
            <div className="pn-btns"><button type="button" className="pn-btn pn-btn--accent" onClick={() => navigate(`/nodes/${encodeURIComponent(nSel.id)}`)}>{t('pano.node_open')} →</button><button type="button" className="pn-btn" onClick={() => navigate(`/packets?node=${encodeURIComponent(nSel.id)}`)}>{t('nav.packets')} →</button></div>
          </div>)}
        {bSel && <BridgePanel b={bSel} g={guards[bSel.id]} gw={mx.data?.bridges.find((x) => x.id === bSel.id)?.gateways ?? 0} onClose={() => setSel(null)} />}
      </div>
      {!geo.rawN && mx.data && <div className="pn-pano__none">{t('pano.none')}</div>}
    </div>
    <div className="pn-legendrow"><strong>{t('pano.read')}</strong>
      <span><i className="k k-peak" />{t('pano.l_peak')}</span><span><i className="k k-tower" />{t('pano.l_tower')}</span><span><i className="k k-pulse" />{t('pano.l_pulse')}</span><span><i className="k k-block" />{t('pano.l_block')}</span><span><i className="k k-zone" />{t('pano.l_zone')}</span>
{nodesOn && <><span><i className="k k-node" />{t('pano.l_node')}</span><span><i className="k k-node k-node--r" />{t('pano.l_many')}</span></>}
      {geo.back.length > 0 && <span className="pn-sub">{t('pano.back', { n: geo.back.length, m: nod.far })}</span>}{at != null && nodesOn && <span className="pn-sub">{t('pano.nodes24')}</span>}</div>
    {externalAt === undefined && <TimeMachine liveN={mx.data?.totals.packets} hours={hours} series={tls} at={at} setAt={setAt} playing={playing} setPlaying={setPlaying} />}
    </div>
  )
}

/** SVG-обвивка за Tip (Tip иска HTML елемент → ползваме <g> чрез foreignObject-free трик: title) */
function TipG({ text, children }: { text: string; children: React.ReactElement }) {
  return <>{children}<title>{text}</title></>
}
void Tip

function NodeList({ L, onPick }: { L: { n: MonNode; v: { n: number; snr: number | null } }[]; onPick: (id: string) => void }) {
  if (!L.length) return null
  return <><h4>{t('pano.gw_nodes', { n: L.length })}</h4><ul className="pn-pano__gl pn-nls">{L.sort((a, b) => b.v.n - a.v.n).map(({ n, v }) => <li key={n.id} className="pn-nl"><i style={{ background: snrVar(snrTone(v.snr)) }} /><button type="button" className="b" onClick={() => onPick(n.id)}>{n.name}</button><span>{num(v.n)}</span></li>)}</ul></>
}

function CorePanel({ mx, bridges, guards, onClose }: { mx: any; bridges: Bridge[]; guards: Record<string, GuardsData | undefined>; onClose: () => void }) {
  let rec = 0, blk = 0
  bridges.forEach((b) => { const m = guards[b.id]?.totals.h24; rec += m?.received ?? 0; blk += m?.blocked ?? 0 })
  return (
    <div>
      <div className="pn-pano__ph"><strong>MeshGate</strong><button type="button" className="pn-x" onClick={onClose} aria-label={t('ui.close')}>×</button></div>
      <p className="pn-dim">{t('pano.core_sub')}</p>
      <div className="pn-pano__facts">
        <Fact v={short(mx?.totals.unique_pkts)} label={t('pano.unique')} hint={t('pano.h.unique')} />
        <Fact v={short(rec)} label={`${t('pano.recv')} 24${t('pano.h')}`} hint={t('pano.h.recv24')} />
        <Fact v={short(blk)} label={t('pano.blocked')} hint={t('pano.h.blocked24')} tone="danger" />
      </div>
      <div className="pn-btns"><button type="button" className="pn-btn pn-btn--accent" onClick={() => navigate('/zones')}>{t('nav.zones')} →</button><button type="button" className="pn-btn" onClick={() => navigate('/gateways')}>{t('nav.gateways')} →</button></div>
    </div>
  )
}

function BridgePanel({ b, g, gw, onClose }: { b: Bridge; g?: GuardsData; gw: number; onClose: () => void }) {
  const top = [...(g?.guards ?? [])].sort((x, y) => y.counters.m15.block - x.counters.m15.block).filter((x) => x.counters.m15.block > 0).slice(0, 3)
  return (
    <div>
      <div className="pn-pano__ph"><EntityChip kind="bridge" id={b.id} name={b.name} status={b.health === 'up' ? 'online' : b.health === 'down' ? 'offline' : 'unknown'} /><button type="button" className="pn-x" onClick={onClose} aria-label={t('ui.close')}>×</button></div>
      <div className="pn-pano__facts">
        <Fact v={short(g?.totals.m15.received)} label={`${t('pano.recv')} 15${t('pano.min')}`} hint={t('pano.h.recv15')} />
        <Fact v={short(g?.totals.m15.blocked)} label={t('pano.blocked')} hint={t('pano.h.blocked15')} tone={g?.totals.m15.blocked ? 'danger' : undefined} />
        <Fact v={gw} label={t('pano.gateways')} hint={t('pano.h.br_gws')} />
      </div>
      <h4>{t('pano.guards')}</h4>
      {top.length ? <ul className="pn-pano__gl">{top.map((x) => <li key={x.guard}><Glyph id={x.mode === 'enforce' ? 'guard_on' : 'guard_count'} /> {guardName(x.guard)} <b>{num(x.counters.m15.block)}</b></li>)}</ul> : <p className="pn-dim">{t('pano.quiet')}</p>}
      <div className="pn-btns"><button type="button" className="pn-btn pn-btn--accent" onClick={() => navigate(`/bridges/${b.id}`)}>{t('pano.open_bridge')} →</button></div>
    </div>
  )
}
