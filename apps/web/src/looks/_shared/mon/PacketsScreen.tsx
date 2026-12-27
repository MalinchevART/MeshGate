/* „Пакети“: какво казва всеки пакет с обикновени думи, от кого е, през кой гейт е дошъл и от колко гейта е чут. Гейтът и възелът
 * са два отделни филтъра: избран гейт показва възлите зад него, избран възел — през кои гейтове идва. Списъкът не мърда,
 * докато се чете; новите чакат зад бутон. „Спрени“ са от дневника на мостовете — те не се пазят като пакети. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../../api'
import { NodeText } from '../../../components/kit'
import { FilterButton } from '../../../components/FilterModal'
import { usePacketStream } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { behind, hopsOf, sayOf } from '../../../core/mon'
import type { MonNet, MonNode, Say } from '../../../core/mon'
import { Link, navigate, useRoute } from '../../../core/router'
import { fmtDateTime, getLang, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { hhmmss } from '../fmt'
import { HelpQ } from '../help'
import PacketFacets, { PacketActive } from '../packets/PacketFacets'
import type { PkFacets } from '../packets/PacketFacets'
import { GroupPick, PathLine, SnrBar, SnrLegend, Who, dur, nf, useGroup, useNetwork } from './common'
import type { MonUi } from './common'

interface Pkt { id: string; ts: string; topic: string; packet_type: string; decode_status: string; payload_size: number; origin: string; channel: string | null; node: string | null; from?: string | null; pki?: boolean; say?: Say; pid?: number | null; ears?: number; snr?: number | null }
interface Ear { gateway: string; bridge_id: string | null; bridge: string; copies: number; first_ts: string; hops: number | null; rx_snr: number | null }
interface Detail { payload_text: string | null; decode_error: string | null; decoder_id: string | null; mesh: Record<string, any> | null; trace: { ts: string; decision: string; reason: string }[] }
interface Stop { id: string; ts: string; topic: string; decision: string; reason: string; bridge: string | null }
interface Fl { type: string; channel: string; gw: string; from: string; pki: boolean; text: string }
const NONE: Fl = { type: '', channel: '', gw: '', from: '', pki: false, text: '' }
const LIMIT = 100
export type Quick = 'all' | 'text' | 'mine' | 'closed' | 'stopped'
export type PkSay = { topic: string; packet_type: string; say?: Say; pki?: boolean }
export const words = (p: PkSay) => { const s = sayOf(p.packet_type, p.say, !!p.pki, p.topic); return t(`mo.say.${s.k}`, s.k === 'temp' && getLang() === 'bg' ? { n: String(s.v!.n).replace('.', ',') } : s.v) }
const isHex = (x: string | null | undefined) => !!x && /^![0-9a-f]{8}$/i.test(x)
const fromQuery = (q: URLSearchParams): Fl => ({ type: q.get('type') ?? '', channel: q.get('channel') ?? '', gw: q.get('node') ?? '', from: q.get('from') ?? '', pki: q.get('pki') === '1', text: q.get('topic') ?? '' })

/** Съвпада ли жив пакет с всички филтри (същите, които сървърът прилага към списъка). */
function fits(p: Pkt, f: Fl): boolean {
  return (!f.type || p.packet_type === f.type) && (!f.channel || p.channel === f.channel) && (!f.gw || (p.node ?? '').toLowerCase() === f.gw.toLowerCase()) && (!f.from || p.from === f.from.toLowerCase()) && (!f.pki || !!p.pki) && (!f.text || p.topic.toLowerCase().includes(f.text.toLowerCase()))
}

export type ExtraRun = (p: { pid: number; from: string }) => ReactNode

