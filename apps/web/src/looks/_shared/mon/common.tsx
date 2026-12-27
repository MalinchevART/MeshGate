/* Общите части на „Наблюдение“ (NOC и Метро): мрежата с пътищата, групите устройства, знаците за гейт и възел, звездата,
 * пътят Възел → Гейт → Мост → MeshGate, легендата на цветовете. Само токени. */
import { useEffect, useMemo, useState } from 'react'
import type { ComponentType, ReactNode } from 'react'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { useScope } from '../../../core/scope'
import { GROUPS, snrTone, snrVar } from '../../../core/mon'
import type { GwHealth, GwInfo, Group, LiveState, MonNet, MonNode, Via } from '../../../core/mon'
import { Link } from '../../../core/router'
import { getLang, t } from '../../../i18n'
import { HelpQ } from '../help'
import './mon.css'

export interface MonUi {
  Panel: ComponentType<{ title: ReactNode; sub?: ReactNode; hint?: string; id?: string; actions?: ReactNode; className?: string; children?: ReactNode }>
  Head: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode }>
}
export const NET = '/v1/monitoring/network'
const EMPTY = new Map<string, MonNode>()
export function useNetwork() {
  const q = useLive<MonNet>(NET, { interval: 20_000 })
  const by = useMemo(() => (q.data ? new Map(q.data.nodes.map((n) => [n.id, n])) : EMPTY), [q.data])
  return { net: q.data, by, error: q.error, refresh: q.refresh }
}

export const nf = (x: number | null | undefined) => (x == null ? '—' : x.toLocaleString(getLang() === 'bg' ? 'bg-BG' : 'en-GB'))
export const db = (x: number | null | undefined) => (x == null ? '—' : `${x > 0 ? '+' : ''}${x.toFixed(1).replace('.', getLang() === 'bg' ? ',' : '.')} dB`)
export const pk24 = (n: number) => t(n === 1 ? 'mo.pk24_1' : 'mo.pk24', { n: nf(n) })
/** „зад него 12 възла“; когато гейтът е спрял и за 24 ч няма нищо, числото е от седмицата преди това. */
export const behindTxt = (g: GwInfo) => (g.packets === 0 && g.behind > 0 ? t('mo.behind_w', { n: g.behind }) : t(g.behind === 1 ? 'mo.behind_1' : 'mo.behind', { n: g.behind }))
/** „14 мин“, „3 ч“, „2 дни“ */
export function dur(from: string | number | null | undefined, now = Date.now()): string {
  if (from == null) return '—'
  const m = Math.max(0, Math.round((now - (typeof from === 'number' ? from : Date.parse(from))) / 60000))
  return m < 1 ? t('mo.now') : m < 90 ? t('mo.min', { n: m }) : m < 2880 ? t('mo.hour', { n: Math.round(m / 60) }) : t('mo.day', { n: Math.round(m / 1440) })
}

export const GwIcon = ({ h }: { h?: GwHealth }) => <i className={`mo-gw mo-gw--${h ?? 'gone'}`} aria-label={t('mo.gateway')} title={t('mo.gateway')}>G</i>
export const NodeIcon = ({ s }: { s?: LiveState }) => <i className={`mo-nd mo-nd--${s ?? 'offline'}`} aria-label={t('mo.node')} title={t('mo.node')} />

/** Име на възел или гейт с различен знак и дума; гейтът казва и колко възела стоят зад него. */
export function Who({ n, id, gw, link = true }: { n?: MonNode; id: string; gw?: boolean; link?: boolean }) {
  const g = gw ?? !!n?.g
  const body = <>{g ? <GwIcon h={n?.g?.health} /> : <NodeIcon s={n?.state} />}<span>{n?.name ?? id}</span></>
  return link ? <Link to={`/${g ? 'gateways' : 'nodes'}/${encodeURIComponent(id)}`} className="mo-who" title={id}>{body}</Link> : <span className="mo-who" title={id}>{body}</span>
}

