/* Пакети = пътниците. Жив поток + история с фасети; клик на ред → ДОСИЕ отстрани: „ушите“ (кой го чу, кога, кой пръв, +ms),
 * през коя линия, и „▶ Пусни пакет“ — анимацията на всички копия до MeshGate (първото минава, дубликатите се спират).
 * Дълбока връзка: /packets?pid=<mesh id>&from=!hex отваря досие без ред от списъка. */
import { typeLabel } from '../../noc/Tape'
import { useEffect, useMemo, useRef, useState } from 'react'
import { EntityChip, Glyph, VizSwitch, NodeText, NodeLabelText } from '../../../components/kit'
import { FilterButton } from '../../../components/FilterModal'
import { usePacketStream } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { DIRECT } from '../data'
import { useNetCtx } from '../net'
import PacketRun from '../PacketRun'
import type { Ear } from '../PacketRun'
import { BridgeChip, Empty, PageHead, SpPanel, num } from '../kit'
import { api } from '../../../api'
import { Stopped, words } from '../../_shared/mon/PacketsScreen'
import type { PkSay, Quick } from '../../_shared/mon/PacketsScreen'
import { GroupPick, SnrBar, useGroup, useNetwork } from '../../_shared/mon/common'
import { hhmmss } from '../../_shared/fmt'
import { peekTitle, useNodeTitle } from '../../../names'
import PacketFacets, { PacketActive } from '../../_shared/packets/PacketFacets'
import { HelpQ } from '../../_shared/help'

type Pkt = PkSay & { id: string; ts: string; topic: string; packet_type: string; decode_status: string; payload_size?: number; channel?: string | null; node?: string | null; from?: string | null; pid?: number | null; ears?: number; snr?: number | null }
type Facets = { pki?: { count: number; share: number }; types: { type: string; count: number }[]; channels: { channel: string; count: number }[]; nodes: { node: string; count: number }[] }
type Detail = Pkt & { mesh: { packet_id: number | null; snr: number | null; text: string | null } | null; trace: { decision: string; reason: string | null }[] }
type RawEar = { gateway: string; gateway_name: string | null; bridge_id: string | null; bridge: string; from: string; from_name: string | null; copies: number; first_ts: string; hops: number | null; rx_snr: number | null; channel: string | null; portnum: number | null }
type Heard = { ears: RawEar[]; heard_by: { node: string; name?: string | null; copies: number; first_ts?: string }[] }
const tp = (topic: string) => { const p = topic.split('/'); return { channel: p.length > 2 ? p[p.length - 2] : null, gw: p[p.length - 1] } }

