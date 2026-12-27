/* Етап 1 — точки на връзка: гейтове, локални мостове (софтуерите от комплекта) и
 * външни мостове в един списък, с ниво на доверие 0–7, акаунт, зона и трафик; картата
 * на точката със смяна на нивото („Запази“) и връзки към изходния екран. */
import { label as valLabel } from '../../../core/label'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../../api'
import { EntityChip, Glyph, Tip } from '../../../components/kit'
import { useToast } from '../../../components/ui'
import { entityColor } from '../../../core/colors'
import { liveStore, useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link, navigate, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Card, Kpi, PageTitle } from '../kit'
import { HelpQ, usePageGuide } from '../../_shared/help'
import { AdvicePanel } from '../../../components/Advisor'
import type { Owner } from '../../../core/net'
import type { Advice } from '../../../components/Advisor'
import { ago, num } from '../viz'
import './points.css'
import { FilterBar, PointFilters } from './PointFilters'
import { LevelPanel, RungMode, ZL } from './ZoneLadder'
import { GatewayChannels } from './CoreFilters'
import { LocalBridgeAccount, LocalBridgeNew } from './LocalBridge'
import type { Levels } from './ZoneLadder'
import { LearningCard, PointLearning } from './Learning'
import { NewAccount } from '../../_shared/net/Accounts'
import { OwnerBox } from '../../_shared/net/Gateways'
import { ChannelPick, LevelImpact, PointList } from '../../_shared/net/Points'

export type Endpoint = {
  id: string; kind: 'gateway' | 'local_bridge' | 'remote_bridge' | 'iot'; ref_id: string
  name: string | null; short_name: string | null
  trust_level: number; trust_default: number; trust_custom: boolean; trust_set_by: string | null; trust_set_at: string | null
  account: 'own' | 'common'; credential: string | null; zone: string; quarantine: string | null
  role: string | null; direction: string | null; enabled: boolean | null; product: string | null
  live: boolean | null; state: 'live' | 'idle' | 'silent' | 'unknown'; last_seen: string | null; packets_24h: number | null; channels_24h: number | null
  notes: string | null; created_at: string
  personal?: boolean; instance?: string | null
  filters?: { in: number; out: number; off: number; watch: number }
  owner?: Owner | null; read_all?: boolean
  radios?: { id: string; name: string | null; short_name: string | null; last_heard: string | null }[]
}
type ListData = { summary: { total: number; live: number; own_account: number; by_level: Record<string, number> }; endpoints: Endpoint[] }
type Card = Endpoint & {
  channels?: { channel: string; packets: number; last_ts: string }[]
  via_bridges?: { bridge_id: string | null; bridge: string | null; packets: number }[]
  gateways?: { gateway_id: string; name: string | null; packets: number }[]
}

const LEVELS = [1, 2, 3, 4, 5, 6, 7]
const route0Learn = () => new URLSearchParams(location.search).get('learn') || location.hash === '#learn'
/** „Как работи тази страница“ за Точки (и в Метро) */
export function usePointsGuide() {
  return usePageGuide('points', [
    { title: t('pt.g.what'), body: <p>{t('pt.g.what_b')}</p> },
    { title: t('pt.g.set'), steps: [t('pt.g.set1'), t('pt.g.set2'), t('pt.g.set3'), t('pt.g.set4')] },
    { title: t('pt.g.start'), steps: [t('pt.g.start1'), t('pt.g.start2'), t('pt.g.start3'), t('pt.g.start4')] },
    { title: t('pt.g.auto'), body: <><p>{t('pt.g.auto_b')}</p><p>{t('pt.active')}</p></> },
  ])
}
/** „Провери сега“ на съветника (и в Метро) */
export async function runAdvice() {
  try { await api('/v1/advisor/run', { method: 'POST' }); await liveStore.refresh('/v1/advisor') } catch { /* показва се при следващото опресняване */ }
}
export const isPointAdvice = (a: Advice) => a.kind.startsWith('pt_')

/** Цветът на нивото: зелено (много доверие) → червено/сиво (малко). */
export const levelColor = (lv: number) => ['var(--text-primary)', 'var(--status-success)', 'var(--status-success)', 'var(--status-info)',
  'var(--status-warning)', 'var(--status-danger)', 'var(--status-danger)', 'var(--status-danger)'][lv] ?? 'var(--text-muted)'

