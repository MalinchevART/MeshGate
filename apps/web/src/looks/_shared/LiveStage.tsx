/* СЦЕНА — скеле на двата „уау“ хода (общо за всички облици, маршрут /stage):
 *  1) „Жива мрежа“: пакетите текат по линиите на мостовете, защитите ги „хапват“ (точката пада червена),
 *     пропуснатите стигат до MeshGate. Целият екран има състояние „спокойно / тревога“ и едно човешко изречение.
 *  2) „▶ Какво стана“: 20-секундно повторение на последното денонощие — потокът следва истинската история
 *     по часове (от /v1/timeline), с голям часовник и надписи какво се е случило.
 * Данните са истински (useLive); точките са извадка — скоростта и делът „спрени“ следват броячите. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { entityColorValue, tokenValue } from '../../core/colors'
import { useLive } from '../../core/live'
import { navigate, useRoute } from '../../core/router'
import { t, useLang } from '../../i18n'
import type { PageProps } from '../types'
import './stage.css'
import { hhmm } from './fmt'
import { usePageGuide } from './help'
import { guideSections } from './RouteGuide'

type Cell = { packets: number }
type MGw = { gateway_id: string; name: string; cells: Record<string, Cell>; total: Cell }
type MBr = { id: string; name: string; direct: boolean }
type Matrix = { bridges: MBr[]; gateways: MGw[] }
type Anom = { id: number; kind: string; explain: string; status: string; score: number; culprit: { id: string; name: string; type: string } | null; first_ts?: string; last_ts?: string }
type TL = { hours: string[]; guards: [string, number, string, number, number, number][]; air?: [number, number, number, number][]; air_mode?: string | null }
type Air = { sent: number; sim: number; rej: number; mode: string | null }

interface Lane { id: string; name: string; color: string; y: number; recv: number; rate: number; pBlock: number; gw: { name: string; x: number; w: number }[]; guards: { id: string; w: number }[]; share: number; direct: boolean }
// st: 0 към защитите · 1 спрян (пада) · 2 към ядрото/абонатите · 3 към ефира · 4 спрян на изхода към ефира (пада)
interface Dot { lane: number; x: number; y: number; v: number; dieAt: number; st: 0 | 1 | 2 | 3 | 4; vy: number; a: number; r: number; hol?: boolean; dieX?: number }

const REPLAY_MS = 20_000
const GUARDS = ['malformed', 'echo', 'own_gateway_echo', 'loop_via_mqtt', 'hop_sanity', 'stale', 'size_max', 'portnum', 'ok_to_mqtt', 'pki_private', 'channel', 'region', 'same_bridge_dup', 'cross_bridge_dup', 'sample', 'rate_node', 'rate_gateway', 'rate_bridge']
const X = { start: 0.03, gw0: 0.06, gw1: 0.40, g0: 0.48, g1: 0.72, core: 0.80, end: 0.99 }
// i18n-ignore: цифрови скали (млн./хил.) — по замисъл на български
const kfmt = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} млн.` : n >= 1e3 ? `${(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)} хил.` : String(Math.round(n))).replace('.', ',').replace(',$', '.').replace(/(млн|хил),/, '$1.')

export default function LiveStage(_p: PageProps) {
  useLang()
  // Е1 т.7 (Сцена): ?incident=<id> — повторение на ИЗБРАН инцидент (часът му е върхът); ?tv=1 — режим за телевизор
  const q = useRoute().query   // адресът: ?incident=, ?tv=1
  const incId = q?.get('incident') ?? null
  const tv = q?.get('tv') === '1'
  const guide = usePageGuide('stage', guideSections('stage'))     // „Как работи тази страница“ вътре в сцената
  const { data: inc } = useLive<Anom>(incId ? `/v1/analytics/anomalies/${encodeURIComponent(incId)}` : null, { interval: 0 })
  const { data: m } = useLive<Matrix>('/v1/gateways/matrix?hours=24', { interval: 20_000 })
  const { data: an } = useLive<{ anomalies: Anom[] }>('/v1/analytics/anomalies?limit=50', { interval: 12_000 })
  const { data: tl } = useLive<TL>('/v1/timeline?hours=24', { interval: 60_000 })
  const bridges = useMemo(() => (m?.bridges ?? []).filter((b) => (m?.gateways ?? []).some((g) => (g.cells[b.id]?.packets ?? 0) > 0)).slice(0, 6), [m])
  const [replay, setReplay] = useState<number | null>(null) // начало (performance.now) или null
  const [hour, setHour] = useState(-1)
  const cv = useRef<HTMLCanvasElement>(null)
  const model = useRef<{ lanes: Lane[]; alarm: boolean; replay: number | null; tl?: TL; air: Air }>({ lanes: [], alarm: false, replay: null, air: { sent: 0, sim: 0, rej: 0, mode: null } })

  /* — модел: линии, спирки, защити, скорости — */
  const lanes: Lane[] = useMemo(() => {
    if (!m) return []
    // 24-часови суми по мост и защита от историята (същият източник като повторението)
    const agg: Record<string, { recv: number; block: number; g: Record<string, number> }> = {}
    for (const [b, , g, pass, block] of tl?.guards ?? []) {
      const a = (agg[b] ??= { recv: 0, block: 0, g: {} })
      if (g === '_total') { a.recv += pass + block; a.block += block } else a.g[g] = (a.g[g] ?? 0) + block
    }
    const raw = bridges.map((b, i) => {
      const a = agg[b.id]
      const gws = m.gateways.filter((x) => (x.cells[b.id]?.packets ?? 0) > 0).sort((p, c) => c.cells[b.id].packets - p.cells[b.id].packets)
      const recv = a?.recv || gws.reduce((s, x) => s + x.cells[b.id].packets, 0)
      const top = gws.slice(0, 9)
      return { id: b.id, name: b.direct ? t('stage.direct') : b.name, direct: b.direct, color: b.direct ? tokenValue('--text-muted') : entityColorValue('bridge', b.id), y: (i + 1) / (bridges.length + 1), recv,
        pBlock: a && a.recv > 0 ? Math.min(0.97, a.block / a.recv) : 0, guards: b.direct ? [] : GUARDS.map((id) => ({ id, w: a?.g[id] ?? 0 })),
        gw: top.map((x, k) => ({ name: x.name, x: X.gw0 + ((k + 0.5) / Math.max(top.length, 1)) * (X.gw1 - X.gw0), w: x.cells[b.id].packets })) }
    })
    const sum = raw.reduce((s, l) => s + l.recv, 0) || 1
    const total = 8 + 34 * Math.tanh(sum / 86400 / 6) // видими точки/сек общо — следва реалното натоварване, но остава четимо
    return raw.map((l) => ({ ...l, share: l.recv / sum, rate: l.recv > 0 ? Math.max(0.35, (l.recv / sum) * total) : 0 }))
  }, [m, bridges, tl])

  // Е1 т.7: изходът към ефира за 24 ч (истинските бройки от журнала на изхода)
  const air: Air = useMemo(() => {
    const a = { sent: 0, sim: 0, rej: 0, mode: tl?.air_mode ?? null }
    for (const [, se, si, rj] of tl?.air ?? []) { a.sent += se; a.sim += si; a.rej += rj }
    return a
  }, [tl])

  const top = useMemo(() => (an?.anomalies ?? []).filter((a) => a.status === 'open').sort((a, b) => b.score - a.score)[0], [an])
  const alarm = !!top
  model.current = { lanes, alarm, replay, tl, air }

  /* — историята по часове за повторението — */
  const story = useMemo(() => {
    if (!tl) return null
    const n = tl.hours.length
    const tot = Array.from({ length: n }, () => ({ recv: 0, block: 0, byGuard: {} as Record<string, number>, byBridge: {} as Record<string, number> }))
    for (const [b, h, g, pass, block] of tl.guards) {
      if (h < 0 || h >= n) continue
      if (g === '_total') { tot[h].recv += pass + block; tot[h].block += block; tot[h].byBridge[b] = (tot[h].byBridge[b] ?? 0) + block }
      else tot[h].byGuard[g] = (tot[h].byGuard[g] ?? 0) + block
    }
    // избраният инцидент: върхът е часът, в който е започнал (ако е в прозореца от 24 ч)
    const incH = inc?.first_ts ? tl.hours.findIndex((h, i) => {
      const a = Date.parse(h), b = i + 1 < n ? Date.parse(tl.hours[i + 1]) : a + 3_600_000
      const f = Date.parse(inc.first_ts!)
      return f >= a && f < b
    }) : -1
    const peak = incH >= 0 ? incH : tot.reduce((bi, x, i) => (x.block > tot[bi].block ? i : bi), 0)
    const maxRecv = Math.max(1, ...tot.map((x) => x.recv))
    const topOf = (o: Record<string, number>) => Object.entries(o).sort((a, b) => b[1] - a[1])[0]?.[0]
    return { tot, peak, maxRecv, guard: topOf(tot[peak].byGuard), bridge: topOf(tot[peak].byBridge), inc: incH >= 0 }
  }, [tl, inc])
  // избран инцидент → повторението тръгва само веднъж, щом историята е готова
  const autoStarted = useRef(false)
  useEffect(() => {
    if (story?.inc && !autoStarted.current) { autoStarted.current = true; setHour(0); setReplay(performance.now()) }
  }, [story])
  // телевизор: повторението се пуска само на всеки 10 минути, когато е спокойно
  useEffect(() => {
    if (!tv) return
    const id = window.setInterval(() => { if (model.current.replay == null && story) { setHour(0); setReplay(performance.now()) } }, 600_000)
    return () => window.clearInterval(id)
  }, [tv, story])

  /* — рисуване — */
  useEffect(() => {
    const c = cv.current
    if (!c) return
    const ctx = c.getContext('2d')!
    let W = 0, H = 0, raf = 0, last = performance.now()
    const born = last
    let accAir = 0
    const dots: Dot[] = []
    const acc: number[] = []
    const flash: Record<string, number> = {}
    let corePulse = 0
    const resize = () => { const d = Math.min(2, window.devicePixelRatio || 1); W = c.clientWidth; H = c.clientHeight; c.width = W * d; c.height = H * d; ctx.setTransform(d, 0, 0, d, 0, 0) }
    resize(); window.addEventListener('resize', resize)
    const col = { text: tokenValue('--text-primary'), mut: tokenValue('--text-muted'), acc: tokenValue('--accent-primary'), bad: tokenValue('--status-danger'), ok: tokenValue('--status-success'), line: tokenValue('--border-default') }
    const pick = (ws: number[]) => { const s = ws.reduce((a, b) => a + b, 0); if (s <= 0) return -1; let r = Math.random() * s; for (let i = 0; i < ws.length; i++) { r -= ws[i]; if (r <= 0) return i } return ws.length - 1 }
    const reduce = document.documentElement.getAttribute('data-motion') !== 'full'

    const frame = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000); last = now
      const { lanes: L, alarm: al0, replay: rp, tl: T, air: A } = model.current
      const al = al0 && rp == null
      const top0 = H * 0.30, band = H * 0.62
      const ly = (l: Lane) => top0 + l.y * band
      const mid = top0 + band / 2
      const ss = (u: number) => u * u * (3 - 2 * u)
      /** y на линията в точка x: права до края на защитите, после се събира към ядрото */
      const yAt = (l: Lane, x: number) => { const a = X.g1 * W + 30, b = X.core * W; if (x <= a) return ly(l); const u = ss(Math.min(1, (x - a) / (b - a))); return ly(l) + (mid + (ly(l) - mid) * 0.42 - ly(l)) * u }
      const yOut = (x: number, up: boolean) => { const u = ss(Math.min(1, Math.max(0, (x - X.core * W) / ((X.end - X.core) * W)))); return mid + (up ? -1 : 1) * band * 0.2 * u }
      const grow = Math.min(1, (now - born) / 1200) // „мрежата се рисува“
      ctx.clearRect(0, 0, W, H)

      // коефициенти при повторение: скоростта и делът „спрени“ идват от избрания час
      let hIdx = -1, kRate: Record<string, number> = {}, kBlock: Record<string, number> = {}
      let airW = [A.sent, A.sim, A.rej], airK = 1
      if (rp != null && T) {
        const p = (now - rp) / REPLAY_MS
        hIdx = Math.min(T.hours.length - 1, Math.floor(p * T.hours.length))
        const per: Record<string, [number, number]> = {}
        let mx = 1
        for (const [b, h, g, pass, block] of T.guards) if (g === '_total') { if (h === hIdx) per[b] = [pass + block, block]; mx = Math.max(mx, pass + block) }
        for (const l of L) { const v = per[l.id]; kRate[l.id] = v ? 0.15 + 2.2 * (v[0] / mx) : l.direct ? 1 : 0.05; kBlock[l.id] = v && v[0] > 0 ? v[1] / v[0] : l.pBlock }
        const ah = (T.air ?? []).find((r) => r[0] === hIdx), amx = Math.max(1, ...(T.air ?? []).map((r) => r[1] + r[2] + r[3]))
        airW = ah ? [ah[1], ah[2], ah[3]] : [0, 0, 0]
        airK = ah ? 0.3 + 2.5 * ((ah[1] + ah[2] + ah[3]) / amx) : 0
      }

      // линии, спирки, пунктове
      ctx.lineCap = 'round'; ctx.textBaseline = 'middle'
      L.forEach((l, i) => {
        const y = ly(l), xe = X.start * W + (X.core - X.start) * W * grow
        // светене без shadowBlur (евтино и за слаби машини): широка прозрачна линия + плътна отгоре
        const lw = 4 + 9 * Math.sqrt(l.share)
        for (const [a, w] of [[0.16, lw + 14], [0.95, lw]] as const) {
          ctx.globalAlpha = a; ctx.strokeStyle = l.color; ctx.lineWidth = w
          ctx.beginPath(); ctx.moveTo(X.start * W, y); for (let x = X.g1 * W; x <= xe; x += 12) ctx.lineTo(x, yAt(l, x)); ctx.lineTo(xe, xe > X.g1 * W ? yAt(l, xe) : y); ctx.stroke()
        }
        ctx.globalAlpha = grow
        ctx.font = '700 19px Inter, system-ui, sans-serif'; ctx.fillStyle = l.color; ctx.textAlign = 'left'
        ctx.fillText(l.name, X.start * W, y - 22)
        ctx.font = '500 15px Inter, system-ui, sans-serif'
        let right = -1e9
        l.gw.forEach((g) => {
          ctx.fillStyle = tokenValue('--bg-canvas'); ctx.strokeStyle = l.color; ctx.lineWidth = 3
          ctx.beginPath(); ctx.arc(g.x * W, y, 6 + 5 * Math.sqrt(g.w / (l.gw[0]?.w || 1)), 0, 6.3); ctx.fill(); ctx.stroke()
          const nm = g.name.length > 24 ? g.name.slice(0, 23) + '…' : g.name, tw = ctx.measureText(nm).width
          if (g.x * W - tw / 2 > right + 14) { ctx.fillStyle = col.mut; ctx.textAlign = 'center'; ctx.fillText(nm, g.x * W, y + 28); right = g.x * W + tw / 2 }
        })
        l.guards.forEach((g, k) => {
          const x = (X.g0 + ((k + 0.5) / l.guards.length) * (X.g1 - X.g0)) * W, f = flash[`${i}:${k}`] ?? 0
          ctx.strokeStyle = f > 0.05 ? col.bad : col.text; ctx.globalAlpha = grow * (0.35 + 0.65 * Math.min(1, f + (g.w > 0 ? 0.25 : 0))); ctx.lineWidth = 3 + 3 * f
          ctx.beginPath(); ctx.moveTo(x, y - 11 - 6 * f); ctx.lineTo(x, y + 11 + 6 * f); ctx.stroke()
          if (f > 0) flash[`${i}:${k}`] = f * Math.pow(0.02, dt)
        })
        const tk = l.guards.reduce((b, g, k) => (g.w > (l.guards[b]?.w ?? 0) ? k : b), 0)
        if (l.guards[tk]?.w > 0) {
          ctx.globalAlpha = grow; ctx.fillStyle = col.bad; ctx.font = '700 15px Inter, system-ui, sans-serif'; ctx.textAlign = 'center'
          ctx.fillText(`✋ ${t(`noc.g.${l.guards[tk].id}` as never)} · ${kfmt(l.guards[tk].w)}`, (X.g0 + ((tk + 0.5) / l.guards.length) * (X.g1 - X.g0)) * W, y - 30)
        }
        ctx.globalAlpha = 1
      })

      // MeshGate — ядрото
      if (L.length) {
        const y0 = mid + (ly(L[0]) - mid) * 0.42 - 48, y1 = mid + (ly(L[L.length - 1]) - mid) * 0.42 + 48, x = X.core * W
        corePulse *= Math.pow(0.05, dt)
        ctx.globalAlpha = grow; ctx.fillStyle = al ? col.bad : col.acc; ctx.shadowColor = al ? col.bad : col.acc; ctx.shadowBlur = 18 + 40 * corePulse
        ctx.beginPath(); ctx.roundRect(x - 13, y0, 26, y1 - y0, 13); ctx.fill(); ctx.shadowBlur = 0
        ctx.save(); ctx.translate(x, (y0 + y1) / 2); ctx.rotate(-Math.PI / 2); ctx.fillStyle = tokenValue('--on-accent'); ctx.font = '800 16px Inter, system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.fillText('MeshGate', 0, 1); ctx.restore()
        ctx.fillStyle = col.mut; ctx.font = '700 15px Inter, system-ui, sans-serif'; ctx.textAlign = 'center'
        ctx.fillText(t('stage.guards').toUpperCase(), ((X.g0 + X.g1) / 2) * W, top0 - 6)
        const airN = A.sent + A.sim + A.rej
        const airCol = airN > 0 ? col.acc : col.mut
        for (const up of [true, false]) {
          ctx.strokeStyle = up ? col.ok : airCol; ctx.globalAlpha = grow * (up ? 0.55 : airN > 0 ? 0.5 : 0.3); ctx.lineWidth = up ? 5 : airN > 0 ? 4 : 3; ctx.setLineDash(up ? [] : [6, 8])
          ctx.beginPath(); for (let xx = x + 13; xx <= X.end * W; xx += 12) ctx.lineTo(xx, yOut(xx, up)); ctx.stroke(); ctx.setLineDash([])
          ctx.globalAlpha = grow; ctx.fillStyle = up ? col.ok : airCol; ctx.textAlign = 'right'; ctx.font = '700 16px Inter, system-ui, sans-serif'
          ctx.fillText(t(up ? 'stage.out.core' : 'stage.out.air'), X.end * W - 6, yOut(X.end * W, up) + (up ? -20 : 20))
          if (!up) {
            // колко е излязло за 24 ч (и дали е само проба) — под надписа на линията към ефира
            const sub = airN === 0 ? t('stage.air.none')
              : [t('stage.air.n', { n: kfmt(A.sent + A.sim) }), A.mode === 'simulate' ? t('stage.air.sim') : '', A.rej > 0 ? t('stage.air.rej', { n: kfmt(A.rej) }) : ''].filter(Boolean).join(' · ')
            ctx.font = '600 15px Inter, system-ui, sans-serif'; ctx.fillStyle = col.mut
            ctx.fillText(sub, X.end * W - 6, yOut(X.end * W, false) + 42)
          }
        }
        // „пазачът“ на изхода — черта на линията към ефира, светва червено при спрян
        const gxA = (X.core + (X.end - X.core) * 0.32) * W, fA = flash.air ?? 0
        ctx.strokeStyle = fA > 0.05 ? col.bad : airCol; ctx.globalAlpha = grow * (0.4 + 0.6 * Math.min(1, fA + (A.rej > 0 ? 0.3 : 0))); ctx.lineWidth = 3 + 3 * fA
        ctx.beginPath(); ctx.moveTo(gxA, yOut(gxA, false) - 11 - 6 * fA); ctx.lineTo(gxA, yOut(gxA, false) + 11 + 6 * fA); ctx.stroke()
        if (fA > 0) flash.air = fA * Math.pow(0.02, dt)
        ctx.globalAlpha = 1
      }

      // раждане на точки
      if (!reduce && grow >= 1) L.forEach((l, i) => {
        acc[i] = (acc[i] ?? 0) + l.rate * (kRate[l.id] ?? 1) * dt
        while (acc[i] >= 1 && dots.length < 900) {
          acc[i] -= 1
          const s = l.gw.length ? l.gw[Math.max(0, pick(l.gw.map((g) => g.w)))] : { x: X.gw0 }
          const pb = kBlock[l.id] ?? l.pBlock
          const gk = Math.random() < pb ? pick(l.guards.map((g) => g.w)) : -1
          dots.push({ lane: i, x: s.x * W, y: 0, v: W * (0.11 + Math.random() * 0.06), dieAt: gk, st: 0, vy: 0, a: 1, r: 3.2 + Math.random() * 1.6 })
        }
      })

      // раждане по линията към ефира: скоростта следва бройките от журнала на изхода (не измислени)
      if (!reduce && grow >= 1 && L.length) {
        const n = airW[0] + airW[1] + airW[2]
        const rate = n > 0 ? (0.25 + 1.6 * Math.tanh((A.sent + A.sim + A.rej) / 300)) * airK : 0
        accAir += rate * dt
        while (accAir >= 1 && dots.length < 900) {
          accAir -= 1
          const kind = pick(airW)
          if (kind < 0) break
          dots.push({ lane: -1, x: X.core * W + 14, y: 0, v: W * (0.07 + Math.random() * 0.04), dieAt: -1, st: 3, vy: 0, a: 1, r: 4 + Math.random() * 1.4,
            hol: kind === 1, dieX: kind === 2 ? (X.core + (X.end - X.core) * 0.32) * W : undefined })
        }
      }

      // движение
      for (let k = dots.length - 1; k >= 0; k--) {
        const d = dots[k], l = L[d.lane]
        if (d.st >= 3) {
          // към ефира: по долната линия; спреният пада червен при пазача на изхода
          if (d.st === 3) { d.x += d.v * dt; if (d.dieX != null && d.x >= d.dieX) { d.st = 4; d.vy = -50 - Math.random() * 40; flash.air = 1 } else if (d.x > X.end * W - 40) d.a -= dt * 4 }
          else { d.vy += 520 * dt; d.y += d.vy * dt; d.x += d.v * 0.25 * dt; d.a -= dt * 1.1 }
          if (d.a <= 0 || d.x > W) { dots.splice(k, 1); continue }
          const ya = yOut(d.x, false) + d.y
          ctx.globalAlpha = Math.max(0, d.a)
          if (d.st === 4) { ctx.fillStyle = col.bad; ctx.beginPath(); ctx.arc(d.x, ya, d.r, 0, 6.3); ctx.fill() }
          else if (d.hol) { ctx.strokeStyle = col.acc; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(d.x, ya, d.r, 0, 6.3); ctx.stroke() }
          else { ctx.fillStyle = col.acc; ctx.beginPath(); ctx.arc(d.x, ya, d.r, 0, 6.3); ctx.fill() }
          continue
        }
        if (!l) { dots.splice(k, 1); continue }
        const y = d.st === 2 ? yOut(d.x, true) : yAt(l, d.x)
        if (d.st === 0) {
          d.x += d.v * dt
          if (d.dieAt >= 0) { const gx = (X.g0 + ((d.dieAt + 0.5) / l.guards.length) * (X.g1 - X.g0)) * W; if (d.x >= gx) { d.st = 1; d.vy = -60 - Math.random() * 60; flash[`${d.lane}:${d.dieAt}`] = 1 } }
          else if (d.x >= X.core * W) { d.st = 2; corePulse = Math.min(1, corePulse + 0.12) }
        } else if (d.st === 1) { d.vy += 520 * dt; d.y += d.vy * dt; d.x += d.v * 0.25 * dt; d.a -= dt * 1.1 }
        else { d.x += d.v * 1.2 * dt; if (d.x > X.end * W - 40) d.a -= dt * 4 }
        if (d.a <= 0 || d.x > W) { dots.splice(k, 1); continue }
        ctx.globalAlpha = Math.max(0, d.a); ctx.fillStyle = d.st === 1 ? col.bad : d.st === 2 ? col.ok : col.text
        ctx.beginPath(); ctx.arc(d.x, y + d.y, d.r, 0, 6.3); ctx.fill()
      }
      ctx.globalAlpha = 1

      if (rp != null) { if (now - rp >= REPLAY_MS) { setReplay(null); setHour(-1) } else setHour((h) => (h === hIdx ? h : hIdx)) }
      raf = requestAnimationFrame(frame)
    }
    raf = requestAnimationFrame(frame)
    return () => { cancelAnimationFrame(raf); window.removeEventListener('resize', resize) }
  }, [])

  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.key === 'Escape') navigate(tv ? '/stage' : '/dashboard') }; window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) }, [tv])

  /* — думите върху сцената — */
  const sumRecv = lanes.reduce((s, l) => s + l.recv, 0), sumBlock = lanes.reduce((s, l) => s + l.recv * l.pBlock, 0)
  const who = top?.culprit?.name ?? ''
  const headline = !m ? t('stage.loading')
    : !top ? t('stage.calm')
    : top.kind === 'flood' ? t('sp2.att.flood', { n: who })
    : top.kind === 'noisy_node' ? t('sp2.att.noisy', { n: who })
    : top.kind === 'gateway_silent' ? t('sp2.att.silent', { n: who })
    : top.kind === 'spoof' ? t('sp2.att.spoof', { n: who })
    : top.kind === 'bridge_degraded' ? t('sp2.att.bridge', { n: bridges.find((b) => b.id === top.culprit?.id)?.name ?? who })
    : t('stage.attention', { n: who || '—' })
  const openTop = () => top && navigate(`/anomalies/${top.id}`)
  const hh = (i: number) => (tl && i >= 0 ? hhmm(tl.hours[i]) : '')
  const cap = replay != null && story && hour >= 0
    ? hour === story.peak && story.inc && inc ? t('stage.cap.inc', { what: inc.explain || inc.kind, n: kfmt(story.tot[hour].block) })
      : hour === story.peak ? t('stage.cap.peak', { n: kfmt(story.tot[hour].block), b: bridges.find((b) => b.id === story.bridge)?.name ?? '—', g: story.guard ? t(`noc.g.${story.guard}` as never) : '—' })
      : hour < story.peak ? t('stage.cap.before', { n: kfmt(story.tot[hour].recv), s: kfmt(story.tot[hour].block) })
      : t('stage.cap.after', { n: kfmt(story.tot[hour].recv), s: kfmt(story.tot[hour].block) })
    : ''

  return (
    <div className={`stage${alarm ? ' stage--alarm' : ''}${replay != null ? ' stage--replay' : ''}${tv ? ' stage--tv' : ''}`}
      onDoubleClick={() => { if (tv) void document.documentElement.requestFullscreen?.().catch(() => {}) }}>
      <canvas ref={cv} className="stage__cv" />
      <header className="stage__head">
        <div className="stage__say">
          <span className="stage__state">{replay != null ? t('stage.replaying') : alarm ? t('stage.state.alarm') : t('stage.state.calm')}</span>
          <h1>{replay != null ? hh(hour) : headline}</h1>
          <p>{replay != null ? cap : t('stage.sub', { g: m?.gateways.length ?? 0, l: lanes.length, n: kfmt(sumRecv), s: kfmt(sumBlock) })}</p>
          <div className="stage__acts">
            {!tv && guide.button}
            {replay == null && top && <button type="button" className="stage__btn stage__btn--main" onClick={openTop}>{t('stage.look')} →</button>}
            {replay == null
              ? <button type="button" className="stage__btn" disabled={!story} onClick={() => { setHour(0); setReplay(performance.now()) }}>▶ {t('stage.replay')}</button>
              : <button type="button" className="stage__btn" onClick={() => { setReplay(null); setHour(-1) }}>■ {t('stage.stop')}</button>}
          </div>
        </div>
        {!tv && <button type="button" className="stage__btn" onClick={() => navigate('/stage?tv=1')} title={t('stage.tv_h')}>📺 {t('stage.tv')}</button>}
        {!tv && <button type="button" className="stage__x" onClick={() => navigate('/dashboard')} title="Esc">✕</button>}
      </header>
      {!tv && guide.panel && <div className="stage__guide">{guide.panel}</div>}
      {replay != null && tl && <div className="stage__bar"><i style={{ width: `${((hour + 1) / tl.hours.length) * 100}%` }} />{story && <b style={{ left: `${((story.peak + 0.5) / tl.hours.length) * 100}%` }} />}</div>}
      <footer className="stage__foot">{t('stage.legend')}</footer>
    </div>
  )
}
