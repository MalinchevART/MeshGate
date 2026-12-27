/* Етап 8 — моделът на защитната стена като картина (обща за облиците NOC и Метро).
 * „Пръстени на доверието“: ядрото 0 в центъра, нивата 1–7 навън; всяка точка стои на своя
 * пръстен; до всеки пръстен — какво е минало / спряно / щеше да спре за избрания период.
 * „Потоци на каналите“: точки → канали → ядро; червена прекъсната линия = спрян канал от
 * точката, синя дъга = пренасочване канал → канал. Всичко води някъде с клик. */
import { useMemo, useState } from 'react'
import { Tip } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/go'
import { t, useLang } from '../../../i18n'
import { useWidth } from '../../spatial/useSize'
import './model.css'

type MLevel = { level: number; name: string; band: 'inside' | 'dmz' | 'outside'; mode: string; points: number
  pass: number; would_deny: number; deny: number; to: string }
type MPoint = { id: string; kind: 'gateway' | 'remote_bridge' | 'local_bridge'; ref_id: string; name: string; level: number
  phase: 'none' | 'listen' | 'list1' | 'list2'; profile: string; state: 'live' | 'idle' | 'silent' | 'unknown'; packets: number | null; to: string }
type MChannel = { channel: string; packets: number; list: 1 | 2 | null; points: { id: string; packets: number }[]; to: string }
type MStop = { id: string; name: string; mode: string; kind: 'core' | 'point'; point: string | null; channels: string[]; direction: string; scope: string; to: string }
type MRelay = { id: string; name: string; mode: string; src_channel: string; dst_channel: string; src: string | null; target: string | null; to: string }
export type ModelData = { h: number; levels: MLevel[]; points: MPoint[]; hidden_points: number; channels: MChannel[]; stops: MStop[]; relays: MRelay[] }

const BAND = { inside: 'var(--status-success)', dmz: 'var(--status-warning)', outside: 'var(--status-danger)' } as const
const STATE = { live: 'var(--status-success)', idle: 'var(--status-warning)', silent: 'var(--text-muted)', unknown: 'var(--status-info)' } as const
const PH = { listen: 'var(--status-warning)', list1: 'var(--status-info)', list2: 'transparent', none: 'transparent' } as const
const n0 = (v: number) => v.toLocaleString('bg-BG')
const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s)