const colorKind = (e: Endpoint) => (e.kind === 'remote_bridge' ? 'bridge' : e.kind === 'gateway' ? 'gateway' : 'filter')
const label = (e: Endpoint) => e.name || e.ref_id
/** гейтът е „собствен“ само ако е в зона own (собствен акаунт); иначе е external */
export const kindLabel = (e: Endpoint) => t(e.kind === 'gateway' && e.zone === 'own' ? 'pt.kind.gateway_own' : `pt.kind.${e.kind}`)

export function LevelBadge({ lv, custom, by, def }: { lv: number; custom?: boolean; by?: string | null; def?: number }) {
  const body = (
    <span className="pt-lv" style={{ ['--lc' as any]: levelColor(lv) }} tabIndex={0}>
      <b>{lv}</b><span>{t(`pt.lv.${lv}`)}</span>{custom && <em>{t('pt.custom')}</em>}
    </span>
  )
  const tip = custom ? `${t(`pt.lv.d${lv}`)} ${t('pt.custom_hint', { u: by ?? '?', d: def ?? '?' })}` : t(`pt.lv.d${lv}`)
  return <Tip text={tip}>{body}</Tip>
}

function Account({ e }: { e: Endpoint }) {
  return (
    <Tip text={e.account === 'own' ? t('pt.acc.own_hint', { u: e.credential ?? '' }) : t('pt.acc.common_hint')}>
      <span className={`noc-tag ${e.account === 'own' ? 'noc-tag--ok' : ''}`} tabIndex={0}>{t(`pt.acc.${e.account}`)}</span>
    </Tip>
  )
}

/** LIVE · IDLE · SILENT · UNKNOWN — еднакви думи на двата езика; цветът и знакът носят същото. */
const ST_GLYPH = { live: 'online', idle: 'idle', silent: 'offline', unknown: 'idle' } as const
function State({ e }: { e: Endpoint }) {
  const st = e.state ?? (e.live == null ? 'unknown' : e.live ? 'live' : 'silent')
  return (
    <Tip text={t(`pt.st.${st}_hint`)}>
      <span className={`pt-st pt-st--${st}`} tabIndex={0}>{t(`pt.st.${st}`)}</span>
    </Tip>
  )
}

