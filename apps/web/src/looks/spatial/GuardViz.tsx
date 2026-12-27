/* 15 защити на моста в три изгледа: метро линия (серпентина, изтънява след всеки пункт, „▶ Пусни пакет“ с истински примери),
 * плочки („Без нея: …“ винаги на видно) и таблица. Режимът се сменя с един клик (право „operate“). */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { EntityChip, Glyph, Tip, VizSwitch } from '../../components/kit'
import { FilterButton } from '../../components/FilterModal'
import { api } from '../../api'
import { useDo } from '../_shared/admin/common'
import { liveStore, useLive } from '../../core/live'
import { can } from '../../core/perms'
import type { Me } from '../../core/types'
import { fmtDateTime, t, useLang } from '../../i18n'
import type { BrNode, GStat, Mode, Sample } from './data'
import { Empty, lineColor, num, pct } from './kit'
import { motionOff, useWidth } from './useSize'
import { hhmmss } from '../_shared/fmt'

const MODE_GLYPH: Record<Mode, string> = { stop: 'guard_on', count: 'guard_count', off: 'guard_off' }
const MODE_VAR: Record<Mode, string> = { stop: 'var(--status-info)', count: 'var(--status-warning)', off: 'var(--text-muted)' }

/* ───────── режим с един клик ───────── */
function ModeSwitch({ me, bridgeId, s, onDone }: { me: Me; bridgeId: string; s: GStat; onDone: () => void }) {
  const run = useDo()
  const ok = can(me.perms, 'bridges', 'operate')
  const set = async (m: Mode) => {
    if (m === s.mode) return
    const body = m === 'off' ? { enabled: false } : { enabled: true, mode: m === 'stop' ? 'enforce' : 'monitor' }
    if (await run(() => api(`/v1/bridges/${encodeURIComponent(bridgeId)}/guards/${s.guard}`, { method: 'PATCH', body: JSON.stringify(body) }), t('sp.guard.saved'))) {
      void liveStore.refresh(`/v1/bridges/${encodeURIComponent(bridgeId)}/guards`); onDone()
    }
  }
  return (
    <div className="sp-seg" role="group" aria-label={t('sp.guard.mode')}>
      {(['stop', 'count', 'off'] as Mode[]).map((m) => (
        <Tip key={m} text={t(`sp.mode.${m}_hint`)}>
          <button type="button" disabled={!ok} className={s.mode === m ? 'on' : ''} aria-pressed={s.mode === m} onClick={() => void set(m)} style={s.mode === m ? { ['--c' as any]: MODE_VAR[m] } : undefined}>
            <Glyph id={MODE_GLYPH[m]} /> {t(`sp.mode.${m}`)}
          </button>
        </Tip>
      ))}
    </div>
  )
}

/* ───────── пример-пакети (истински, от API) ───────── */
export interface Example { id: string; stopIdx: number | null; label: string; sample: Sample | null; passed: boolean; reason: string; guard?: string }
function useExamples(b: BrNode): Example[] {
  useLang()
  const pk = useLive<{ id: string; ts: string; topic: string; packet_type: string; node?: string }[]>('/v1/packets?limit=5', { interval: 15_000 })
  return useMemo(() => {
    const out: Example[] = []
    const seen = new Set<string>()
    b.stats.forEach((s, i) => {
      for (const sm of s.samples) {
        const k = `${s.guard}|${sm.ts}|${sm.topic}`
        if (seen.has(k)) continue
        seen.add(k)
        if (out.filter((e) => e.guard === s.guard).length >= 2) continue
        const stop = sm.verdict === 'block' && s.mode === 'stop'
        out.push({ id: k, stopIdx: stop ? i : null, sample: sm, passed: !stop, guard: s.guard, reason: sm.reason,
          label: `${stop ? '✋' : '👁'} ${t(`noc.g.${s.guard}`)} · ${sm.from ?? '?'} → ${sm.gateway ?? '?'} · ${hhmmss(sm.ts)}` })
      }
    })
    out.sort((a, c) => (a.passed ? 1 : 0) - (c.passed ? 1 : 0))
    const p = pk.data?.[0]
    if (p) out.push({ id: `ok|${p.id}`, stopIdx: null, passed: true, sample: { ts: p.ts, topic: p.topic, from: p.node ?? null, gateway: null, reason: '', verdict: 'pass' }, reason: '',
      label: `✔ ${t('sp.run.passed_ex')} · ${p.packet_type} · ${hhmmss(p.ts)}` })
    return out
  }, [b.stats, pk.data])
}