function Rings({ d }: { d: ModelData }) {
  const [ref, W] = useWidth<HTMLDivElement>(360)
  const H = Math.min(Math.max(520, W * 0.62), 860)
  const cx = Math.min(W * 0.42, H / 2 + 40), cy = H / 2
  const rMax = Math.min(cx - 20, H / 2 - 24)
  const r0 = Math.max(46, rMax * 0.16)
  const step = (rMax - r0) / 7
  const rad = (lv: number) => r0 + step * (lv - 0.5)
  const byLv = useMemo(() => {
    const m: Record<number, MPoint[]> = {}
    for (const p of d.points) (m[p.level] ??= []).push(p)
    return m
  }, [d.points])
  const maxPk = Math.max(1, ...d.points.map((p) => p.packets ?? 0))
  const sector = { gateway: [110, 330], remote_bridge: [-30, 30], local_bridge: [40, 100] } as const   // градуси, 0 = надясно, 90 = долу
  const legX = Math.min(W - 20, cx + rMax + 30)
  return (
    <div ref={ref} className="mv-wrap">
      {W > 0 && (
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t('mv.rings.aria')}>
          {[7, 6, 5, 4, 3, 2, 1].map((lv) => {
            const L = d.levels.find((x) => x.level === lv)
            const c = BAND[L?.band ?? 'outside']
            return (
              <g key={lv} className="mv-ring" onClick={() => navigate(L?.to ?? `/points?level=${lv}`)} role="button" tabIndex={0}
                aria-label={t('mv.rings.ring', { l: lv })}>
                <circle cx={cx} cy={cy} r={r0 + step * lv} fill={c} fillOpacity={0.05 + (7 - lv) * 0.012} stroke={c} strokeOpacity={0.5} strokeWidth={1.5} />
              </g>)
          })}
          <circle cx={cx} cy={cy} r={r0} fill="var(--accent-primary)" fillOpacity={0.18} stroke="var(--accent-primary)" strokeWidth={2} />
          <text x={cx} y={cy - 4} textAnchor="middle" className="mv-t mv-t--core">0</text>
          <text x={cx} y={cy + 20} textAnchor="middle" className="mv-t">MeshGate</text>
          {[1, 2, 3, 4, 5, 6, 7].map((lv) => {
            const ps = byLv[lv] ?? []
            return ps.map((p, i) => {
              const [a0, a1] = sector[p.kind] ?? [0, 360]
              const same = ps.filter((x) => x.kind === p.kind)
              const k = same.indexOf(p)
              const ang = ((a0 + ((k + 0.5) / Math.max(1, same.length)) * (a1 - a0)) * Math.PI) / 180
              const jitter = (i % 3 - 1) * step * 0.22
              const x = cx + (rad(lv) + jitter) * Math.cos(ang), y = cy + (rad(lv) + jitter) * Math.sin(ang)
              const size = 4 + Math.min(8, Math.log10(1 + (p.packets ?? 0)) / Math.log10(1 + maxPk) * 8)
              return (
                <Tip key={p.id} content={<><b>{p.name}</b><div>{t(`mv.kind.${p.kind}`)} · {t('mv.level', { l: p.level })}</div>
                  {p.phase !== 'none' && <div>{t('mv.phase')}: {t(`ln.ph.${p.phase}`)}</div>}
                  {p.packets != null && <div>{t('mv.packets', { n: n0(p.packets), h: d.h })}</div>}
                  <div className="kit-tip__detail">{t('mv.click_point')}</div></>}>
                  <g className="mv-pt" onClick={(e) => { e.stopPropagation(); navigate(p.to) }} role="button" tabIndex={0} aria-label={p.name}>
                    {p.phase === 'listen' || p.phase === 'list1' ? <circle cx={x} cy={y} r={size + 4} fill="none" stroke={PH[p.phase]} strokeWidth={2.5} strokeDasharray="3 3" /> : null}
                    <circle cx={x} cy={y} r={size} fill={STATE[p.state]} stroke="var(--surface-1, #111)" strokeWidth={1.5} />
                    {p.kind !== 'gateway' && <text x={x + size + 4} y={y + 5} className="mv-t mv-t--sm">{clip(p.name, 18)}</text>}
                  </g>
                </Tip>)
            })
          })}
          {d.levels.map((L, i) => {
            const y = 34 + i * ((H - 60) / 7)
            const tot = L.pass + L.deny + L.would_deny
            return (
              <g key={L.level} className="mv-leg" onClick={() => navigate(L.to)} role="button" tabIndex={0}>
                <line x1={cx + r0 + step * (L.level - 0.5)} y1={cy} x2={legX - 10} y2={y + 6} stroke={BAND[L.band]} strokeOpacity={0.35} />
                <text x={legX} y={y} className="mv-t mv-t--lv" fill={BAND[L.band]}>{L.level} · {L.name}</text>
                <text x={legX} y={y + 22} className="mv-t mv-t--sm">
                  {t('mv.rings.pts', { n: L.points })} · {tot === 0 ? t('mv.rings.no_rules') : (
                    <>
                      <tspan fill="var(--status-success)">✓ {n0(L.pass)}</tspan>
                      {L.deny > 0 && <tspan fill="var(--status-danger)">  ✋ {n0(L.deny)}</tspan>}
                      {L.would_deny > 0 && <tspan fill="var(--status-warning)">  ◔ {n0(L.would_deny)}</tspan>}
                    </>)}
                </text>
              </g>)
          })}
        </svg>
      )}
      <div className="mv-legend">
        <span><i style={{ background: STATE.live }} />{t('mv.st.live')}</span>
        <span><i style={{ background: STATE.idle }} />{t('mv.st.idle')}</span>
        <span><i style={{ background: STATE.silent }} />{t('mv.st.silent')}</span>
        <span><i className="mv-dash" style={{ borderColor: PH.listen }} />{t('ln.ph.listen')}</span>
        <span><i className="mv-dash" style={{ borderColor: PH.list1 }} />{t('ln.ph.list1')}</span>
        <span>✓ {t('mv.leg.pass')} · <b style={{ color: 'var(--status-danger)' }}>✋</b> {t('mv.leg.deny')} · <b style={{ color: 'var(--status-warning)' }}>◔</b> {t('mv.leg.would')}</span>
        {d.hidden_points > 0 && <span className="mv-dim">{t('mv.hidden', { n: d.hidden_points })}</span>}
      </div>
    </div>
  )
}