function Dossier({ p, net, by, me, ui, close, run }: { p: Pkt; net?: MonNet; by: Map<string, MonNode>; me: PageProps['me']; ui: MonUi; close: () => void; run?: ExtraRun }) {
  const { Panel } = ui
  const d = useLive<Detail>(`/v1/packets/${p.id}`).data
  const pid = p.pid ?? d?.mesh?.packet_id ?? null
  const ears = useLive<{ ears: Ear[] }>(pid != null && isHex(p.from) ? `/v1/packets/${pid}/heard?from=${encodeURIComponent(p.from!)}` : null).data?.ears ?? []
  const t0 = ears.length ? Math.min(...ears.map((e) => Date.parse(e.first_ts))) : 0
  const m = d?.mesh ?? {}, hops = hopsOf({ ...p.say, ...m }), n = p.from ? by.get(p.from) : undefined
  const rows: [string, ReactNode][] = [
    [t('mo.pkd.say'), <b key="s">{words({ ...p, say: { ...p.say, ...(m.text != null ? { text: m.text } : {}) } })}</b>],
    [t('mo.pkd.when'), fmtDateTime(p.ts)],
    [t('mo.node'), p.from ? <Who n={n} id={p.from} gw={false} /> : '—'],
    [t('mo.c.ch'), p.channel ? `#${p.channel}` : '—'],
    [t('mo.pkd.signal'), <><SnrBar v={m.snr ?? p.snr} />{m.rssi != null && ` · RSSI ${m.rssi} dBm`}</>],
    [t('mo.pkd.hops'), hops == null ? t('mo.pkd.hops_0') : hops === 0 ? t('mo.pkd.direct') : t('mo.pkd.hops_n', { n: hops })],
    [t('mo.pkd.size'), `${nf(p.payload_size)} B`],
  ]
  return (
    <Panel title={t('mo.pkd.title')} actions={<button type="button" className="ui-btn ui-btn--sm" aria-label={t('mo.close')} onClick={close}>✕</button>}>
      <dl className="mo-dl">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <h4>{t('mo.pkd.path')}<HelpQ text={t('mo.pkd.path_h')} /></h4>
      {net && isHex(p.from) && (ears.length ? ears : isHex(p.node) ? [{ gateway: p.node!, rx_snr: p.snr ?? null, first_ts: p.ts, bridge_id: null, bridge: '', copies: 1, hops: null }] : []).slice(0, 12).map((e, i) => (
        <div key={`${e.gateway}${e.bridge_id}${i}`}><PathLine node={n ?? { id: p.from!, name: p.from!, state: 'offline', gws: 0, n24: 0 }} via={{ gw: e.gateway.toLowerCase(), n: e.copies, direct: 1, snr: e.hops ? null : e.rx_snr }} net={net} by={by} />
          <small className="mo-dim">{i === 0 ? t('mo.pkd.first') : `+${nf(Date.parse(e.first_ts) - t0)} ms`}{e.hops ? ` · ${t('mo.pkd.hops_n', { n: e.hops })}` : ''}{e.copies > 1 ? ` · ×${e.copies}` : ''}</small></div>))}
      {!isHex(p.from) && <p className="mo-dim">{t('mo.pkd.nomesh')}</p>}
      {run && pid != null && isHex(p.from) && run({ pid, from: p.from! })}
      {d?.trace.length ? <><h4>{t('mo.pkd.trace')}</h4><ul className="mo-trace">{d.trace.slice(0, 8).map((x, i) => <li key={i}>{hhmmss(x.ts)} · <b>{x.decision}</b> {x.reason}</li>)}</ul></> : null}
      <details className="mo-fold"><summary>{t('mo.pkd.raw')}</summary><p className="mo-mono"><NodeText text={p.topic} /></p>{d?.payload_text && <pre className="mo-pre">{d.payload_text.slice(0, 1200)}</pre>}<p className="mo-dim">{p.packet_type} · {p.decode_status}{d?.decode_error ? ` · ${d.decode_error}` : ''}</p></details>
      <div className="mo-btns">{isHex(p.from) && <><Link to={`/nodes/${encodeURIComponent(p.from!)}`} className="ui-btn ui-btn--go">{t('mo.profile')} →</Link><FilterButton context={{ from: p.from! }} me={me} label={`⛔ ${t('noc.pk.filter_from')}`} /></>}{isHex(p.node) && <Link to={`/gateways/${encodeURIComponent(p.node!)}`} className="ui-btn">{t('mo.gw_profile')} →</Link>}</div>
    </Panel>)
}