/* ───────── серпентина ───────── */
const ROWH = 156, PAD = 98

function useRun(n: number, ex: Example | null) {
  const [f, setF] = useState<number | null>(null)
  const [state, setState] = useState<'idle' | 'run' | 'blocked' | 'arrived'>('idle')
  const raf = useRef(0)
  const stop = useCallback(() => { cancelAnimationFrame(raf.current) }, [])
  useEffect(() => stop, [stop])
  const start = useCallback(() => {
    if (!ex) return
    stop()
    const end = ex.stopIdx ?? n
    if (motionOff()) { setF(end); setState(ex.stopIdx != null ? 'blocked' : 'arrived'); return }
    setState('run'); setF(-1)
    let cur = -1, last = performance.now(), pauseUntil = 0
    const tick = (now: number) => {
      const dt = now - last; last = now
      if (now < pauseUntil) { raf.current = requestAnimationFrame(tick); return }
      const before = Math.floor(cur + 1e-6)
      cur += dt / 330
      if (cur >= end) { cur = end; setF(cur); setState(ex.stopIdx != null ? 'blocked' : 'arrived'); return }
      if (Math.floor(cur) > before && Math.floor(cur) >= 0) { cur = Math.floor(cur); pauseUntil = now + 150 }
      setF(cur)
      raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
  }, [ex, n, stop])
  const reset = useCallback(() => { stop(); setF(null); setState('idle') }, [stop])
  return { f, state, start, reset }
}

function GuardLine({ me, b, sel, setSel, onChanged }: { me: Me; b: BrNode; sel: string | null; setSel: (g: string | null) => void; onChanged: () => void }) {
  useLang()
  const [ref, W] = useWidth<HTMLDivElement>(560)
  const n = b.stats.length
  const exs = useExamples(b)
  const [exId, setExId] = useState<string | null>(null)
  const ex = exs.find((e) => e.id === exId) ?? exs[0] ?? null
  const run = useRun(n, ex)
  useEffect(() => { run.reset() }, [exId, b.key]) // eslint-disable-line react-hooks/exhaustive-deps
  const col = lineColor(b.key)
  const geo = useMemo(() => {
    const usable = Math.max(200, W - 2 * PAD)
    const per = Math.max(3, Math.min(n || 1, Math.floor(usable / 96) + 1))
    const rows = Math.ceil(n / per)
    const sp = per > 1 ? usable / (per - 1) : 0
    const pts = b.stats.map((_s, i) => { const r = Math.floor(i / per), c = i % per; const rev = r % 2 === 1; return { x: rev ? W - PAD - c * sp : PAD + c * sp, y: 62 + r * ROWH, r, rev } })
    return { per, rows, sp, pts, H: 62 + (rows - 1) * ROWH + 120 }
  }, [W, n, b.stats])
  if (!n) return <Empty>{t('sp.guard.none')}</Empty>
  const P = geo.pts
  const entry = { x: P[0].x - 64, y: P[0].y }
  const lastDir = P[n - 1].rev ? -1 : 1
  const exit = { x: P[n - 1].x + lastDir * 70, y: P[n - 1].y }
  // получка (позиция) за дробен индекс f ∈ [-1, n]
  const pos = (f: number) => {
    const all = [entry, ...P, exit]
    const k = Math.min(all.length - 2, Math.max(0, Math.floor(f + 1)))
    const u = Math.min(1, Math.max(0, f + 1 - k))
    const a = all[k], c = all[k + 1]
    if (Math.abs(a.y - c.y) < 1) return { x: a.x + (c.x - a.x) * u, y: a.y }
    const r = Math.abs(c.y - a.y) / 2, dir = (P[k - 1]?.rev ?? false) ? -1 : 1
    const ang = -Math.PI / 2 + u * Math.PI
    return { x: a.x + dir * r * Math.cos(ang), y: a.y + r + r * Math.sin(ang) }
  }
  const seg = (a: { x: number; y: number }, c: { x: number; y: number }, rev: boolean) => {
    if (Math.abs(a.y - c.y) < 1) return `M ${a.x} ${a.y} L ${c.x} ${c.y}`
    const r = Math.abs(c.y - a.y) / 2
    return `M ${a.x} ${a.y} A ${r} ${r} 0 0 ${rev ? 0 : 1} ${c.x} ${c.y}`
  }
  const B = 7
  const tp = f2pt(run.f, pos)
  const cur = sel ? b.stats.find((s) => s.guard === sel) : null
  const stopS = ex?.stopIdx != null ? b.stats[ex.stopIdx] : null
  return (
    <div className="sp-gline" ref={ref}>
      <div className="sp-run">
        <label className="sp-run__sel"><span>{t('sp.run.example')}</span>
          <select value={ex?.id ?? ''} onChange={(e) => setExId(e.target.value)} aria-label={t('sp.run.example')}>{exs.map((e) => <option key={e.id} value={e.id}>{e.label}</option>)}</select>
        </label>
        <button type="button" className="sp-btn sp-btn--go" disabled={!ex} onClick={run.start}>▶ {t('sp.run.go')}</button>
        {run.state !== 'idle' && <button type="button" className="sp-btn" onClick={run.reset}>✕ {t('sp.run.clear')}</button>}
        <Tip text={t('sp.run.hint')}><span className="sp-dim" tabIndex={0}><Glyph id="info" /> {t('sp.run.real')}</span></Tip>
        {!exs.length && <span className="sp-dim">{t('sp.run.none')}</span>}
      </div>
      <svg width={W} height={geo.H} viewBox={`0 0 ${W} ${geo.H}`} role="img" aria-label={t('sp.guard.line_aria')}>
        {/* линията — изтънява след всеки пункт */}
        <path d={`M ${entry.x} ${entry.y} L ${P[0].x} ${P[0].y}`} stroke={col} strokeWidth={B} strokeLinecap="round" fill="none" />
        {P.slice(0, -1).map((p, i) => <path key={i} d={seg(p, P[i + 1], p.rev)} stroke={col} strokeWidth={Math.max(2, B * b.stats[i].after)} fill="none" strokeLinecap="butt" opacity={0.95} />)}
        <path d={`M ${P[n - 1].x} ${P[n - 1].y} L ${exit.x} ${exit.y}`} stroke={col} strokeWidth={Math.max(2, B * b.stats[n - 1].after)} fill="none" />
        {/* начало и край */}
        <g><rect x={entry.x - 30} y={entry.y - 20} width={60} height={40} rx={10} className="sp-term" /><text x={entry.x} y={entry.y + 5} textAnchor="middle" className="sp-svg-s">{t('sp.run.in')}</text></g>
        <g><circle cx={exit.x} cy={exit.y} r={22} className="sp-term" style={{ stroke: 'var(--status-success)' }} /><text x={exit.x} y={exit.y + 5} textAnchor="middle" className="sp-svg-s">MG</text><text x={exit.x} y={exit.y + 44} textAnchor="middle" className="sp-svg-s">{t('sp.run.out')}</text></g>
        {/* пунктове */}
        {b.stats.map((s, i) => {
          const p = P[i]
          const sc = MODE_VAR[s.mode]
          const flash = run.f != null && Math.abs(run.f - i) < 0.35 && run.state === 'run'
          const isStop = run.state === 'blocked' && ex?.stopIdx === i
          const onSel = sel === s.guard
          const nm = t(`noc.g.${s.guard}`)
          const words = nm.length > 13 ? [nm.slice(0, nm.lastIndexOf(' ', 13) > 3 ? nm.lastIndexOf(' ', 13) : 13), nm.slice(nm.lastIndexOf(' ', 13) > 3 ? nm.lastIndexOf(' ', 13) + 1 : 13)] : [nm]
          return (
            <Tip key={s.guard} content={<><b>{i + 1}. {nm}</b><div><Glyph id={MODE_GLYPH[s.mode]} /> {t(`sp.mode.${s.mode}`)}</div><div>{num(s.block)} {t('sp.guard.stopped')} · {num(s.pass)} {t('sp.guard.passed')}</div><div className="kit-tip__detail">{t('sp.guard.without')}: {t(`noc.g.${s.guard}.without`)}</div></>}>
              <g className={`sp-cp${onSel ? ' on' : ''}${flash ? ' flash' : ''}${isStop ? ' stop' : ''}`} tabIndex={0} role="button" aria-label={nm} aria-pressed={onSel} style={{ cursor: 'pointer' }}
                 onClick={() => setSel(onSel ? null : s.guard)} onKeyDown={(e) => { if (e.key === 'Enter') setSel(onSel ? null : s.guard) }}>
                {s.spike && <rect x={p.x - 34} y={p.y - 30} width={68} height={150} rx={12} className="sp-spikebox" />}
                <circle cx={p.x} cy={p.y} r={20} className="sp-cpc" style={{ stroke: s.mode === 'off' ? 'var(--text-muted)' : col, strokeDasharray: s.mode === 'off' ? '3 3' : s.mode === 'count' ? '7 4' : undefined, strokeWidth: onSel ? 5 : 3.5 }} />
                <text x={p.x} y={p.y + 6} textAnchor="middle" className="sp-cpn">{i + 1}</text>
                <text x={p.x + 22} y={p.y - 14} className="sp-svg-m" fill={sc}>{s.mode === 'stop' ? '✋' : s.mode === 'count' ? '👁' : '⊘'}</text>
                {words.map((w, k) => <text key={k} x={p.x} y={p.y + 42 + k * 17} textAnchor="middle" className="sp-svg-s sp-cpl">{w}</text>)}
                <text x={p.x} y={p.y + 42 + words.length * 17 + 2} textAnchor="middle" className={`sp-svg-s sp-cpv${s.block > 0 ? ' hot' : ''}`}>{s.mode === 'count' ? `👁 ${num(s.would)}` : s.block > 0 ? `✋ ${num(s.block)}` : '—'}</text>
                {s.spike && <text x={p.x} y={p.y - 38} textAnchor="middle" className="sp-svg-s sp-spiket">{t('sp.guard.spike')}</text>}
              </g>
            </Tip>
          )
        })}
        {/* пакетът */}
        {tp && run.state !== 'idle' && (
          <g transform={`translate(${tp.x} ${tp.y})`} className={`sp-token ${run.state}`}>
            <circle r={13} /><text y={5} textAnchor="middle" className="sp-svg-s">{run.state === 'blocked' ? '✕' : run.state === 'arrived' ? '✔' : '✉'}</text>
          </g>
        )}
      </svg>
      {run.state === 'blocked' && stopS && ex && (
        <div className="sp-verdict sp-verdict--bad" role="status">
          <b>✋ {t('sp.run.stopped_at', { n: (ex.stopIdx ?? 0) + 1, g: t(`noc.g.${stopS.guard}`) })}</b>
          <p>{t('sp.guard.why')}: <span className="mono">{ex.reason || '—'}</span></p>
          <p className="sp-dim">{t('sp.guard.without')}: {t(`noc.g.${stopS.guard}.without`)}</p>
          {ex.sample && <p className="sp-dim mono">{ex.sample.topic} · {ex.sample.from ?? '?'} → {ex.sample.gateway ?? '?'} · {fmtDateTime(ex.sample.ts)}</p>}
        </div>
      )}
      {run.state === 'arrived' && ex && (
        <div className="sp-verdict sp-verdict--ok" role="status"><b>✔ {t('sp.run.arrived', { n })}</b>{ex.sample && <p className="sp-dim mono">{ex.sample.topic} · {fmtDateTime(ex.sample.ts)}</p>}{ex.guard && <p className="sp-dim">{t('sp.run.counted_only', { g: t(`noc.g.${ex.guard}`) })}</p>}</div>
      )}
      {cur && <GuardDetail me={me} b={b} s={cur} onChanged={onChanged} onClose={() => setSel(null)} />}
    </div>
  )
}
function f2pt(f: number | null, pos: (f: number) => { x: number; y: number }) { return f == null ? null : pos(f) }

/* ───────── детайл на защита ───────── */
export function GuardDetail({ me, b, s, onChanged, onClose }: { me: Me; b: BrNode; s: GStat; onChanged: () => void; onClose?: () => void }) {
  useLang()
  const i = b.stats.indexOf(s)
  return (
    <div className="sp-gdet">
      <div className="sp-gdet__h">
        <h3><span className="sp-badge" style={{ background: lineColor(b.key) }}>{i + 1}</span> {t(`noc.g.${s.guard}`)}</h3>
        <ModeSwitch me={me} bridgeId={b.key} s={s} onDone={onChanged} />
        {onClose && <button type="button" className="sp-btn" onClick={onClose}>✕</button>}
      </div>
      <p className="sp-without"><b>{t('sp.guard.without')}:</b> {t(`noc.g.${s.guard}.without`)}</p>
      <div className="sp-gdet__nums">
        <div><span>{t('sp.guard.reached')}</span><b>{num(s.reached)}</b></div>
        <div><span>{t('sp.guard.stopped')}</span><b className={s.block ? 'danger' : ''}>{num(s.block)}</b></div>
        <div><span>{t('sp.guard.would')}</span><b className={s.would ? 'warn' : ''}>{num(s.would)}</b></div>
        <div><span>{t('sp.guard.stop_rate')}</span><b>{s.reached ? pct(s.block / s.reached, 1) : '—'}</b></div>
        <div><span>{t('sp.guard.last')}</span><b>{s.last ? hhmmss(s.last) : '—'}</b></div>
      </div>
      {Object.keys(s.params).length > 0 && <p className="sp-dim mono">{Object.entries(s.params).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join('  ')}</p>}
      <h4>{t('sp.guard.samples')}</h4>
      {s.samples.length === 0 ? <p className="sp-dim">{t('sp.guard.no_samples')}</p> : (
        <ul className="sp-samples">{s.samples.slice(0, 5).map((m, k) => (
          <li key={k}><span className="mono">{hhmmss(m.ts)}</span> {m.from ? <EntityChip kind="node" id={m.from} /> : <b>?</b>} → {m.gateway ? <EntityChip kind="gateway" id={m.gateway} /> : '?'} <span className="sp-dim">· {m.reason}</span>{(m.from || m.gateway) && <> <FilterButton context={{ bridge_id: b.key, ...(m.from ? { from: m.from } : { gateway_id: m.gateway! }) }} me={me} label={`⛔ ${t('sp.filter')}`} small /></>}</li>
        ))}</ul>
      )}
    </div>
  )
}

/* ───────── плочки ───────── */
function GuardTiles({ me, b, sel, setSel, onChanged }: { me: Me; b: BrNode; sel: string | null; setSel: (g: string | null) => void; onChanged: () => void }) {
  useLang()
  if (!b.stats.length) return <Empty>{t('sp.guard.none')}</Empty>
  const cur = sel ? b.stats.find((s) => s.guard === sel) : null
  return (
    <>
      <div className="sp-gtiles">
        {b.stats.map((s, i) => (
          <article key={s.guard} className={`sp-gtile sp-gtile--${s.mode}${s.spike ? ' spike' : ''}${sel === s.guard ? ' on' : ''}`} style={{ ['--c' as any]: lineColor(b.key) }}>
            <header><span className="sp-badge" style={{ background: lineColor(b.key) }}>{i + 1}</span><b>{t(`noc.g.${s.guard}`)}</b>{s.spike && <em className="sp-spiket">{t('sp.guard.spike')}</em>}</header>
            <button type="button" className="sp-gtile__num" onClick={() => setSel(sel === s.guard ? null : s.guard)} aria-pressed={sel === s.guard}>
              <span className={s.block ? 'danger' : ''}>{s.mode === 'count' ? num(s.would) : num(s.block)}</span><small>{s.mode === 'count' ? t('sp.guard.would') : t('sp.guard.stopped')}</small>
            </button>
            <p className="sp-without"><b>{t('sp.guard.without')}:</b> {t(`noc.g.${s.guard}.without`)}</p>
            <ModeSwitch me={me} bridgeId={b.key} s={s} onDone={onChanged} />
          </article>
        ))}
      </div>
      {cur && <GuardDetail me={me} b={b} s={cur} onChanged={onChanged} onClose={() => setSel(null)} />}
    </>
  )
}

/* ───────── таблица ───────── */
function GuardTable({ me, b, sel, setSel, onChanged }: { me: Me; b: BrNode; sel: string | null; setSel: (g: string | null) => void; onChanged: () => void }) {
  useLang()
  if (!b.stats.length) return <Empty>{t('sp.guard.none')}</Empty>
  const cur = sel ? b.stats.find((s) => s.guard === sel) : null
  return (
    <>
      <div className="sp-scroll"><table className="sp-table">
        <thead><tr><th>#</th><th>{t('sp.guard.name')}</th><th>{t('sp.guard.mode')}</th><th className="r">{t('sp.guard.reached')}</th><th className="r">{t('sp.guard.stopped')}</th><th className="r">{t('sp.guard.would')}</th><th className="r">{t('sp.guard.stop_rate')}</th><th>{t('sp.guard.flow')}</th><th>{t('sp.guard.last')}</th></tr></thead>
        <tbody>{b.stats.map((s, i) => (
          <tr key={s.guard} className={sel === s.guard ? 'on' : ''} onClick={() => setSel(sel === s.guard ? null : s.guard)} tabIndex={0} onKeyDown={(e) => { if (e.key === 'Enter') setSel(sel === s.guard ? null : s.guard) }}>
            <td><span className="sp-badge" style={{ background: lineColor(b.key) }}>{i + 1}</span></td>
            <td><b>{t(`noc.g.${s.guard}`)}</b>{s.spike && <em className="sp-spiket"> {t('sp.guard.spike')}</em>}</td>
            <td onClick={(e) => e.stopPropagation()}><ModeSwitch me={me} bridgeId={b.key} s={s} onDone={onChanged} /></td>
            <td className="r">{num(s.reached)}</td><td className={`r${s.block ? ' danger' : ''}`}>{num(s.block)}</td><td className="r">{num(s.would)}</td>
            <td className="r">{s.reached ? pct(s.block / s.reached, 1) : '—'}</td>
            <td><span className="sp-flowbar"><i style={{ width: `${Math.round(s.after * 100)}%`, background: lineColor(b.key) }} /></span> {pct(s.after)}</td>
            <td>{s.last ? hhmmss(s.last) : '—'}</td>
          </tr>))}</tbody>
      </table></div>
      {cur && <GuardDetail me={me} b={b} s={cur} onChanged={onChanged} onClose={() => setSel(null)} />}
    </>
  )
}

export default function GuardViz({ me, b, initial }: { me: Me; b: BrNode; initial?: string | null }) {
  useLang()
  const [sel, setSel] = useState<string | null>(initial ?? null)
  useEffect(() => { if (initial) setSel(initial) }, [initial])
  const refresh = () => { void liveStore.refresh(`/v1/bridges/${encodeURIComponent(b.key)}/guards`) }
  return (
    <VizSwitch id="sp-guards" defaultView="line" views={[
      { id: 'line', label: t('sp.viz.line'), render: () => <GuardLine me={me} b={b} sel={sel} setSel={setSel} onChanged={refresh} /> },
      { id: 'tiles', label: t('sp.viz.tiles'), render: () => <GuardTiles me={me} b={b} sel={sel} setSel={setSel} onChanged={refresh} /> },
      { id: 'table', label: t('sp.viz.table'), render: () => <GuardTable me={me} b={b} sel={sel} setSel={setSel} onChanged={refresh} /> },
    ]} />
  )
}