function Flows({ d }: { d: ModelData }) {
  const [ref, W] = useWidth<HTMLDivElement>(360)
  const pmap = useMemo(() => Object.fromEntries(d.points.map((p) => [p.id, p])), [d.points])
  // лявата колона: точките, които носят най-шумните канали (до 14)
  const left = useMemo(() => {
    const s: Record<string, number> = {}
    for (const c of d.channels) for (const p of c.points) s[p.id] = (s[p.id] ?? 0) + p.packets
    return Object.entries(s).sort((a, b) => b[1] - a[1]).slice(0, 14).map(([id]) => id).filter((id) => pmap[id])
  }, [d.channels, pmap])
  const chs = d.channels
  const rowH = 44
  const H = Math.max(420, 70 + Math.max(left.length, chs.length, 3) * rowH)
  const xL = 16, wL = Math.min(260, W * 0.24), xC = W * 0.42, wC = Math.min(220, W * 0.2), xK = W - Math.min(240, W * 0.2) - 16, wK = Math.min(240, W * 0.2)
  const yL = (i: number) => 40 + i * ((H - 80) / Math.max(1, left.length - 1 || 1))
  const yC = (i: number) => 40 + i * ((H - 80) / Math.max(1, chs.length - 1 || 1))
  const yCore = H * 0.32
  const yR = (i: number) => H * 0.56 + i * rowH
  const maxE = Math.max(1, ...chs.flatMap((c) => c.points.map((p) => p.packets)))
  const maxC = Math.max(1, ...chs.map((c) => c.packets))
  const stopOf = (pid: string, ch: string) => d.stops.find((s) => s.point === pid && s.channels.includes(ch) && s.direction !== 'out')
  const [sel, setSel] = useState<string | null>(null)
  const listColor = (l: 1 | 2 | null) => (l === 1 ? 'var(--status-success)' : l === 2 ? 'var(--status-info)' : 'var(--status-danger)')
  if (chs.length === 0) return <div className="mv-empty">{t('mv.flows.none')}</div>
  return (
    <div ref={ref} className="mv-wrap">
      {W > 0 && (
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t('mv.flows.aria')}>
          {chs.map((c, ci) => c.points.filter((p) => left.includes(p.id)).map((p) => {
            const li = left.indexOf(p.id)
            const a = { x: xL + wL, y: yL(li) }, b = { x: xC, y: yC(ci) }
            const st = stopOf(p.id, c.channel)
            const part = !!st && st.scope !== 'all'          // спира само към мост/ефир — каналът влиза в ядрото
            const sc = part ? 'var(--status-warning)' : 'var(--status-danger)'
            const key = `${p.id}|${c.channel}`
            const w = 1.5 + (p.packets / maxE) * 12
            const mx = (a.x + b.x) / 2
            return (
              <Tip key={key} content={<><b>{pmap[p.id]?.name} → {c.channel}</b><div>{t('mv.packets', { n: n0(p.packets), h: d.h })}</div>
                {st && <div style={{ color: sc }}>✋ {st.name} · {t(st.mode === 'enforce' ? 'mv.stop.enf' : 'mv.stop.watch')}{part ? ` · ${t('mv.stop.part', { to: st.scope })}` : ''}</div>}
                <div className="kit-tip__detail">{t(st ? 'mv.click_stop' : 'mv.click_point')}</div></>}>
                <path d={`M ${a.x} ${a.y} C ${mx} ${a.y}, ${mx} ${b.y}, ${b.x} ${b.y}`} fill="none" role="button" tabIndex={0}
                  className="mv-edge" stroke={st ? sc : listColor(c.list)} strokeWidth={st ? Math.max(3, w) : w}
                  strokeDasharray={st ? (part ? '3 6' : '9 7') : undefined} opacity={sel && sel !== c.channel && sel !== p.id ? 0.15 : 0.7}
                  onClick={() => navigate(st ? st.to : pmap[p.id]?.to ?? '/points')} />
              </Tip>)
          }))}
          {chs.map((c, ci) => {
            const a = { x: xC + wC, y: yC(ci) }, b = { x: xK, y: yCore }
            const mx = (a.x + b.x) / 2
            return <path key={`k${c.channel}`} d={`M ${a.x} ${a.y} C ${mx} ${a.y}, ${mx} ${b.y}, ${b.x} ${b.y}`} fill="none"
              stroke={listColor(c.list)} strokeWidth={1.5 + (c.packets / maxC) * 14} opacity={sel && sel !== c.channel ? 0.12 : 0.45} />
          })}
          <defs><marker id="mv-arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="var(--status-info)" /></marker></defs>
          {left.map((id, i) => {
            const p = pmap[id]
            return (
              <g key={id} className="mv-node" onClick={() => navigate(p.to)} onMouseEnter={() => setSel(id)} onMouseLeave={() => setSel(null)} role="button" tabIndex={0}>
                <rect x={xL} y={yL(i) - 17} width={wL} height={34} rx={8} fill="var(--surface-2, #222)" stroke={STATE[p.state]} strokeWidth={2} />
                <text x={xL + 12} y={yL(i) + 6} className="mv-t">{clip(p.name, Math.floor(wL / 10))}</text>
                <text x={xL + wL - 10} y={yL(i) + 6} textAnchor="end" className="mv-t mv-t--sm">{p.level}</text>
              </g>)
          })}
          {chs.map((c, i) => (
            <Tip key={c.channel} content={<><b>{c.channel}</b><div>{c.list ? t('mv.list', { l: c.list }) : t('mv.unknown_ch')}</div><div>{t('mv.packets', { n: n0(c.packets), h: d.h })}</div><div className="kit-tip__detail">{t('mv.click_channel')}</div></>}>
              <g className="mv-node" onClick={() => navigate(c.to)} onMouseEnter={() => setSel(c.channel)} onMouseLeave={() => setSel(null)} role="button" tabIndex={0}>
                <rect x={xC} y={yC(i) - 17} width={wC} height={34} rx={17} fill="var(--surface-2, #222)" stroke={listColor(c.list)} strokeWidth={2.5} />
                <text x={xC + 14} y={yC(i) + 6} className="mv-t">{clip(c.channel, Math.floor(wC / 10) - 2)}</text>
                <text x={xC + wC - 12} y={yC(i) + 6} textAnchor="end" className="mv-t mv-t--sm">{c.list ?? '?'}</text>
              </g>
            </Tip>))}
          <g className="mv-node" onClick={() => navigate('/points')} role="button" tabIndex={0}>
            <rect x={xK} y={yCore - 40} width={wK} height={80} rx={14} fill="var(--accent-primary)" fillOpacity={0.18} stroke="var(--accent-primary)" strokeWidth={2.5} />
            <text x={xK + wK / 2} y={yCore + 7} textAnchor="middle" className="mv-t mv-t--core">{t('mv.core')}</text>
          </g>
        </svg>
      )}
      <div className="mv-legend">
        <span><i style={{ background: 'var(--status-success)' }} />{t('mv.leg.l1')}</span>
        <span><i style={{ background: 'var(--status-info)' }} />{t('mv.leg.l2')}</span>
        <span><i style={{ background: 'var(--status-danger)' }} />{t('mv.leg.unk')}</span>
        <span><i className="mv-dash" style={{ borderColor: 'var(--status-danger)' }} />{t('mv.leg.stop')}</span>
        <span><i className="mv-dash" style={{ borderColor: 'var(--status-warning)', borderTopStyle: 'dotted' }} />{t('mv.leg.stop_part')}</span>
      </div>
    </div>
  )
}