export function Star({ n, can, onDone }: { n: MonNode; can: boolean; onDone: () => Promise<void> }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const flip = async () => {
    setBusy(true)
    try { await api(`/v1/monitoring/favorites/${encodeURIComponent(n.id)}`, { method: 'PUT', body: JSON.stringify({ on: !n.fav }) }); await onDone(); toast.push('success', t(n.fav ? 'mo.fav_off' : 'mo.fav_on', { n: n.name })) }
    catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  const label = t(n.fav ? 'mo.fav_del' : 'mo.fav_add')
  return <button type="button" className={`mo-star${n.fav ? ' on' : ''}`} disabled={busy || !can} aria-pressed={!!n.fav} aria-label={label} title={label} onClick={(e) => { e.stopPropagation(); void flip() }}>{n.fav ? '★' : '☆'}</button>
}

export const SnrBar = ({ v }: { v: number | null | undefined }) => <b className="mo-snr" style={{ ['--c' as any]: snrVar(snrTone(v)) }}>{v == null ? t('mo.no_direct') : db(v)}</b>

export function SnrLegend() {
  return <p className="mo-leg">{(['good', 'fair', 'poor', 'bad'] as const).map((k) => <span key={k}><i style={{ background: snrVar(k) }} />{t(`mo.snr.${k}`)}</span>)}</p>
}
export function StateLegend() {
  return <p className="mo-leg">{(['online', 'idle', 'offline'] as const).map((k) => <span key={k}><NodeIcon s={k} />{t(`mo.st.${k}`)}: {t(`mo.st.${k}_t`)}</span>)}</p>
}

/** Пътят: Възел → Гейт → Мост → MeshGate. Първата отсечка е цветът на сигнала. */
export function PathLine({ node, via, net, by }: { node: MonNode | undefined; via: Via; net: MonNet; by: Map<string, MonNode> }) {
  const gw = by.get(via.gw), brs = (gw?.g?.bridges ?? []).map((id) => net.bridges.find((b) => b.id === id)).filter((b) => b && b.enabled)
  return (
    <div className="mo-path">
      <span className="mo-path__s"><Who n={node} id={node?.id ?? '?'} gw={false} /></span>
      <span className="mo-path__l" style={{ ['--c' as any]: snrVar(snrTone(via.snr)) }}><small>{via.snr != null ? db(via.snr) : t('mo.relayed')}</small></span>
      <span className="mo-path__s"><Who n={gw} id={via.gw} gw /></span>
      <span className="mo-path__l" />
      <span className="mo-path__s">{brs.length ? brs.map((b) => <Link key={b!.id} to={`/bridges/${b!.id}`} className="mo-who"><i className={`mo-br mo-br--${b!.health}`} /><span>{b!.name}</span></Link>) : <em>{t('mo.straight')}</em>}</span>
      <span className="mo-path__l" />
      <span className="mo-path__s mo-path__core">MeshGate</span>
      <span className="mo-path__n">{pk24(via.n)}</span>
    </div>)
}

/** Кои устройства: всички · моите · от MeshControl · предпочитани · избрани с отметки. */
export function GroupPick({ g, set, picked, setPicked, net }: { g: Group; set: (g: Group) => void; picked: Set<string>; setPicked: (s: Set<string>) => void; net?: MonNet }) {
  const [q, setQ] = useState('')
  const cnt = (k: Group) => (k === 'all' ? null : k === 'pick' ? picked.size : net?.groups[k] ?? 0)
  const list = useMemo(() => {
    const s = q.trim().toLowerCase()
    return (net?.nodes ?? []).filter((n) => picked.has(n.id) || (n.state !== 'offline' && (!s || `${n.name} ${n.id}`.toLowerCase().includes(s))))
      .sort((a, b) => Number(picked.has(b.id)) - Number(picked.has(a.id)) || Number(!!b.g) - Number(!!a.g) || b.n24 - a.n24).slice(0, 80)
  }, [net, q, picked])
  const flip = (id: string) => { const s = new Set(picked); if (s.has(id)) s.delete(id); else s.add(id); setPicked(s) }
  return (
    <div className="mo-groups">
      <div className="ui-tabs" role="group" aria-label={t('mo.g.title')}><span className="mo-lab">{t('mo.g.title')}<HelpQ text={t('mo.g.h')} /></span>
        {GROUPS.map((k) => <button key={k} type="button" className={g === k ? 'on' : ''} aria-pressed={g === k} onClick={() => set(k)}>{t(`mo.g.${k}`)}{cnt(k) != null && ` · ${cnt(k)}`}</button>)}</div>
      {(g === 'net' || g === 'mine' || g === 'suite' || g === 'fav') && cnt(g) === 0 && <p className="mo-note">{t(`mo.g.${g}_0`)}</p>}
      {g === 'pick' && <div className="mo-pick"><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('mo.g.search')} aria-label={t('mo.g.search')} />
        <div>{list.map((n) => <label key={n.id}><input type="checkbox" checked={picked.has(n.id)} onChange={() => flip(n.id)} /><Who n={n} id={n.id} link={false} /></label>)}</div></div>}
    </div>)
}
/** Групата тръгва от общия избор „Моята мрежа“ и го следва, когато той се смени. */
export const useGroup = () => { const sc = useScope(), [g, set] = useState<Group>(sc); useEffect(() => { set(sc) }, [sc]); const [picked, setPicked] = useState<Set<string>>(new Set()); return { g, set, picked, setPicked } }