function Dossier({ p, pid: pidIn, from: fromIn, me, onClose }: { p: Pkt | null; pid?: string | null; from?: string | null; me: PageProps['me']; onClose: () => void }) {
  useLang()
  const net = useNetCtx()
  const d = useLive<Detail>(p ? `/v1/packets/${p.id}` : null)
  const pid = pidIn ?? (p?.pid != null ? String(p.pid) : null) ?? (d.data?.mesh?.packet_id != null ? String(d.data.mesh.packet_id) : null)
  const from = fromIn ?? p?.from ?? null          // ушите се търсят по подателя, не по гейта
  const heard = useLive<Heard>(pid != null ? `/v1/packets/${pid}/heard${from ? `?from=${encodeURIComponent(from)}` : ''}` : null)
  const raw = heard.data?.ears ?? []
  const gname = (id: string, n?: string | null) => net.gateways.find((g) => g.id === id)?.name ?? n ?? id
  const bname = (id: string | null, n: string) => (id ? net.bridges.find((b) => b.key === id)?.name ?? n : t('sp.direct'))
  const t0 = raw.length ? Math.min(...raw.map((e) => Date.parse(e.first_ts))) : 0
  const ears: Ear[] = raw.map((e) => ({ gw: e.gateway, gwName: gname(e.gateway, e.gateway_name), line: e.bridge_id ?? DIRECT, lineName: bname(e.bridge_id, e.bridge), delayMs: Date.parse(e.first_ts) - t0, copies: e.copies, hops: e.hops, snr: e.rx_snr, weight: 1 / Math.max(1, raw.length) }))
  const origin = raw[0] ? { id: raw[0].from, name: gname(raw[0].from, raw[0].from_name) } : { id: from ?? '?', name: from ?? '?' }
  const sorted = [...ears].sort((a, b) => a.delayMs - b.delayMs)
  return (
    <SpPanel title={<>🎫 {t('sp2.pk.dossier')}</>} sub={p ? fmtDateTime(p.ts) : raw[0] ? fmtDateTime(raw[0].first_ts) : ''} actions={<button type="button" className="sp-btn sp-btn--sm" onClick={onClose}>✕</button>} className="sp-dossier">
      <dl className="sp-dl">
        {p && <><dt>{t('sp.pk.type')}</dt><dd><b>{typeLabel(p.packet_type)}</b> · <Glyph id={p.decode_status === 'decoded' ? 'trusted' : 'unknown'} /> {p.decode_status}</dd></>}
        {p && <><dt>{t('mo.pk.says')}</dt><dd><b>{words(p)}</b></dd></>}
        <dt>{t('sp.nodes.node')}</dt><dd><EntityChip kind="node" id={origin.id} name={origin.name !== origin.id ? origin.name : undefined} /></dd>
        {p && <><dt>{t('sp.pk.topic')}</dt><dd className="mono"><NodeText text={p.topic} /></dd></>}
        {d.data?.mesh?.text && <><dt>{t('sp.pk.text')}</dt><dd>{d.data.mesh.text}</dd></>}
        {pid && <><dt>{t('sp2.pk.mesh_id')}<HelpQ text={t('h.packets.mesh_id')} /></dt><dd className="mono">{pid}</dd></>}
      </dl>
      <h3 className="sp-h3">{t('sp2.pk.ears', { n: sorted.length })}<HelpQ text={t('h.packets.ears')} /></h3>
      {pid == null ? <p className="sp-dim">{t('sp.pk.no_ears')}</p> : sorted.length === 0 ? <p className="sp-dim">{heard.data ? t('sp.pk.no_ears') : t('sp.time.loading')}</p> : (
        <>
          <ul className="sp-ears">{sorted.map((e, i) => (
            <li key={e.gw + e.line}><b className={i === 0 ? 'first' : ''}>{i === 0 ? `★ ${t('sp2.run.first')}` : `+${num(Math.round(e.delayMs))} ms`}</b>
              <span><EntityChip kind="gateway" id={e.gw} name={e.gwName} /> → <BridgeChip id={e.line} name={e.lineName} /></span>
              <span className="sp-dim">{e.hops != null ? t('sp2.run.hops', { n: e.hops }) : ''}{e.snr != null ? ` · SNR ${e.snr.toFixed(1)} dB` : ''}{e.copies && e.copies > 1 ? ` · ×${e.copies}` : ''}</span></li>))}</ul>
          <PacketRun origin={origin} ears={sorted} />
        </>
      )}
      {(d.data?.trace ?? []).length > 0 && <><h3 className="sp-h3">{t('sp.pk.trace')}<HelpQ text={t('h.packets.trace')} /></h3><ol className="sp-trace">{d.data!.trace.slice(0, 8).map((s, i) => <li key={i}><b>{s.decision}</b> <span className="sp-dim">{s.reason}</span></li>)}</ol></>}
      {origin.id !== '?' && <FilterButton me={me} label={`⛔ ${t('sp.filter')}`} context={{ from: origin.id }} />}
    </SpPanel>
  )
}