export function Stopped() {
  const [older, setOlder] = useState<Stop[]>([]), [next, setNext] = useState<string | null | undefined>(undefined)
  const q = useLive<Stop[]>('/v1/monitoring/stopped?limit=200', { interval: 15_000 })
  const base = q.data ?? [], rows = [...base, ...older.filter((x) => !base.some((b) => b.id === x.id))]
  const more = async () => { const b = next ?? base[base.length - 1]?.ts; if (!b) return; const r: any = await api(`/v1/monitoring/stopped?limit=200&before=${encodeURIComponent(b)}`); const L: Stop[] = Array.isArray(r) ? r : r.data; setOlder([...older, ...L]); setNext(L.length === 200 ? L[L.length - 1].ts : null) }
  return (
    <>
      <p className="mo-note">{t('mo.pk.stopped_t')}</p>
      {!rows.length ? <p className="mo-dim">{q.data ? t('mo.pk.stopped_0') : t('ui.loading')}</p> : <div className="mo-scroll mo-scroll--tall"><table className="mo-table"><thead><tr><th>{t('noc.time')}</th><th>{t('mo.pk.why')}</th><th>{t('mo.bridge')}</th><th>{t('noc.topic')}</th></tr></thead>
        <tbody>{rows.map((x) => <tr key={x.id}><td>{fmtDateTime(x.ts)}</td><td><b>{x.reason}</b></td><td>{x.bridge ?? '—'}</td><td className="mo-mono"><NodeText text={x.topic} /></td></tr>)}</tbody></table></div>}
      {base.length === 200 && next !== null && <button type="button" className="ui-btn" onClick={() => void more()}>{t('mo.pk.older')}</button>}
    </>)
}