export function NocPoints({ me }: PageProps) {
  useLang()
  const q = useLive<ListData>('/v1/endpoints', { interval: 20_000 })
  const zq = useLive<Levels>(ZL, { interval: 30_000 })
  const route = useRoute()
  const [addGw, setAddGw] = useState(false)
  const [terms, setTerms] = useState(!!route0Learn())
  // нивото е в адреса (?level=4) — предложенията и връзките от картата водят право в него
  const lvq = Number(route.query.get('level'))
  const lv = lvq >= 1 && lvq <= 7 ? lvq : null
  const setLv = (x: number | null) => navigate(x == null ? '/points' : `/points?level=${x}`, { replace: true, keepScroll: true })
  const zl = (x: number) => zq.data?.levels.find((z) => z.level === x)
  const [text, setText] = useState('')
  const addP = route.query.get('add')          // /points?add=meshcontrol — от „Интеграции“, с готов избор на програмата
  const canAdd = can(me.perms, 'accounts', 'configure')
  const [adding, setAdding] = useState(!!addP && canAdd)
  useEffect(() => { if (addP && canAdd) setAdding(true) }, [addP, canAdd])
  const all = q.data?.endpoints ?? []
  const sm = q.data?.summary
  const guide = usePointsGuide()
  return (
    <div className="noc-col">
      <PageTitle title={<>{t('pt.title')} {guide.button}</>} sub={t('pt.sub')}
        />
      {q.error && !q.data && <div className="noc-empty noc-err">{q.error.message}</div>}
      {guide.panel}
      {adding && <LocalBridgeNew key={addP ?? ''} product0={addP ?? undefined} onClose={() => { setAdding(false); void q.refresh() }} />}
      {addGw && <Card title={t('nt.acc.new')} sub={t('nt.pt.new_sub')}><NewAccount onDone={() => { setAddGw(false); void q.refresh() }} /></Card>}
      <Card title={t('pt.list')} sub={sm ? t('nt.pt.sum', { n: sm.total, l: sm.live, o: sm.own_account }) : ''} hint={t('pt.list_hint')}
        actions={canAdd ? <><button type="button" className="noc-act noc-act--primary" onClick={() => setAddGw(!addGw)}>+ {t('noc.gateway')}</button><Link to="/bridges?add=1" className="noc-act">+ Bridge</Link>{!adding && <Tip text={t('lb.new_btn_h')}><button type="button" className="noc-act" onClick={() => setAdding(true)}>{t('lb.new_btn')}</button></Tip>}</> : undefined}>
        <div className="pt-thin" role="group" aria-label={t('pt.ladder')}>{LEVELS.map((x) => (
          <Tip key={x} text={t(`pt.lv.d${x}`)}><button type="button" className={lv === x ? 'on' : ''} style={{ ['--lc' as any]: levelColor(x) }} onClick={() => setLv(lv === x ? null : x)} aria-pressed={lv === x}><b>{x}</b> {t(`pt.lv.${x}`)} <i>{num(sm?.by_level[String(x)] ?? 0)}</i><RungMode z={zl(x)} /></button></Tip>))}</div>
        {lv != null && zl(lv) && <><LevelPanel z={zl(lv)!} me={me} watchH={zq.data?.watch_min_h ?? 24} color={levelColor(lv)} /><LevelImpact level={lv} /></>}
        {q.data ? <PointList me={me} eps={all} level={lv} text={text} onText={setText} /> : <div className="noc-empty">{t('noc.loading')}</div>}
      </Card>
      <Card title={t('pt.adv.title')} sub={t('pt.adv.sub')} hint={t('pt.adv.hint')}
        actions={can(me.perms, 'dashboard', 'configure') ? <button type="button" className="noc-act" onClick={() => void runAdvice()}>{t('pt.adv.run')}</button> : undefined}>
        <AdvicePanel me={me} max={6} only={isPointAdvice} empty={t('pt.adv.none')} footer={t('pt.adv.footer')} />
      </Card>
      <Card id="known" title={t('nt.ch.title')} sub={t('nt.ch.sub')}><ChannelPick me={me} /></Card>
      {can(me.perms, 'zones', 'view') && (
        <Card title={t('nt.pt.terms')} sub={t('nt.pt.terms_sub')} actions={<button type="button" className="noc-act" aria-expanded={terms} onClick={() => setTerms(!terms)}>{t(terms ? 'nt.hide' : 'nt.show')}</button>}>{terms && <LearningCard me={me} />}</Card>)}
    </div>
  )
}

function Field({ k, children }: { k: string; children: React.ReactNode }) {
  return <div className="pt-f"><span>{t(k)}<HelpQ text={t(`${k}_h`)} /></span><b>{children}</b></div>
}

/** Предложенията, които засягат тази точка (по id в действието или по гейта/моста). */
function AdviceForPoint({ me, id }: { me: PageProps['me']; id: string }) {
  const only = (a: Advice) => a.kind.startsWith('pt_') && JSON.stringify(a.action).includes(id)
  return <Card title={t('pt.adv.card')} hint={t('pt.adv.hint')}><AdvicePanel me={me} max={4} only={only} empty={t('pt.adv.none_one')} footer={t('pt.adv.footer')} /></Card>
}