export default function SpPackets({ me, query }: PageProps) {
  useNodeTitle()
  useLang()
  const net = useNetCtx()
  const [type, setType] = useState(query.get('type') ?? ''); const [channel, setChannel] = useState(query.get('channel') ?? ''); const [node, setNode] = useState(query.get('node') ?? ''); const [pki, setPki] = useState(query.get('pki') === '1'); const [text, setText] = useState(query.get('topic') ?? ''); const [from, setFrom] = useState(query.get('from') && !query.get('pid') ? query.get('from')! : '')
  const [sel, setSel] = useState<Pkt | null>(null)
  const [deep, setDeep] = useState<{ pid: string; from: string | null } | null>(query.get('pid') ? { pid: query.get('pid')!, from: query.get('from') } : null)
  // връзка към същата страница (чип на канал, „пакетите му“) сменя само адреса — филтрите го следват
  const qk = query.toString(); const first = useRef(true)
  useEffect(() => {
    if (first.current) { first.current = false; return }
    const pid = query.get('pid')
    setType(query.get('type') ?? ''); setChannel(query.get('channel') ?? ''); setNode(query.get('node') ?? ''); setPki(query.get('pki') === '1'); setText(query.get('topic') ?? '')
    setFrom(pid ? '' : query.get('from') ?? ''); setDeep(pid ? { pid, from: query.get('from') } : null)
  }, [qk]) // eslint-disable-line react-hooks/exhaustive-deps
  // и обратно: фасет/чип/✕ пишат в адреса (без нов запис в историята)
  useEffect(() => {
    const q = new URLSearchParams()
    if (type) q.set('type', type); if (channel) q.set('channel', channel); if (node) q.set('node', node)
    if (from) q.set('from', from); if (pki) q.set('pki', '1'); if (text) q.set('topic', text)
    if (deep) { q.set('pid', deep.pid); if (deep.from) q.set('from', deep.from) }
    const want = q.toString()
    if (want !== qk) navigate(`/packets${want ? `?${want}` : ''}`, { replace: true, keepScroll: true })
  }, [type, channel, node, from, pki, text, deep]) // eslint-disable-line react-hooks/exhaustive-deps
  const facets = useLive<Facets>('/v1/packets/facets?hours=24', { interval: 20_000 })
  const [quick, setQuick] = useState<Quick>('all'), [older, setOlder] = useState<Pkt[]>([])
  const G = useGroup(), { net: mon, by } = useNetwork()
  const group = quick === 'mine' ? 'mine' : G.g === 'net' || G.g === 'mine' || G.g === 'suite' || G.g === 'fav' ? G.g : ''
  const qs = new URLSearchParams({ limit: '100', full: '1' }); const upTo = query.get('before'); if (upTo) qs.set('before', upTo); if (quick === 'text') qs.set('packet_type', 'meshtastic-text'); if (quick === 'closed') qs.set('packet_type', 'meshtastic-encrypted'); if (group) qs.set('group', group); if (type && quick !== 'text' && quick !== 'closed') qs.set('packet_type', type); if (channel) qs.set('channel', channel); if (node) qs.set('node', node); if (from) qs.set('from', from); if (pki) qs.set('pki', 'true'); if (text) qs.set('topic', text)
  const hist = useLive<Pkt[]>(`/v1/packets?${qs}`, { interval: 10_000 })
  const stream = usePacketStream(), last = useRef(0), again = useRef(hist.refresh); again.current = hist.refresh
  const f = useRef({ type, channel, node, from, pki, text }); f.current = { type, channel, node, from, pki, text }
  useEffect(() => {
    stream.onDataBind((m) => {
      const x = m as { type?: string; data?: Pkt } | null
      if (!x || x.type !== 'packet' || !x.data) return
      const c = f.current
      if ((c.type && x.data.packet_type !== c.type) || (c.channel && x.data.channel !== c.channel) || (c.node && x.data.node !== c.node) || (c.from && x.data.from !== c.from) || (c.pki && !(x.data as any).pki) || (c.text && !x.data.topic.toLowerCase().includes(c.text.toLowerCase()))) return
      if (Date.now() - last.current > 1500) { last.current = Date.now(); void again.current() }     // думите и ушите идват от сървъра
    })
    return () => stream.onDataBind(null)
  }, [stream.onDataBind])
  const key = qs.toString()
  useEffect(() => setOlder([]), [key])
  const pickOk = (p: Pkt) => G.g !== 'pick' || (!!p.from && G.picked.has(p.from)) || (!!p.node && G.picked.has(p.node.toLowerCase()))
  const rows = useMemo(() => { const s = new Set<string>(); return [...(hist.data ?? []), ...older].filter((p) => (s.has(p.id) ? false : (s.add(p.id), true)) && pickOk(p)) }, [hist.data, older, G.g, G.picked]) // eslint-disable-line react-hooks/exhaustive-deps
  const more = async () => { const e = rows[rows.length - 1]; if (!e) return; const q2 = new URLSearchParams(key); q2.set('before', e.ts); const r: any = await api(`/v1/packets?${q2}`); setOlder((o) => [...o, ...(Array.isArray(r) ? r : r.data)]) }
  const fc = facets.data
  const gname = (id: string) => net.gateways.find((g) => g.id === id)?.name
  const open = sel || deep
  const mxT = Math.max(1, ...(fc?.types ?? []).map((x) => x.count)), mxC = Math.max(1, ...(fc?.channels ?? []).map((x) => x.count))
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp.pk.kicker')} title={t('nav.packets')} sub={t('sp2.pk.sub')} actions={<button type="button" className={`sp-btn${stream.paused ? '' : ' sp-btn--go'}`} onClick={() => stream.setPaused(!stream.paused)}><Glyph id="live" /> {stream.paused ? t('sp.pk.resume') : t('sp.pk.live')}</button>} />
      <div className="nt-row"><div className="sp-seg" role="group">{(['all', 'text', 'mine', 'closed', 'stopped'] as const).map((k) => <button key={k} type="button" className={quick === k ? 'on' : ''} aria-pressed={quick === k} onClick={() => setQuick(k)}>{t(`mo.pk.q_${k}`)}</button>)}</div>{quick !== 'stopped' && <GroupPick {...G} net={mon} />}</div>
      {quick === 'stopped' && <SpPanel title={t('mo.pk.q_stopped')}><Stopped /></SpPanel>}
      {quick !== 'stopped' && <>
      <PacketFacets facets={fc} typeLabel={typeLabel} sel={{ type, channel, node, pki, text }} set={{ type: setType, channel: setChannel, node: setNode, pki: setPki, text: setText }} />
      <PacketActive clear={() => { setType(''); setChannel(''); setNode(''); setFrom(''); setPki(false); setText('') }} items={[
        ...(pki ? [['pki', 'PKI', () => setPki(false)] as [string, React.ReactNode, () => void]] : []),
        ...(type ? [['type', typeLabel(type), () => setType('')] as [string, React.ReactNode, () => void]] : []),
        ...(channel ? [['channel', `#${channel}`, () => setChannel('')] as [string, React.ReactNode, () => void]] : []),
        ...(node ? [['node', `${t('noc.pk.gw')}: ${peekTitle(node, gname(node))}`, () => setNode('')] as [string, React.ReactNode, () => void]] : []),
        ...(from ? [['from', `${t('noc.pk.from')}: ${peekTitle(from)}`, () => setFrom('')] as [string, React.ReactNode, () => void]] : []),
        ...(text ? [['text', `“${text}”`, () => setText('')] as [string, React.ReactNode, () => void]] : []),
      ]} />
      <div className={`pkf-grid${open ? ' pkf-grid--open' : ''}`}>
        <SpPanel title={t('sp.pk.stream')} sub={t('sp2.pk.stream_sub')}>
          <VizSwitch id="sp-pk" defaultView="table" views={[
            { id: 'table', label: t('sp.viz.table'), render: () => rows.length === 0 ? <Empty>{t('sp.none')}</Empty> : (
              <div className="sp-scroll sp-scroll--tall"><table className="sp-table"><thead><tr><th>{t('sp.pk.time')}</th><th>{t('mo.pk.says')}<HelpQ text={t('mo.pk.says_h')} /></th><th>{t('noc.pk.from')}<HelpQ text={t('h.packets.from')} /></th>{!open && <th>{t('sp.pk.gw')}<HelpQ text={t('h.packets.gw')} /></th>}<th>{t('mo.pk.ears')}<HelpQ text={t('mo.pk.ears_h')} /></th></tr></thead>
                <tbody>{rows.map((p) => { const g = tp(p.topic).gw; return (
                  <tr key={p.id} className={sel?.id === p.id ? 'on' : ''} onClick={() => { setDeep(null); setSel(sel?.id === p.id ? null : p) }} tabIndex={0} onKeyDown={(e) => { if (e.key === 'Enter') setSel(p) }}>
                    <td className="mono">{hhmmss(p.ts)}</td><td><b>{words(p)}</b><div className="sp-dim">{typeLabel(p.packet_type)}{p.channel ? ` · #${p.channel}` : ''}</div></td>
                    <td>{p.from ? <EntityChip kind="node" id={p.from} name={by.get(p.from)?.name} noLink /> : '—'}</td>
                    {!open && <td><NodeLabelText id={g} name={gname(g)} /></td>}<td>{p.ears ? <>⇄ {p.ears} {p.snr != null && <SnrBar v={p.snr} />}</> : '—'}</td></tr>) })}</tbody></table>{(hist.data?.length ?? 0) >= 100 && <p className="sp-morebar"><button type="button" className="sp-btn" onClick={() => void more()}>{t('mo.pk.older')}</button></p>}</div>) },
            { id: 'mix', label: t('sp2.pk.v_mix'), render: () => (
              <div className="sp-cols"><div className="sp-c6"><h3 className="sp-h3">{t('sp.pk.type')}</h3><div className="sp-hbars">{(fc?.types ?? []).map((x) => <div key={x.type} onClick={() => setType(x.type)} style={{ cursor: 'pointer' }}><span>{typeLabel(x.type)}</span><i style={{ width: `${(x.count / mxT) * 100}%` }} /><b>{num(x.count)}</b></div>)}</div></div>
                <div className="sp-c6"><h3 className="sp-h3">{t('sp2.pk.channels')}</h3><div className="sp-hbars">{(fc?.channels ?? []).map((x) => <div key={x.channel} onClick={() => setChannel(x.channel)} style={{ cursor: 'pointer', ['--c' as any]: 'var(--cat-3)' }}><span>#{x.channel}</span><i style={{ width: `${(x.count / mxC) * 100}%` }} /><b>{num(x.count)}</b></div>)}</div></div></div>) },
          ]} />
        </SpPanel>
        {open && <div><Dossier key={sel?.id ?? deep?.pid} p={sel} pid={sel ? null : deep?.pid} from={sel ? null : deep?.from} me={me} onClose={() => { setSel(null); setDeep(null) }} /></div>}
      </div></>}
    </div>
  )
}