export default function PacketsScreen({ me, ui, typeLabel, win, clearWin, run }: PageProps & { ui: MonUi; typeLabel: (x: string) => string; win?: { from: number; to: number } | null; clearWin?: () => void; run?: ExtraRun }) {
  useLang()
  const { Panel, Head } = ui
  const { query } = useRoute()
  const { net, by } = useNetwork()
  const G = useGroup()
  const [f, setF] = useState<Fl>(() => fromQuery(query))
  const [quick, setQuick] = useState<Quick>('all')
  const [live, setLive] = useState(true), [sel, setSel] = useState<Pkt | null>(null)
  const set = (p: Partial<Fl>) => setF((x) => ({ ...x, ...p }))
  // адресът и филтрите вървят заедно в двете посоки (връзка от друго място ↔ копиране на адреса)
  const qk = query.toString(), first = useRef(true)
  useEffect(() => { if (first.current) { first.current = false; return } setF(fromQuery(query)) }, [qk]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const q = new URLSearchParams()
    if (f.type) q.set('type', f.type); if (f.channel) q.set('channel', f.channel); if (f.gw) q.set('node', f.gw); if (f.from) q.set('from', f.from); if (f.pki) q.set('pki', '1'); if (f.text) q.set('topic', f.text)
    const want = q.toString()
    if (want !== qk) navigate(`/packets${want ? `?${want}` : ''}`, { replace: true, keepScroll: true })
  }, [f]) // eslint-disable-line react-hooks/exhaustive-deps

  const eff: Fl = quick === 'text' ? { ...f, type: 'meshtastic-text' } : quick === 'closed' ? { ...f, type: 'meshtastic-encrypted' } : f
  const group = quick === 'mine' ? 'mine' : G.g === 'net' || G.g === 'mine' || G.g === 'suite' || G.g === 'fav' ? G.g : ''
  const qs = new URLSearchParams({ limit: String(LIMIT), full: '1' })
  if (eff.type) qs.set('packet_type', eff.type); if (eff.channel) qs.set('channel', eff.channel); if (eff.gw) qs.set('node', eff.gw); if (eff.from) qs.set('from', eff.from); if (eff.pki) qs.set('pki', 'true'); if (eff.text) qs.set('topic', eff.text); if (group) qs.set('group', group)
  if (win) qs.set('before', new Date(win.to).toISOString())
  const key = qs.toString()
  const ep = quick === 'stopped' ? null : `/v1/packets?${key}`
  const list = useLive<Pkt[]>(ep, { interval: live && !win ? 5000 : 0 })
  const fac = useLive<PkFacets & { total: number }>('/v1/packets/facets?hours=24', { interval: 30_000 }).data
  // показаното не се мести, докато човек чете: новото чака зад бутона
  const [shown, setShown] = useState<Pkt[]>([]), [older, setOlder] = useState<Pkt[]>([]), [next, setNext] = useState<string | null>(null), [busy, setBusy] = useState(false)
  const box = useRef<HTMLDivElement | null>(null), reading = useRef(false), shownKey = useRef('')
  const fresh = useMemo(() => (Array.isArray(list.data) ? list.data : (list.data as any)?.data ?? []) as Pkt[], [list.data])
  const pickOk = useCallback((p: Pkt) => G.g !== 'pick' || (!!p.from && G.picked.has(p.from)) || (!!p.node && G.picked.has(p.node.toLowerCase())), [G.g, G.picked])
  useEffect(() => {
    if (!list.data) return
    if (shownKey.current !== key) { shownKey.current = key; reading.current = false; setOlder([]); setNext(fresh.length === LIMIT ? fresh[fresh.length - 1].ts : null); setShown(fresh); box.current?.scrollTo({ top: 0 }); return }
    if (!reading.current && !sel && !older.length) { setShown(fresh); setNext(fresh.length === LIMIT ? fresh[fresh.length - 1].ts : null) }
  }, [list.data, key, fresh, sel, older.length])
  useEffect(() => { setSel(null) }, [key])
  // потокът само казва, че има ново по тези филтри; самият списък (с думите и ушите) идва от сървъра
  const stream = usePacketStream(), eref = useRef({ eff, ep, live }); eref.current = { eff, ep, live }
  useEffect(() => { let last = 0; stream.onDataBind((m) => { const x = m as { type?: string; data?: Pkt } | null, e = eref.current; if (x?.type !== 'packet' || !x.data || !e.live || !e.ep || win || !fits(x.data, e.eff)) return; if (Date.now() - last > 1500) { last = Date.now(); void list.refresh() } }); return () => stream.onDataBind(null) }, [stream.onDataBind, list.refresh, win])
  const have = new Set(shown.map((p) => p.id)), waiting = fresh.filter((p) => !have.has(p.id) && pickOk(p)).length
  const rows = [...shown, ...older].filter((p) => pickOk(p) && (!win || Date.parse(p.ts) >= win.from))
  const more = async () => {
    if (!next) return
    setBusy(true)
    try { const q2 = new URLSearchParams(key); q2.set('before', next); const r: any = await api(`/v1/packets?${q2}`); const L: Pkt[] = Array.isArray(r) ? r : r.data; setOlder((o) => [...o, ...L]); setNext(L.length === LIMIT ? L[L.length - 1].ts : null) } finally { setBusy(false) }
  }
  const latest = () => { reading.current = false; setOlder([]); setSel(null); setShown(fresh); setNext(fresh.length === LIMIT ? fresh[fresh.length - 1].ts : null); box.current?.scrollTo({ top: 0 }) }

  const gws = useMemo(() => (net?.nodes ?? []).filter((n) => n.g && n.g.packets > 0).sort((a, b) => a.name.localeCompare(b.name)), [net])
  const zad = f.gw && net ? behind(f.gw.toLowerCase(), net.nodes) : []
  const people = useMemo(() => (net?.nodes ?? []).filter((n) => n.n24 > 0 || n.id === f.from).sort((a, b) => a.name.localeCompare(b.name)), [net, f.from])
  const via = f.from ? by.get(f.from)?.via ?? [] : []
  const nm = (id: string) => by.get(id.toLowerCase())?.name ?? id
  return (
    <>
      <Head title={t('nav.packets')} sub={t('mo.pk.sub')} actions={<button type="button" className={`ui-btn${live ? ' ui-btn--go' : ''}`} aria-pressed={live} onClick={() => setLive(!live)}>{live ? '● ' : '○ '}{t('noc.pk.live')}</button>} />
      <Panel title={t('mo.pk.filters')} hint={t('mo.pk.filters_h')}>
        <div className="ui-tabs" role="group">{(['all', 'text', 'mine', 'closed', 'stopped'] as const).map((k) => <button key={k} type="button" className={quick === k ? 'on' : ''} aria-pressed={quick === k} onClick={() => setQuick(k)}>{t(`mo.pk.q_${k}`)}</button>)}</div>
        {quick !== 'stopped' && <>
          {quick !== 'mine' && <GroupPick {...G} net={net} />}
          {quick === 'mine' && net?.groups.mine === 0 && <p className="mo-note">{t('mo.g.mine_0')}</p>}
          <div className="mo-two">
            <div><label className="mo-sel"><span><i className="mo-gw mo-gw--up">G</i> {t('mo.gateway')}<HelpQ text={t('mo.pk.gw_h')} /></span><select value={f.gw.toLowerCase()} onChange={(e) => set({ gw: e.target.value, from: '' })}><option value="">{t('mo.any_gw')}</option>{f.gw && !gws.some((g) => g.id === f.gw.toLowerCase()) && <option value={f.gw.toLowerCase()}>{nm(f.gw)}</option>}{gws.map((n) => <option key={n.id} value={n.id}>{n.name} ({n.g!.behind})</option>)}</select></label>
              {f.gw && <><p className="mo-dim">{zad.length ? t('mo.pk.behind', { n: zad.length }) : t('mo.behind_0')}</p><div className="mo-chips">{zad.slice(0, 40).map(({ n, v }) => <button key={n.id} type="button" className={`mo-chip${f.from === n.id ? ' on' : ''}`} aria-pressed={f.from === n.id} onClick={() => set({ from: f.from === n.id ? '' : n.id })}><Who n={n} id={n.id} gw={false} link={false} /><b>{nf(v.n)}</b></button>)}</div></>}</div>
            <div><label className="mo-sel"><span><i className="mo-nd mo-nd--online" /> {t('mo.node')}<HelpQ text={t('mo.pk.node_h')} /></span><select value={f.from} onChange={(e) => set({ from: e.target.value })}><option value="">{t('mo.any_node')}</option>{f.from && !people.some((n) => n.id === f.from) && <option value={f.from}>{nm(f.from)}</option>}{people.map((n) => <option key={n.id} value={n.id}>{n.name}</option>)}</select></label>
              {f.from && <><p className="mo-dim">{via.length ? t('mo.pk.via', { n: via.length }) : t('mo.path_0')}</p><div className="mo-chips">{via.map((v) => <button key={v.gw} type="button" className={`mo-chip${f.gw.toLowerCase() === v.gw ? ' on' : ''}`} aria-pressed={f.gw.toLowerCase() === v.gw} onClick={() => set({ gw: f.gw.toLowerCase() === v.gw ? '' : v.gw })}><Who n={by.get(v.gw)} id={v.gw} gw link={false} /><b>{nf(v.n)}</b></button>)}</div></>}</div>
          </div>
          <details className="mo-fold mo-facets" open={!!(f.type || f.channel || f.text || f.pki) || undefined}><summary>{t('mo.pk.facets')}</summary><PacketFacets facets={fac} total={fac?.total} typeLabel={typeLabel} hideNodes sel={{ type: f.type, channel: f.channel, node: f.gw, pki: f.pki, text: f.text }} set={{ type: (v) => set({ type: v }), channel: (v) => set({ channel: v }), node: (v) => set({ gw: v }), pki: (v) => set({ pki: v }), text: (v) => set({ text: v }) }} /></details>
          <PacketActive clear={() => { setF(NONE); G.set('all'); clearWin?.() }} items={([
            f.gw && ['gw', `${t('mo.gateway')}: ${nm(f.gw)}`, () => set({ gw: '' })], f.from && ['from', `${t('mo.node')}: ${nm(f.from)}`, () => set({ from: '' })],
            f.type && ['type', typeLabel(f.type), () => set({ type: '' })], f.channel && ['channel', `#${f.channel}`, () => set({ channel: '' })], f.pki && ['pki', 'PKI', () => set({ pki: false })],
            f.text && ['text', `“${f.text}”`, () => set({ text: '' })], win && ['win', `⏱ ${hhmmss(win.from)}–${hhmmss(win.to)}`, () => clearWin?.()]] as any[]).filter(Boolean)} />
        </>}
      </Panel>
      {quick === 'stopped' ? <Panel title={t('mo.pk.q_stopped')}><Stopped /></Panel> : (
        <div className={`mo-split mo-split--pk${sel ? ' open' : ''}`}>
          <Panel title={t('mo.pk.list')} sub={t('mo.pk.list_n', { n: rows.length })}>
            <SnrLegend />
            {waiting > 0 && <button type="button" className="ui-btn ui-btn--go mo-new" onClick={latest}>▲ {t('mo.pk.new', { n: waiting })}</button>}
            <div className="mo-scroll mo-scroll--tall" ref={box} onScroll={(e) => { reading.current = e.currentTarget.scrollTop > 24 }}>
              <table className="mo-table mo-table--pk"><thead><tr><th>{t('noc.time')}</th><th>{t('mo.pk.says')}<HelpQ text={t('mo.pk.says_h')} /></th><th>{t('mo.node')}</th><th>{t('mo.gateway')}</th><th>{t('mo.pk.ears')}<HelpQ text={t('mo.pk.ears_h')} /></th><th>{t('mo.c.ch')}</th><th>{t('noc.pk.type')}</th></tr></thead>
                <tbody>{rows.map((p) => { const shut = p.pki || p.packet_type === 'meshtastic-encrypted'; return (
                  <tr key={p.id} className={sel?.id === p.id ? 'on' : ''} tabIndex={0} onClick={() => setSel(sel?.id === p.id ? null : p)} onKeyDown={(e) => { if (e.key === 'Enter') setSel(p) }}>
                    <td title={fmtDateTime(p.ts)}>{hhmmss(p.ts)}<small>{Date.now() - Date.parse(p.ts) > 3600e3 ? t('mo.ago', { t: dur(p.ts) }) : ''}</small></td><td className={shut ? 'mo-dim' : 'mo-says'}>{shut && '🔒 '}{words(p)}</td>
                    <td>{p.from ? <Who n={by.get(p.from)} id={p.from} gw={false} link={false} /> : '—'}</td><td>{isHex(p.node) ? <Who n={by.get(p.node!.toLowerCase())} id={p.node!} gw link={false} /> : '—'}</td>
                    <td>{p.ears && isHex(p.from) ? <>{t(p.ears === 1 ? 'mo.pk.ear1' : 'mo.pk.ears_n', { n: p.ears })}{p.snr != null && <> <SnrBar v={p.snr} /></>}</> : '—'}</td><td>{p.channel ? `#${p.channel}` : '—'}</td><td>{typeLabel(p.packet_type)}</td></tr>) })}</tbody></table>
              {!rows.length && <p className="mo-dim">{list.data ? t('mo.pk.none') : t('ui.loading')}</p>}
              {next && rows.length > 0 && <button type="button" className="ui-btn" disabled={busy} onClick={() => void more()}>{t('mo.pk.older')}</button>}
            </div>
          </Panel>
          {sel && <Dossier key={sel.id} p={sel} net={net} by={by} me={me} ui={ui} close={() => setSel(null)} run={run} />}
        </div>)}
    </>)
}