export function NocPoint({ me, params, top }: PageProps & { /** рисунка на облика над картата */ top?: (level: number) => ReactNode }) {
  useLang()
  const toast = useToast()
  const id = params.id
  const q = useLive<Card>(`/v1/endpoints/${encodeURIComponent(id)}`, { interval: 20_000 })
  const e = q.data
  const [pick, setPick] = useState<number | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const canEdit = can(me.perms, 'zones', 'configure')
  const guide = usePageGuide('point', [
    { title: t('pt.g.card_level'), body: <p>{t('pt.g.card_level_b')}</p> },
    { title: t('pt.g.card_how'), steps: [t('pt.g.card_how1'), t('pt.g.card_how2'), t('pt.g.card_how3')] },
    { title: t('pt.g.card_f'), body: <p>{t('pt.g.card_f_b')}</p> },
    { title: t('pt.g.auto'), body: <><p>{t('pt.g.card_auto_b')}</p><p>{t('pt.active')}</p></> },
  ], t('pt.g.card_title'))
  if (q.error && !e) return <div className="noc-empty noc-err">{t('pt.notfound')} <Link to="/points">{t('pt.back')}</Link></div>
  if (!e) return <div className="noc-empty">…</div>
  const chosen = pick ?? e.trust_level
  async function patch(body: object, ok: string) {
    setBusy(true)
    try { await api(`/v1/endpoints/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(body) }); toast.push('success', ok); setPick(null); setNote(null); await q.refresh() }
    catch (err: any) { toast.push('danger', err.message) }
    finally { setBusy(false) }
  }
  const src = e.kind === 'gateway' ? { to: `/gateways/${encodeURIComponent(e.ref_id)}`, k: 'pt.src.gateway' }
    : e.kind === 'remote_bridge' ? { to: `/bridges/${encodeURIComponent(e.ref_id)}`, k: 'pt.src.bridge' }
    : { to: '/broker', k: 'pt.src.broker' }
  return (
    <div className="noc-col">
      <div className="noc-bhead" style={{ ['--c' as any]: entityColor(colorKind(e), e.ref_id) }}>
        <Link to="/points" className="noc-link">← {t('pt.back')}</Link>
        <h1><i />{label(e)}</h1>
        {guide.button}
        <LevelBadge lv={e.trust_level} custom={e.trust_custom} by={e.trust_set_by} def={e.trust_default} />
        <span className="noc-tag">{kindLabel(e)}</span>
        <Account e={e} />
        <State e={e} />
        <span className="noc-sp" />
        <Link to={src.to} className="noc-act">{t(src.k)} →</Link>
      </div>
      {guide.panel}
      {top?.(e.trust_level)}
      <AdviceForPoint me={me} id={e.id} />
      {e.kind !== 'local_bridge' && canEdit && can(me.perms, 'accounts', 'configure') && <Card title={t('nt.own.q')} sub={t('nt.own.h')}><OwnerBox ep={{ ...e, owner: e.owner ?? null, read_all: !!e.read_all }} name={label(e)} onClose={() => void q.refresh()} /></Card>}
      <div className="noc-grid noc-g21">
        <Card title={t('pt.trust.title')} sub={t('pt.trust.sub')} hint={t('pt.ladder_hint')}>
          <div className="pt-pick" role="radiogroup" aria-label={t('pt.trust.title')}>
            {LEVELS.map((x) => (
              <button key={x} type="button" role="radio" aria-checked={chosen === x} disabled={!canEdit || busy}
                className={`pt-opt ${chosen === x ? 'on' : ''}`} style={{ ['--lc' as any]: levelColor(x) }} onClick={() => setPick(x)}>
                <b>{x}</b>
                <span><strong>{t(`pt.lv.${x}`)}</strong>{e.trust_level === x && <em>{t('pt.trust.now')}</em>}{e.trust_default === x && <em className="sug">{t('pt.trust.suggested')}</em>}<small>{t(`pt.lv.d${x}`)}</small></span>
              </button>
            ))}
          </div>
          {chosen !== e.trust_level && (
            <div className="pt-preview">
              <b>{t('pt.prev.title', { a: e.trust_level, b: chosen })}</b>
              <span>{t(chosen < e.trust_level ? 'pt.prev.up' : 'pt.prev.down')}</span>
              {chosen <= 3 && e.account === 'common' && <span className="pt-warn">⚠ {t('pt.prev.no_account')}</span>}
              <span>{t('pt.prev.now')}</span>
              <span>{t('fz.prev_level', { l: chosen })}</span>
            </div>
          )}
          {canEdit ? (
            <div className="pt-actions">
              <button type="button" className="noc-act noc-act--primary" disabled={busy || chosen === e.trust_level}
                onClick={() => patch({ trust_level: chosen }, t('pt.trust.saved', { l: `${chosen} · ${t(`pt.lv.${chosen}`)}` }))}>{t('pt.trust.save')}</button>
              {e.trust_custom && <button type="button" className="noc-act" disabled={busy}
                onClick={() => patch({ reset_trust: true }, t('pt.trust.reset_done'))}>{t('pt.trust.reset', { d: e.trust_default })}</button>}
            </div>
          ) : <div className="noc-empty">{t('pt.trust.ro')}</div>}
        </Card>
        <Card title={t('pt.src.title')} hint={t('pt.src.hint')} sub={t('pt.src.sub')}>
          <div className="pt-fields">
            <Field k="pt.f.zone"><span className="noc-tag">{valLabel('zone', e.zone)}</span></Field>
            <Field k="pt.f.account">{e.account === 'own' ? <code>{e.credential}</code> : t('pt.acc.common')}</Field>
            {e.role && <Field k="pt.f.role">{e.role}</Field>}
            {e.direction && <Field k="pt.f.direction">{e.direction}</Field>}
            {e.quarantine && <Field k="pt.f.quarantine">{valLabel('quar', e.quarantine)}</Field>}
            {e.packets_24h != null && <Field k="pt.f.packets">{num(e.packets_24h)}</Field>}
            <Field k="pt.f.last">{e.last_seen ? ago(e.last_seen) : t('pt.na')}</Field>
          </div>
          <Link to={src.to} className="noc-act pt-src">{t(src.k)} →</Link>
        </Card>
      </div>
      <PointLearning id={e.id} me={me} />
      {e.kind === 'local_bridge' && <LocalBridgeAccount id={e.id} me={me} personal={!!e.personal} credential={e.credential} />}
      {e.kind === 'local_bridge' && (
        <Card title={t('pt.radios.title')} hint={t('pt.radios.hint')} sub={t('pt.radios.sub')}>
          {(e.radios ?? []).length === 0 ? <div className="noc-empty">{t('pt.radios.none')}</div> : (
            <table className="noc-table"><tbody>{(e.radios ?? []).map((r) => (
              <tr key={r.id}><td><EntityChip kind="node" id={r.id} name={r.name} /></td>
                <td className="r">{t('pt.radios.last')} {r.last_heard ? ago(r.last_heard) : t('pt.na')}</td></tr>
            ))}</tbody></table>
          )}
        </Card>
      )}
      <PointFilters id={e.id} me={me} />
      {e.kind === 'gateway' && (
        <div className="noc-grid noc-g2">
          <GatewayChannels gw={e.ref_id} name={e.name} channels={e.channels ?? []} me={me} />
          <Card title={t('pt.via.title')} hint={t('pt.via.hint')} sub={t('pt.via.sub')}>
            {(e.via_bridges ?? []).length === 0 ? <div className="noc-empty">{t('pt.no_traffic')}</div> : (
              <table className="noc-table"><tbody>{(e.via_bridges ?? []).map((v) => (
                <tr key={v.bridge_id ?? 'direct'}><td>{v.bridge_id ? <Link to={`/bridges/${encodeURIComponent(v.bridge_id)}`} className="noc-link">{v.bridge ?? v.bridge_id}</Link> : t('pt.via.direct')}</td><td className="r">{num(v.packets)}</td></tr>
              ))}</tbody></table>
            )}
          </Card>
        </div>
      )}
      {e.kind === 'remote_bridge' && (
        <Card title={t('pt.gws.title')} hint={t('pt.gws.hint')} sub={t('pt.gws.sub')}>
          {(e.gateways ?? []).length === 0 ? <div className="noc-empty">{t('pt.no_traffic')}</div> : (
            <table className="noc-table"><tbody>{(e.gateways ?? []).map((g) => (
              <tr key={g.gateway_id}><td><EntityChip kind="gateway" id={g.gateway_id} name={g.name} /></td><td className="r">{num(g.packets)}</td></tr>
            ))}</tbody></table>
          )}
        </Card>
      )}
      <Card title={t('pt.note.title')} hint={t('pt.note.hint')}>
        <textarea className="pt-notes" value={note ?? e.notes ?? ''} placeholder={t('pt.note.ph')} disabled={!canEdit || busy} maxLength={500}
          onChange={(x) => setNote(x.target.value)} rows={3} />
        {canEdit && <div className="pt-actions"><button type="button" className="noc-act noc-act--primary" disabled={busy || note == null || note === (e.notes ?? '')}
          onClick={() => patch({ notes: note }, t('ui.saved'))}>{t('pt.note.save')}</button></div>}
      </Card>
    </div>
  )
}
