/* Филтри: кой шуми (предложения, най-шумният отгоре), един строител за всичко и „Пробвай пакет“. */
import { useEffect, useState } from 'react'
import type { ComponentType, ReactNode } from 'react'
import { api } from '../../../api'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link, flashWhenReady, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import { portName } from '../../noc/pages/Gateways'
import type { PageProps } from '../../types'
import { useConfirm, useDo } from '../admin/common'
import { HelpQ } from '../help'
import { NodeIn, useNodeNames } from './NodeIn'
import { n0 } from './parts'

type NKind = 'node' | 'gateway' | 'bridge'
type Noise = { items: { kind: NKind; id: string; name: string; n: number; hour?: number; norm: number; times: number; channel?: string | null; port?: number | null; filter: { id: string; mode: string } | null }[]
  muted: { kind: NKind; id: string; name: string; until: string | null }[]; rule: { times: number } }
const PORTS = [1, 3, 4, 5, 67, 70, 71]
const urlOf = (k: NKind, id: string) => `/${k === 'node' ? 'nodes' : k === 'gateway' ? 'gateways' : 'bridges'}/${encodeURIComponent(id)}`
const changed = () => window.dispatchEvent(new Event('mg-filters-changed'))

export type NoiseDraw = ComponentType<{ L: Noise['items']; top: number; who: (i: number) => ReactNode; acts: (i: number) => ReactNode }>
export function NoisePanel({ me, onDone, Draw }: { me: PageProps['me']; onDone: () => void; Draw?: NoiseDraw }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const q = useLive<Noise>('/v1/net/noise', { interval: 60_000 })
  const adm = can(me.perms, 'filters', 'configure'), op = can(me.perms, 'filters', 'operate')
  const [k, setK] = useState<NKind | 'all'>('all'), [all, setAll] = useState(false)
  const L = (q.data?.items ?? []).filter((x) => k === 'all' || x.kind === k).sort((a, b) => b.n - a.n)
  const top = Math.max(1, ...L.map((x) => x.n))
  const act = async (x: { kind: NKind; id: string; name: string }, action: string, msg: string, extra: object = {}) => { if (await run(() => api('/v1/net/noise', { method: 'POST', body: JSON.stringify({ kind: x.kind, id: x.id, action, ...extra }) }), msg)) { void q.refresh(); onDone(); changed() } }
  const stop = async (x: Noise['items'][number]) => { if (await ask(t(`nt.ns.stop_ask.${x.kind}`, { n: x.name, c: n0(x.n) }))) await act(x, 'stop', t('nt.ns.stopped', { n: x.name })) }
  const acts = (x: Noise['items'][number]) => <>{x.filter ? <Link to={`/filters?id=${x.filter.id}`} className={`nt-tag nt-tag--${x.filter.mode === 'enforce' ? 'stop' : 'watch'}`}>{t(x.filter.mode === 'enforce' ? 'nt.ns.is_stop' : 'nt.ns.is_watch')}</Link> : op && <span className="nt-row" style={{ justifyContent: 'flex-end' }}>
              {adm ? <button type="button" className="nt-btn nt-btn--stop" onClick={() => void stop(x)}>{t('nt.ns.stop')}</button> : <button type="button" className="nt-btn" onClick={() => void act(x, 'watch', t('ui.saved'))}>{t('fm.count_only')}</button>}
              <button type="button" className="nt-btn" title={t('nt.ns.leave_h')} onClick={() => void act(x, 'leave', t('nt.ns.left', { n: x.name }))}>{t('nt.ns.leave')}</button>
              <button type="button" className="nt-btn" onClick={() => void act(x, 'never', t('nt.ns.nevered', { n: x.name }))}>{t('nt.ns.never')}</button></span>}</>
  const V = all ? L : L.slice(0, 10)
  if (!q.data) return <div className="nt-empty">{q.error ? q.error.message : t('noc.loading')}</div>
  return (
    <div className="nt">
      <div className="nt-row" role="group">{(['all', 'node', 'gateway', 'bridge'] as const).map((x) => <button key={x} type="button" className={`nt-btn${k === x ? ' on' : ''}`} aria-pressed={k === x} onClick={() => setK(x)}>{t(`nt.ns.k.${x}`)} · {x === 'all' ? q.data!.items.length : q.data!.items.filter((y) => y.kind === x).length}</button>)}</div>
      {!L.length ? <div className="nt-empty">{t('nt.ns.none')}</div> : Draw ? <Draw L={V} top={top} acts={(i) => acts(V[i])} who={(i) => <><span className="nt-dim">{t(`nt.ns.one.${V[i].kind}`)}</span> <Link to={urlOf(V[i].kind, V[i].id)}><b>{V[i].name}</b></Link><br /><span className="nt-dim">{V[i].port != null ? portName(V[i].port!) : ''}{V[i].channel ? ` · #${V[i].channel}` : ''}</span></>} /> : (
        <div className="nt-scroll"><table className="nt-table"><thead><tr><th>{t('nt.ns.who')}</th><th>{t('nt.ns.what')}</th><th className="r">{t('nt.ns.day')}<HelpQ text={t('nt.ns.day_h')} /></th><th style={{ width: '18%' }} /><th className="r">{t('nt.ns.norm')}<HelpQ text={t('nt.ns.norm_h', { t: q.data.rule.times })} /></th><th /></tr></thead>
          <tbody>{V.map((x) => <tr key={x.kind + x.id}>
            <td><span className="nt-dim">{t(`nt.ns.one.${x.kind}`)}</span> <Link to={urlOf(x.kind, x.id)}><b>{x.name}</b></Link></td><td>{x.port != null ? portName(x.port) : '—'}{x.channel ? <span className="nt-dim"> · #{x.channel}</span> : null}</td>
            <td className="r"><b>{n0(x.n)}</b></td><td><div className="nt-bar"><i style={{ width: `${(x.n / top) * 100}%` }} /></div></td><td className="r">{t('nt.ns.times', { x: x.times, n: x.norm })}</td>
            <td className="r">{acts(x)}</td></tr>)}</tbody></table></div>)}
      {!all && L.length > 10 && <div><button type="button" className="nt-btn" onClick={() => setAll(true)}>{t('nt.gw.more', { n: L.length - 10 })}</button></div>}
      {q.data.muted.length > 0 && <details><summary>{t('nt.ns.muted', { n: q.data.muted.length })}</summary><div className="nt-row">{q.data.muted.map((m) => <span key={m.kind + m.id} className="nt-tag">{m.name} {op && <button type="button" className="nt-btn" onClick={() => void act(m, 'ask', t('ui.saved'))}>{t('nt.ns.ask')}</button>}</span>)}</div></details>}
      <p className="nt-dim">{t('nt.ns.limit')}</p>{dialog}
    </div>)
}

type Src = 'node' | 'gateway' | 'bridge' | 'any'
type Pv = { would_stop_1h: number; would_stop_24h: number; unique_loss_24h: number; nodes: number; gateways: unknown[] }
const useSides = () => {
  const br = useLive<{ id: string; name: string }[]>('/v1/bridges', { interval: 60_000 })
  const ch = useLive<{ channel: string; list: number | null }[]>('/v1/net/channels', { interval: 120_000 })
  return { bridges: br.data ?? [], channels: (ch.data ?? []).map((c) => c.channel) }
}

/** Откъде → канал → вид → посока → действие → колко време → „Какво ще стане“. */
export function FilterBuilder({ me, onDone }: { me: PageProps['me']; onDone: () => void }) {
  useLang()
  const run = useDo()
  const names = useNodeNames(), S = useSides()
  const [src, setSrc] = useState<Src>('node'), [id, setId] = useState('')
  const [ch, setCh] = useState(''), [port, setPort] = useState(''), [out, setOut] = useState('')
  const [act, setAct] = useState<'deny' | 'allow' | 'rate'>('deny'), [pm, setPm] = useState(10), [ttl, setTtl] = useState('0')
  const [pv, setPv] = useState<Pv | null>(null)
  const rq = useRoute().query, qs = rq.get('src'), qc = rq.get('ch')
  useEffect(() => { if (qs) { setSrc(qs.startsWith('!') ? 'gateway' : 'bridge'); setId(qs) } if (qc) setCh(qc); if (qs || qc) flashWhenReady('build') }, [qs, qc])
  const adm = can(me.perms, 'filters', 'configure')
  const match: Record<string, unknown> = { ...(src === 'node' && id ? { from_nodes: [id] } : {}), ...(src === 'gateway' && id ? { gateway_ids: [id] } : {}), ...(src === 'bridge' && id ? { bridge_ids: [id] } : {}), ...(ch ? { channels: [ch] } : {}), ...(port ? { portnums: [Number(port)] } : {}) }
  const has = Object.keys(match).length > 0, key = JSON.stringify([match, act])
  const stage = out ? 'egress' : src === 'bridge' && id ? 'edge' : 'core'
  const who = id ? (src === 'bridge' ? S.bridges.find((b) => b.id === id)?.name ?? '' : names(id)) : ''
  const word = t(`nt.fb.${act}`)
  const name = `${word}: ${[who, ch && `#${ch}`, port && portName(Number(port)), out && `→ ${out === 'air' ? t('nt.fb.air') : S.bridges.find((b) => `bridge:${b.id}` === out)?.name ?? ''}`].filter(Boolean).join(' · ')}`.slice(0, 96)
  const body = () => JSON.stringify({ name, stage, action: act, priority: act === 'allow' ? 90 : 100, match: { ...match, ...(out ? { dst_zones: [out] } : {}) }, params: act === 'rate' ? { per_min: pm } : {} })
  useEffect(() => {
    if (!has) { setPv(null); return }
    let on = true
    const h = setTimeout(() => { api<Pv>('/v1/filters/preview', { method: 'POST', body: JSON.stringify({ name: 'pv', stage: 'core', action: 'deny', match }) }).then((r) => { if (on) setPv(r) }).catch(() => { if (on) setPv(null) }) }, 350)
    return () => { on = false; clearTimeout(h) }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const save = async (mode: 'dry_run' | 'enforce') => {
    const ok = await run(async () => { const r = await api<{ id: string }>('/v1/filters', { method: 'POST', body: body() }); await api(`/v1/filters/${r.id}/activate`, { method: 'POST', body: JSON.stringify({ mode, ttl_hours: ttl === '0' ? null : Number(ttl) }) }) }, t(mode === 'enforce' ? 'nt.fb.done' : 'nt.fb.done_dry'))
    if (ok) { setId(''); setCh(''); setPort(''); setOut(''); onDone(); changed() }
  }
  return (
    <div className="nt" id="build">
      <div className="nt-form">
        <label>{t('nt.fb.src')}<select className="nt-in" value={src} onChange={(e) => { setSrc(e.target.value as Src); setId('') }}>{(['node', 'gateway', 'bridge', 'any'] as Src[]).map((x) => <option key={x} value={x}>{t(`nt.fb.src.${x}`)}</option>)}</select></label>
        {src !== 'any' && <div className="nt-lab">{t('nt.fb.which')}{src === 'bridge' ? <select className="nt-in" value={id} onChange={(e) => setId(e.target.value)}><option value="">{t('nt.pick')}</option>{S.bridges.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
          : id ? <button type="button" className="nt-btn" onClick={() => setId('')}>{names(id)} ✕</button> : <NodeIn key={src} gateways={src === 'gateway'} placeholder={t('nt.fb.name')} onPick={setId} />}</div>}
        <label>{t('noc.channel')}<select className="nt-in" value={ch} onChange={(e) => setCh(e.target.value)}><option value="">{t('noc.any')}</option>{S.channels.map((c) => <option key={c} value={c}>#{c}</option>)}</select></label>
        <label>{t('noc.pk.type')}<select className="nt-in" value={port} onChange={(e) => setPort(e.target.value)}><option value="">{t('noc.any')}</option>{PORTS.map((p) => <option key={p} value={p}>{portName(p)}</option>)}</select></label>
        <label>{t('nt.lk.dir')}<select className="nt-in" value={out} onChange={(e) => setOut(e.target.value)}><option value="">{t('nt.fb.in')}</option><option value="air">{t('nt.fb.out')} {t('nt.fb.air')}</option>{S.bridges.map((b) => <option key={b.id} value={`bridge:${b.id}`}>{t('nt.fb.out')} {b.name}</option>)}</select></label>
        <label>{t('fm.ttl')}<select className="nt-in" value={ttl} onChange={(e) => setTtl(e.target.value)}>{[['0', 'fm.ttl.forever'], ['1', 'fm.ttl.1h'], ['24', 'fm.ttl.24h'], ['168', 'fm.ttl.7d']].map(([v, k]) => <option key={v} value={v}>{t(k)}</option>)}</select></label>
      </div>
      <div className="nt-row"><b>{t('nt.fb.act')}</b>{(['deny', 'allow', 'rate'] as const).map((a) => <button key={a} type="button" className={`nt-btn${act === a ? ' on' : ''}`} aria-pressed={act === a} onClick={() => setAct(a)}>{a === 'deny' ? '⛔' : a === 'allow' ? '▶' : '◔'} {t(`nt.fb.${a}`)}</button>)}{act === 'rate' && <label>{t('nt.fb.to')} <input className="nt-in" type="number" min={1} style={{ width: 100 }} value={pm} onChange={(e) => setPm(Math.max(1, Number(e.target.value)))} /> {t('nt.fb.pm')}</label>}</div>
      {has && pv && <div className="nt-box" role="status"><b>{t('nt.lk.will')}</b><span>{t(`nt.fb.will.${act}`, { d: n0(pv.would_stop_24h), h: n0(pv.would_stop_1h), n: n0(pv.nodes), pm })}</span>{act === 'deny' && !out && pv.unique_loss_24h > 0 && <span className="nt-dim">{t('nt.fb.uniq', { n: n0(pv.unique_loss_24h) })}</span>}</div>}
      <div className="nt-row"><button type="button" className="nt-btn" disabled={!has || !can(me.perms, 'filters', 'operate')} onClick={() => void save('dry_run')}>{t('fm.count_only')}</button><button type="button" className={`nt-btn ${act === 'deny' ? 'nt-btn--stop' : 'nt-btn--go'}`} disabled={!has || !adm} onClick={() => void save('enforce')}>{t(`nt.fb.go.${act}`)}</button>{!has && <span className="nt-dim">{t('nt.fb.need')}</span>}</div>
    </div>)
}

export function TryPacket() {
  useLang()
  const run = useDo()
  const names = useNodeNames(), S = useSides()
  const [f, setF] = useState({ node: '', gateway: '', bridge: '', channel: '', portnum: '1', to: '' })
  const [r, setR] = useState<{ blocked: { name: string } | null; steps: { id: string; name: string; stage: string; verdict: string; per_min: number | null }[]; checked: number } | null>(null)
  const set = (p: Partial<typeof f>) => { setF({ ...f, ...p }); setR(null) }
  const go = () => run(async () => setR(await api('/v1/net/try-packet', { method: 'POST', body: JSON.stringify({ node: f.node || null, gateway: f.gateway || null, bridge: f.bridge || null, channel: f.channel || null, portnum: f.portnum ? Number(f.portnum) : null, to: f.to || null }) })))
  return (
    <div className="nt">
      <div className="nt-form">
        <div className="nt-lab">{t('noc.node')}{f.node ? <button type="button" className="nt-btn" onClick={() => set({ node: '' })}>{names(f.node)} ✕</button> : <NodeIn placeholder={t('nt.fb.name')} onPick={(node) => set({ node })} />}</div>
        <div className="nt-lab">{t('noc.gateway')}{f.gateway ? <button type="button" className="nt-btn" onClick={() => set({ gateway: '' })}>{names(f.gateway)} ✕</button> : <NodeIn gateways placeholder={t('nt.fb.name')} onPick={(gateway) => set({ gateway })} />}</div>
        <label>Bridge<select className="nt-in" value={f.bridge} onChange={(e) => set({ bridge: e.target.value })}><option value="">{t('noc.direct')}</option>{S.bridges.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
        <label>{t('noc.channel')}<select className="nt-in" value={f.channel} onChange={(e) => set({ channel: e.target.value })}><option value="">—</option>{S.channels.map((c) => <option key={c} value={c}>#{c}</option>)}</select></label>
        <label>{t('noc.pk.type')}<select className="nt-in" value={f.portnum} onChange={(e) => set({ portnum: e.target.value })}>{PORTS.map((p) => <option key={p} value={p}>{portName(p)}</option>)}</select></label>
        <label>{t('nt.lk.dir')}<select className="nt-in" value={f.to} onChange={(e) => set({ to: e.target.value })}><option value="">{t('nt.fb.in')}</option><option value="air">{t('nt.fb.out')} {t('nt.fb.air')}</option>{S.bridges.map((b) => <option key={b.id} value={`bridge:${b.id}`}>{t('nt.fb.out')} {b.name}</option>)}</select></label>
      </div>
      <div className="nt-row"><button type="button" className="nt-btn nt-btn--go" onClick={() => void go()}>{t('nt.try.go')}</button></div>
      {r && <div className={`nt-box nt-box--${r.blocked ? 'bad' : 'ok'}`} role="status"><b>{r.blocked ? t('nt.try.no', { n: r.blocked.name }) : t('nt.try.yes')}</b>
        {!r.steps.length && <span>{t('nt.try.none', { n: r.checked })}</span>}{r.steps.map((s) => <span key={s.id + s.stage}><Link to={s.id.startsWith('zone:') ? '/zones' : `/filters?id=${s.id}`}>{s.name}</Link> — {t(`nt.try.v.${s.verdict}`, { n: s.per_min ?? '' })}</span>)}</div>}
    </div>)
}