/** Цялата карта: превключвател „Пръстени · Потоци“ и период. Обвивката (Card/SpPanel) идва от облика. */
export function ModelView() {
  useLang()
  const [view, setView] = useState<'rings' | 'flows'>(() => (location.hash === '#flows' ? 'flows' : 'rings'))
  const [h, setH] = useState(24)
  const q = useLive<ModelData>(`/v1/model?h=${h}`, { interval: 30_000 })
  return (
    <div className="mv">
      <div className="mv-bar">
        <div className="mv-seg" role="group" aria-label={t('mv.view')}>
          <button type="button" className={view === 'rings' ? 'on' : ''} onClick={() => setView('rings')}>{t('mv.rings.title')}</button>
          <button type="button" className={view === 'flows' ? 'on' : ''} onClick={() => setView('flows')}>{t('mv.flows.title')}</button>
        </div>
        <div className="mv-seg" role="group" aria-label={t('mv.period')}>
          {[1, 24, 168].map((x) => <button key={x} type="button" className={h === x ? 'on' : ''} onClick={() => setH(x)}>{t(`mv.h${x}`)}</button>)}
        </div>
        <span className="mv-dim">{t(view === 'rings' ? 'mv.rings.sub' : 'mv.flows.sub')}</span>
      </div>
      {q.error && !q.data && <div className="mv-empty">{q.error.message}</div>}
      {!q.data && !q.error && <div className="mv-empty">…</div>}
      {q.data && (view === 'rings' ? <Rings d={q.data} /> : <Flows d={q.data} />)}
    </div>
  )
}
