/* Гейтове — ЕДИН екран за NOC и Метро (събира петте стари: уау-ът на „Неон“ — орбитите и лентата „през колко моста“;
 * попадението на „Тишина“ — изречението-история и групите по доверие × мостове; подредбата на „Суис“ — числа → матрица → списък,
 * период, филтри, „покажи всички“). Една логика и едни и същи числа; рамката (карта, заглавие) идва от облика през `ui`,
 * стилът — от variant. Само токени (нула hex), шрифт 13 px; всяко число се обяснява; имената минават през резолвера. */
import { useEffect, useMemo, useState } from 'react'
import type { ComponentType, ReactNode } from 'react'
import { EntityChip, Tip, VizSwitch } from '../../../components/kit'
import { FilterButton } from '../../../components/FilterModal'
import { ScoreBreakdown, scoreColor } from '../../../components/GwScore'
import { QuarantineButton, useQuarantineMap } from '../../../components/Quarantine'
import { can } from '../../../core/perms'
import WizardPanel from '../../../components/WizardPanel'
import { entityColor, hash32 } from '../../../core/colors'
import { useLive } from '../../../core/live'
import { navigate, useRoute } from '../../../core/router'
import { getPrefs, setPref } from '../../../core/prefs'
import { t, useLang } from '../../../i18n'
import { useNodeTitle } from '../../../names'
import type { MBridge, MGateway, Matrix } from '../../noc/data'
import type { PageProps } from '../../types'
import { useZoneOfGateway } from '../pano/data'
import { ago, num, pct, short, useSize } from '../pano/util'
import './gateways.css'

export interface GuUi {
  Panel: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode; className?: string; hint?: string; children?: ReactNode }>
  Head: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode }>
}

type Fk = 'all' | 'unique' | 'one' | 'two' | 'three' | 'multi' | 'lost' | 'rer' | 'unknown' | 'low' | 'silent' | 'direct'
// само от връзка (без постоянен чип): multi — 2+ моста; lost/rer — като „Затвори линията“ в Метро, т.е. пътищата
// се броят ЗАЕДНО с „директно“ (lost = единствен път, rer = още поне един път)
const LINK_ONLY: Fk[] = ['multi', 'lost', 'rer', 'direct']
const paths = (g: MGateway) => Object.keys(g.cells).length
type Trust = 'trusted' | 'observed' | 'unknown'
const PICKS: Fk[] = ['all', 'unique', 'one', 'two', 'three', 'unknown', 'low', 'silent']
const HOURS = [6, 24, 48, 168]
const LOW = 30
const SHOW = 26
const vias = (g: MGateway) => Object.keys(g.cells).filter((k) => k !== 'direct').length
const bcol = (b: MBridge) => (b.direct ? 'var(--text-muted)' : entityColor('bridge', b.id))
const trustOf = (g: MGateway): Trust => (g.trust === 'trusted' ? 'trusted' : g.trust === 'observed' ? 'observed' : 'unknown')
const tcol = (k: string) => (k === 'trusted' ? 'var(--status-success)' : k === 'observed' ? 'var(--status-warning)' : 'var(--status-danger)')
const lsGet = (k: string, d: number) => { try { const v = Number(localStorage.getItem(k)); return v > 0 ? v : d } catch { return d } }
const hLabel = (h: number) => (h === 168 ? t('gwu.week') : t('gwu.hours', { n: h }))

function pickFn(pk: Fk) {
  return (g: MGateway): boolean => {
    if (pk === 'all') return true
    if (pk === 'unique') return g.uniqueness >= 0.5
    if (pk === 'one') return vias(g) === 1
    if (pk === 'two') return vias(g) === 2
    if (pk === 'three') return vias(g) >= 3
    if (pk === 'multi') return vias(g) >= 2
    if (pk === 'lost') return paths(g) === 1
    if (pk === 'rer') return paths(g) >= 2
    if (pk === 'unknown') return trustOf(g) === 'unknown'
    if (pk === 'low') return g.score != null && g.score < LOW
    return pk === 'direct' ? vias(g) === 0 : !g.last_heard || Date.now() - Date.parse(g.last_heard) > 1800e3
  }
}

export default function GatewaysScreen({ me, ui, variant, onHover, onSelect, after }: Pick<PageProps, 'me'> & { ui: GuUi; variant: 'noc' | 'sp'; onHover?: (id: string | null) => void; onSelect?: (id: string | null) => void; after?: ReactNode }) {
  useLang()
  const { Panel, Head } = ui
  const [hours, setHours] = useState(() => lsGet('gu-hours', 24))
  const setH = (h: number) => { setHours(h); try { localStorage.setItem('gu-hours', String(h)) } catch { /* няма storage */ } }
  const m = useLive<Matrix>(`/v1/gateways/matrix?hours=${hours}`, { interval: 15_000 })
  const qm = useQuarantineMap()
  const zog = useZoneOfGateway()
  const nameOf = useNodeTitle()
  const [pk, setPk] = useState<Fk>('all')
  const [fb, setFb] = useState<string | null>(null)
  const [tf, setTf] = useState<Trust | null>(null)
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<string | null>(null)
  const [hov, setHov] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  const d = m.data
  const gws = d?.gateways ?? []
  const bridges = d?.bridges ?? []
  const sm = d?.summary
  const nm = (g: MGateway) => nameOf(g.gateway_id, g.name)
  const quar = (g: MGateway) => qm[g.gateway_id.toLowerCase()]

  useEffect(() => { onHover?.(hov) }, [hov]) // eslint-disable-line react-hooks/exhaustive-deps
  // Връзки отвън: /gateways?view=table|orbit|groups|heat (list = table) · ?pk=<филтър> (interchange = multi)
  // · ?bridge=<мост|direct> · ?gw=<гейт>. Преди адресът се пренебрегваше — линкът „прекачване“ показваше всички.
  const { query } = useRoute()
  const qk = query.toString()
  useEffect(() => {
    const v = query.get('view')
    const view = v === 'list' ? 'table' : v === 'interchange' ? null : v
    if (view && ['orbit', 'groups', 'heat', 'table'].includes(view)) { const p = getPrefs(); if (p.viz?.['gu-view'] !== view) void setPref({ viz: { ...p.viz, 'gu-view': view } }) }
    // параметър, който липсва в новия адрес, връща филтъра в начално положение (иначе „Гейтове“ от менюто
    // оставя стария филтър от предната връзка — същият път, компонентът не се пресъздава)
    const k = query.get('pk') ?? (v === 'interchange' ? 'multi' : v === 'unknown' ? 'unknown' : null)
    setPk(k && (PICKS as string[]).concat(LINK_ONLY).includes(k) ? (k as Fk) : 'all')
    setFb(query.get('bridge'))
    setSel(query.get('gw'))
    // ?h= — периодът на числото, от което идва връзката (иначе „96 гейта за 24 ч“ отваря списък за 7 дни);
    // не се запомня като избор на потребителя
    const h = Number(query.get('h')); if (HOURS.includes(h)) setHours(h)
  }, [qk]) // eslint-disable-line react-hooks/exhaustive-deps
  const choose = (id: string | null) => { setSel(id); onSelect?.(id) }

  const counts = useMemo(() => {
    const c: Record<Fk, number> = { all: gws.length, unique: 0, one: 0, two: 0, three: 0, multi: 0, lost: 0, rer: 0, unknown: 0, low: 0, silent: 0, direct: 0 }
    ;(['unique', 'one', 'two', 'three', 'multi', 'lost', 'rer', 'unknown', 'low', 'silent', 'direct'] as Fk[]).forEach((k) => { c[k] = gws.filter(pickFn(k)).length })
    return c
  }, [gws])
  // база за „групите“: всичко освен филтъра по доверие/мост (иначе таблицата би се самоизключвала)
  const base = useMemo(() => {
    const ql = q.trim().toLowerCase()
    const pf = pickFn(pk)
    return gws.filter((g) => pf(g) && (!ql || nm(g).toLowerCase().includes(ql) || g.gateway_id.toLowerCase().includes(ql)))
  }, [gws, pk, q, nameOf]) // eslint-disable-line react-hooks/exhaustive-deps
  const list = useMemo(() => base.filter((g) => (!fb || g.cells[fb]) && (!tf || trustOf(g) === tf)).sort((a, b) => b.total.packets - a.total.packets), [base, fb, tf])
  const act = hov ?? sel
  const ag = (act ? gws.find((g) => g.gateway_id === act) : null) ?? list[0] ?? null
  const isTop = !act
  const reset = () => { setPk('all'); setFb(null); setTf(null); setQ('') }
  const filtered = pk !== 'all' || fb || tf || q

  const story = sm && (
    <Tip text={t('gwu.story_tip')}><span tabIndex={0}>{t('gwu.story', { n: sm.gateways, h: hLabel(hours), one: counts.one, unk: counts.unknown, low: counts.low })}</span></Tip>
  )

  return (
    <div className={`gu gu--${variant}`}>
      <Head title={t('gwu.title')} sub={story ?? t('gwu.sub')} actions={(
        <div className="gu-act">
          <div className="gu-seg" role="group" aria-label={t('gwu.period')}>
            {HOURS.map((h) => <Tip key={h} text={t('gwu.period_h', { h: hLabel(h) })}><button type="button" className={h === hours ? 'on' : ''} aria-pressed={h === hours} onClick={() => setH(h)}>{hLabel(h)}</button></Tip>)}
          </div>
          <input className="gu-search" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('gwu.search')} aria-label={t('gwu.search')} />
        </div>
      )} />
      {d && gws.length === 0 && <Panel title={t('wiz.gateway.title')} sub={t('wiz.sub')}><WizardPanel kind="gateway" title={false} /></Panel>}

      <div className="gu-top">
        <div className="gu-stats" role="group" aria-label={t('gwu.k.title')}>
          <Stat l={t('gwu.k.gateways')} v={sm?.gateways ?? '—'} h={t('gwu.k.gateways_h')} onClick={reset} />
          <Stat l={t('gwu.k.packets')} v={short(d?.totals.packets)} h={t('gwu.k.packets_h')} onClick={() => navigate('/packets')} />
          <Stat l={t('gwu.k.unique')} v={short(d?.totals.unique_pkts)} c="var(--status-info)" h={t('gwu.k.unique_h')} onClick={() => setPk(pk === 'unique' ? 'all' : 'unique')} />
          <Stat l={t('gwu.k.first')} v={pct(d?.totals.first_win_pct)} c="var(--status-success)" h={t('noc.gw.first_hint')} />
          <Stat l={t('gwu.k.dups')} v={short(d?.totals.dup_copies)} c="var(--status-warning)" h={t('noc.gw.dups_hint')} />
        </div>
        {sm && <ViaBar sm={sm} pk={pk} setPk={setPk} />}
      </div>

      <div className="gu-pick" role="group" aria-label={t('gwu.focus')}>
        {PICKS.map((k) => (
          <Tip key={k} text={t(`gwu.f.${k}_h`)}><button type="button" className={`gu-chip${pk === k ? ' on' : ''}`} aria-pressed={pk === k} onClick={() => setPk(k)}>{t(`gwu.f.${k}`)}<b>{counts[k]}</b></button></Tip>
        ))}
        <span className="gu-sep" />
        {bridges.map((b) => (
          <Tip key={b.id} text={b.direct ? t('gwu.direct_h', { g: b.gateways }) : t('gwu.bridge_h', { b: b.name, g: b.gateways, o: b.only_here })}><button type="button" className={`gu-chip gu-chip--br${fb === b.id ? ' on' : ''}`} style={{ ['--c' as string]: bcol(b) }} aria-pressed={fb === b.id} onClick={() => setFb(fb === b.id ? null : b.id)}><i />{b.direct ? t('noc.direct') : b.name}</button></Tip>
        ))}
        {LINK_ONLY.includes(pk) && <span className="gu-chip on">{t(`gwu.f.${pk}`)}<b>{counts[pk]}</b></span>}
        <span className="gu-fb"><FilterButton context={{ gw_score_lt: LOW }} me={me} label={`⛔ ${t('gws.filter_low')}`} small /></span>
        <Tip text={t('gwu.shown_h')}><span className="gu-n" tabIndex={0}>{t('gwu.shown', { n: list.length, m: gws.length })}</span></Tip>
        {filtered && <button type="button" className="gu-chip" onClick={reset}>{t('gwu.reset')}</button>}
      </div>

      <div className="gu-main">
        <Panel title={t('gwu.v.title')} sub={t('gwu.v.sub')} hint={t('gwu.v.hint')} className="gu-map">
          <VizSwitch id="gu-view" defaultView="orbit" views={[
            { id: 'orbit', label: t('gwu.v.orbit'), render: () => (list.length ? <Orbit list={list} bridges={bridges} fb={fb} setFb={setFb} act={act} sel={sel} setHov={setHov} choose={choose} nm={nm} /> : <Empty />) },
            { id: 'groups', label: t('gwu.v.groups'), render: () => <Groups base={base} bridges={bridges} fb={fb} tf={tf} setFb={setFb} setTf={setTf} /> },
            { id: 'heat', label: t('gwu.v.heat'), render: () => (list.length ? <Heat list={list} bridges={bridges} all={all} setAll={setAll} act={act} setHov={setHov} choose={choose} nm={nm} /> : <Empty />) },
            { id: 'table', label: t('gwu.v.table'), render: () => (list.length ? <Table list={list} me={me} zog={zog} act={act} setHov={setHov} choose={choose} nm={nm} /> : <Empty />) },
          ]} />
        </Panel>
        <div className="gu-side">
          <Panel title={t('gwu.d.title')} className="gu-detail">
            <Detail g={ag} bridges={bridges} zog={zog} nm={ag ? nm(ag) : ''} quar={ag ? quar(ag) : undefined} me={me} pinned={!!sel && !hov} top={isTop} />
          </Panel>
          <Panel title={t('gwu.l.title')} sub={t('gwu.l.sub')} className="gu-listp">
            <div className="gu-list" role="list">
              {list.slice(0, all ? list.length : SHOW).map((g) => (
                <Row key={g.gateway_id} g={g} bridges={bridges} on={act === g.gateway_id} q={quar(g)} nm={nm(g)} setHov={setHov} choose={choose} sel={sel} max={list[0]?.total.packets ?? 1} />
              ))}
              {list.length > SHOW && <button type="button" className="gu-more" onClick={() => setAll(!all)}>{all ? t('gwu.l.less') : t('gwu.l.more', { n: list.length - SHOW })}</button>}
              {!list.length && <Empty />}
            </div>
          </Panel>
        </div>
      </div>

      {after}
    </div>
  )
}

const Empty = () => <div className="gu-empty">{t('gwu.l.empty')}</div>

function Stat({ l, v, c, h, onClick }: { l: string; v: ReactNode; c?: string; h: string; onClick?: () => void }) {
  return (
    <Tip text={h}>
      {onClick
        ? <button type="button" className="gu-stat" style={c ? { ['--c' as string]: c } : undefined} onClick={onClick}><span>{l}</span><b>{v}</b></button>
        : <div className="gu-stat gu-stat--static" tabIndex={0} style={c ? { ['--c' as string]: c } : undefined}><span>{l}</span><b>{v}</b></div>}
    </Tip>
  )
}

/** лента „през колко моста е чут гейтът“: пропорционална, всеки сегмент е филтър (идея от „Неон“) */
function ViaBar({ sm, pk, setPk }: { sm: Matrix['summary']; pk: Fk; setPk: (p: Fk) => void }) {
  const segs: { k: Fk; n: number; c: string; l: string; kk: string }[] = [
    { k: 'direct', n: sm.direct_only, c: 'var(--text-muted)', l: t('gwu.via0'), kk: '0' },
    { k: 'one', n: sm.via_1, c: 'var(--status-warning)', l: t('gwu.via1'), kk: '1' },
    { k: 'two', n: sm.via_2, c: 'var(--status-info)', l: t('gwu.via2'), kk: '2' },
    { k: 'three', n: sm.via_3plus, c: 'var(--status-success)', l: t('gwu.via3'), kk: '3+' },
  ]
  const tot = Math.max(1, segs.reduce((a, x) => a + x.n, 0))
  return (
    <div className="gu-via" role="group" aria-label={t('gwu.via_title')}>
      <Tip text={t('gwu.via_sub')}><span className="gu-via__t" tabIndex={0}>{t('gwu.via_title')}</span></Tip>
      <div className="gu-via__bar">
        {segs.map((x) => (
          <Tip key={x.kk} text={t('gwu.via_h', { n: x.n, l: x.l })}>
            <button type="button" className={pk === x.k ? 'on' : ''} style={{ flex: Math.max(0.12, x.n / tot), ['--c' as string]: x.c }} onClick={() => setPk(pk === x.k ? 'all' : x.k)}><b>{x.n}</b><span>{x.l}</span></button>
          </Tip>
        ))}
      </div>
    </div>
  )
}

type Hp = { choose: (id: string | null) => void; setHov: (id: string | null) => void; nm: (g: MGateway) => string; act: string | null }

/** „Орбити“ (Неон): мостовете са на пръстен, гейтовете — точки; колкото повече моста го чуват, толкова по-навътре е */
function Orbit({ list, bridges, fb, setFb, act, sel, setHov, choose, nm }: Hp & { list: MGateway[]; bridges: MBridge[]; fb: string | null; setFb: (id: string | null) => void; sel: string | null }) {
  const [ref, sz] = useSize<HTMLDivElement>(300)
  const w = Math.max(360, sz.w), h = Math.max(300, sz.h), cx = w / 2, cy = h / 2
  const R = Math.max(80, Math.min(cx - 140, cy - 46))
  const ang = (i: number) => -Math.PI / 2 + (i / Math.max(1, bridges.length)) * Math.PI * 2
  const bpos = bridges.map((b, i) => ({ b, a: ang(i), x: cx + R * 1.04 * Math.cos(ang(i)), y: cy + R * 1.04 * Math.sin(ang(i)) }))
  const maxP = Math.max(1, ...list.map((g) => g.total.packets))
  const raw = list.map((g) => {
    const ids = Object.keys(g.cells).filter((id) => bpos.some((p) => p.b.id === id))
    const via = Math.max(1, ids.length)
    let sx = 0, sy = 0, tw = 0
    ids.forEach((id) => { const p = bpos.find((o) => o.b.id === id)!; const wg = Math.sqrt(g.cells[id].packets + 1); sx += Math.cos(p.a) * wg; sy += Math.sin(p.a) * wg; tw += wg })
    return { g, ids, via, a: tw ? Math.atan2(sy, sx) : 0, key: `${via >= 3 ? 3 : via}|${[...ids].sort().join(',')}` }
  })
  // гейтове със същия път се разпръскват по дъга и по три слоя, за да не се слепват
  const grp = new Map<string, number>(); raw.forEach((o) => grp.set(o.key, (grp.get(o.key) ?? 0) + 1))
  const seen = new Map<string, number>()
  const dots = raw.map((o) => {
    const i = seen.get(o.key) ?? 0; seen.set(o.key, i + 1); const n = grp.get(o.key)!
    const a = o.a + (i - (n - 1) / 2) * Math.min(0.14, 1.1 / n)
    const base = o.via >= 3 ? 0.3 : o.via === 2 ? 0.58 : 0.84
    const r = R * (base + ((i % 3) - 1) * 0.055)
    return { g: o.g, ids: o.ids, x: cx + r * Math.cos(a), y: cy + r * Math.sin(a), s: 3.5 + 6 * Math.sqrt(o.g.total.packets / maxP) }
  })
  const top = new Set([...list].sort((a, b) => b.total.packets - a.total.packets).slice(0, 1).map((g) => g.gateway_id))
  const lit = (o: { g: MGateway; ids: string[] }) => (!fb && !act) || (fb != null && o.ids.includes(fb)) || act === o.g.gateway_id
  const rings = [{ k: 0.3, l: t('gwu.ring3') }, { k: 0.58, l: t('gwu.ring2') }, { k: 0.84, l: t('gwu.ring1') }]
  return (
    <div ref={ref} className="gu-orbit">
      <svg width={w} height={h} role="group" aria-label={t('gwu.v.orbit')}>
        {rings.map((r) => <g key={r.k}><circle cx={cx} cy={cy} r={R * r.k} fill="none" stroke="var(--border-default)" strokeDasharray="3 6" /><text x={cx + 6} y={cy - R * r.k + 12} className="gu-svgt gu-svgt--n">{r.l}</text></g>)}
        {dots.filter(lit).flatMap((o) => o.ids.map((id) => { const p = bpos.find((q) => q.b.id === id)!; const on = !!(fb || act); return <line key={o.g.gateway_id + id} x1={o.x} y1={o.y} x2={p.x} y2={p.y} stroke={bcol(p.b)} strokeWidth={on ? 1.8 : 1} opacity={on ? 0.8 : 0.22} /> }))}
        <circle cx={cx} cy={cy} r={16} fill="var(--bg-surface)" stroke="var(--accent-primary)" strokeWidth={2} /><text x={cx} y={cy + 4} textAnchor="middle" className="gu-svgt gu-svgt--c">MG</text>
        {dots.map((o) => (
          <g key={o.g.gateway_id} className="gu-od" opacity={lit(o) ? 1 : 0.16} tabIndex={0} role="button" aria-label={nm(o.g)} aria-pressed={sel === o.g.gateway_id}
             onMouseEnter={() => setHov(o.g.gateway_id)} onMouseLeave={() => setHov(null)} onFocus={() => setHov(o.g.gateway_id)} onBlur={() => setHov(null)}
             onClick={() => choose(sel === o.g.gateway_id ? null : o.g.gateway_id)} onDoubleClick={() => navigate(`/gateways/${encodeURIComponent(o.g.gateway_id)}`)}
             onKeyDown={(e) => { if (e.key === 'Enter') choose(sel === o.g.gateway_id ? null : o.g.gateway_id) }}>
            <circle cx={o.x} cy={o.y} r={o.s + 6} fill="transparent" />
            <circle cx={o.x} cy={o.y} r={o.s} fill={trustOf(o.g) === 'unknown' ? 'var(--bg-canvas)' : tcol(trustOf(o.g))} stroke={sel === o.g.gateway_id ? 'var(--accent-primary)' : trustOf(o.g) === 'unknown' ? 'var(--status-danger)' : 'var(--bg-canvas)'} strokeWidth={sel === o.g.gateway_id ? 3 : trustOf(o.g) === 'unknown' ? 2.5 : 1.2} />
            {(top.has(o.g.gateway_id) || act === o.g.gateway_id) && lit(o) && <text x={o.x} y={o.y - o.s - 5} textAnchor="middle" className="gu-svgt gu-svgt--n">{nm(o.g).length > 20 ? `${nm(o.g).slice(0, 19)}…` : nm(o.g)}</text>}
          </g>
        ))}
        {bpos.map((p) => {
          const c = Math.cos(p.a), anchor = c > 0.35 ? 'start' : c < -0.35 ? 'end' : 'middle'
          const lx = p.x + (anchor === 'start' ? 22 : anchor === 'end' ? -22 : 0), ly = p.y + (anchor === 'middle' ? (Math.sin(p.a) > 0 ? 34 : -24) : 4)
          return (
            <g key={p.b.id} className="gu-bn" tabIndex={0} role="button" aria-pressed={fb === p.b.id} aria-label={p.b.name} onClick={() => !p.b.direct && setFb(fb === p.b.id ? null : p.b.id)} onKeyDown={(e) => { if (e.key === 'Enter') setFb(fb === p.b.id ? null : p.b.id) }}>
              <polygon points={[0, 1, 2, 3, 4, 5].map((k) => `${p.x + 14 * Math.cos(k * Math.PI / 3)},${p.y + 14 * Math.sin(k * Math.PI / 3)}`).join(' ')} fill={`color-mix(in srgb, ${bcol(p.b)} ${fb === p.b.id ? 70 : 28}%, var(--bg-canvas))`} stroke={bcol(p.b)} strokeWidth={fb === p.b.id ? 3.5 : 2} />
              <text x={lx} y={ly} textAnchor={anchor} className="gu-svgt">{p.b.direct ? t('noc.direct') : p.b.name} · {p.b.gateways}</text>
            </g>
          )
        })}
      </svg>
      <div className="gu-hint">{t('gwu.orbit_hint')}</div>
    </div>
  )
}

/** групи по доверие × мостове (идея от „Тишина“): колко гейта и пакета носи всяка клетка; клик филтрира */
function Groups({ base, bridges, fb, tf, setFb, setTf }: { base: MGateway[]; bridges: MBridge[]; fb: string | null; tf: Trust | null; setFb: (id: string | null) => void; setTf: (k: Trust | null) => void }) {
  const rows: Trust[] = ['trusted', 'observed', 'unknown']
  const cols = bridges
  const cell = (k: Trust, b: MBridge | null) => { const gs = base.filter((g) => trustOf(g) === k && (!b || g.cells[b.id])); return { n: gs.length, p: gs.reduce((s, g) => s + (b ? g.cells[b.id].packets : g.total.packets), 0) } }
  const mx = Math.max(1, ...rows.flatMap((k) => cols.map((b) => cell(k, b).p)))
  return (
    <div className="gu-groups" style={{ ['--cols' as string]: cols.length }}>
      <div className="gu-groups__h"><span />{cols.map((b) => <Tip key={b.id} text={t('gwu.bridge_h', { b: b.name, g: b.gateways, o: b.only_here })}><button type="button" className={fb === b.id ? 'on' : ''} style={{ ['--c' as string]: bcol(b) }} onClick={() => setFb(fb === b.id ? null : b.id)}><i />{b.direct ? t('noc.direct') : b.name}</button></Tip>)}<span className="gu-groups__t">{t('gwu.g.total')}</span></div>
      {rows.map((k) => {
        const tot = cell(k, null)
        return (
          <div key={k} className="gu-groups__r">
            <Tip text={t('gwu.g.row_h', { g: t(`noc.trust.${k}`), n: tot.n, p: num(tot.p) })}><button type="button" className={`gu-groups__g${tf === k ? ' on' : ''}`} style={{ ['--c' as string]: tcol(k) }} onClick={() => setTf(tf === k ? null : k)}><i />{t(`noc.trust.${k}`)}</button></Tip>
            {cols.map((b) => {
              const c = cell(k, b)
              return c.n ? (
                <Tip key={b.id} text={t('gwu.g.cell_h', { n: c.n, g: t(`noc.trust.${k}`), b: b.direct ? t('noc.direct') : b.name, p: num(c.p) })}>
                  <button type="button" className="gu-groups__c" style={{ ['--c' as string]: bcol(b), ['--v' as string]: Math.sqrt(c.p / mx) }} onClick={() => { setTf(k); setFb(b.id) }}><b>{c.n}</b><small>{short(c.p)}</small></button>
                </Tip>
              ) : <span key={b.id} className="gu-groups__c gu-groups__c--0">·</span>
            })}
            <Tip text={t('gwu.g.row_h', { g: t(`noc.trust.${k}`), n: tot.n, p: num(tot.p) })}><span className="gu-groups__tot" tabIndex={0}><b>{tot.n}</b><small>{short(tot.p)}</small></span></Tip>
          </div>
        )
      })}
      <div className="gu-hint">{t('gwu.g.hint')}</div>
    </div>
  )
}

/** матрица гейт × мост (идея от „Суис“): оцветяване по √пакети, последна колона = през колко моста */
function Heat({ list, bridges, all, setAll, act, setHov, choose, nm }: Hp & { list: MGateway[]; bridges: MBridge[]; all: boolean; setAll: (b: boolean) => void }) {
  const mx = Math.max(1, ...list.flatMap((g) => Object.values(g.cells).map((c) => c.packets)))
  const rows = all ? list : list.slice(0, 30)
  return (
    <div className="gu-heat" style={{ ['--cols' as string]: bridges.length }}>
      <div className="gu-heat__h"><span />{bridges.map((b) => <Tip key={b.id} text={t('gwu.bridge_h', { b: b.name, g: b.gateways, o: b.only_here })}><span tabIndex={0} style={{ ['--c' as string]: bcol(b) }}><i />{b.direct ? t('noc.direct') : b.name}</span></Tip>)}<span>{t('gwu.h.via')}</span></div>
      {rows.map((g) => (
        <div key={g.gateway_id} className={`gu-heat__r${act === g.gateway_id ? ' on' : ''}`} onMouseEnter={() => setHov(g.gateway_id)} onMouseLeave={() => setHov(null)}>
          <button type="button" className="gu-heat__gw" onClick={() => choose(g.gateway_id)} onDoubleClick={() => navigate(`/gateways/${encodeURIComponent(g.gateway_id)}`)}><i style={{ background: tcol(trustOf(g)) }} />{nm(g)}</button>
          {bridges.map((b) => {
            const c = g.cells[b.id]
            return c ? (
              <Tip key={b.id} content={<><strong>{nm(g)} → {b.direct ? t('noc.direct') : b.name}</strong><div className="kit-tip__detail">{num(c.packets)} {t('noc.packets')} · {num(c.unique_pkts)} {t('noc.heat.unique')} · {t('noc.heat.first')} {pct(c.first_win_pct)}</div></>}>
                <button type="button" className="gu-heat__c" style={{ ['--c' as string]: bcol(b), ['--v' as string]: Math.sqrt(c.packets / mx) }} onClick={() => navigate(`/gateways/${encodeURIComponent(g.gateway_id)}#gwb-${b.id}`)}><b>{short(c.packets)}</b></button>
              </Tip>
            ) : <Tip key={b.id} text={t('gwu.h.none')}><span className="gu-heat__c gu-heat__c--0" tabIndex={0}>·</span></Tip>
          })}
          <Tip text={t('gwu.h.via_h', { n: vias(g) })}><span className="gu-heat__v" tabIndex={0}>{vias(g)}</span></Tip>
        </div>
      ))}
      {list.length > 30 && <button type="button" className="gu-more" onClick={() => setAll(!all)}>{all ? t('gwu.l.less') : t('gwu.h.all', { n: list.length })}</button>}
    </div>
  )
}

function Table({ list, me, zog, act, setHov, choose, nm }: Hp & { list: MGateway[]; me: PageProps['me']; zog: Record<string, string> }) {
  return (
    <div className="gu-scroll">
      <table className="gu-table">
        <thead><tr>
          <th>{t('noc.gateway')}</th><th>{t('noc.trust')}</th><th>{t('gwu.t.zone')}</th>
          <th className="r"><Tip text={t('gwu.k.packets_h')}><span tabIndex={0}>{t('noc.packets')}</span></Tip></th>
          <th className="r"><Tip text={t('gwu.k.unique_h')}><span tabIndex={0}>{t('noc.heat.unique')}</span></Tip></th>
          <th className="r"><Tip text={t('noc.gw.first_hint')}><span tabIndex={0}>{t('noc.heat.first')}</span></Tip></th>
          <th className="r"><Tip text={t('noc.gw.uniq_hint')}><span tabIndex={0}>{t('noc.gw.uniq')}</span></Tip></th>
          <th>{t('gwu.t.score')}</th><th>{t('noc.gw.last')}</th><th />
        </tr></thead>
        <tbody>{list.map((g) => (
          <tr key={g.gateway_id} className={`sp-go${act === g.gateway_id ? ' on' : ''}`} onMouseEnter={() => setHov(g.gateway_id)} onMouseLeave={() => setHov(null)} onClick={() => choose(g.gateway_id)}>
            <td><EntityChip kind="gateway" id={g.gateway_id} name={nm(g)} /></td>
            <td><i className="gu-dot" style={{ background: tcol(trustOf(g)) }} /> {t(`noc.trust.${trustOf(g)}`)}</td>
            <td>{zoneName(zog[g.gateway_id])}</td>
            <td className="r">{num(g.total.packets)}</td><td className="r">{num(g.total.unique_pkts)}</td><td className="r">{pct(g.total.first_win_pct)}</td><td className="r">{pct(g.uniqueness * 100)}</td>
            <td><ScorePill g={g} /></td><td>{ago(g.last_heard)}</td>
            <td><FilterButton context={{ gateway_id: g.gateway_id }} me={me} label={`⛔ ${t('noc.filter')}`} small /></td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

function zoneName(z: string | undefined) { const k = `neon.zone.${z ?? 'unknown'}`; const v = t(k); return v === k ? (z ?? '—') : v }

/** малка оценка 0–100 с разбивка при посочване (общите GwScore/Quarantine са по-едри от гъстия списък) */
function ScorePill({ g }: { g: MGateway }) {
  const c = scoreColor(g.score)
  return <Tip content={<ScoreBreakdown info={g.score_info} score={g.score} />}><span className="gu-score" tabIndex={0} style={{ ['--c' as string]: c }}>{g.score ?? '—'}</span></Tip>
}

function Row({ g, bridges, on, q, nm, setHov, choose, sel, max }: { g: MGateway; bridges: MBridge[]; on: boolean; q?: { state?: string; until?: string | null }; nm: string; setHov: (id: string | null) => void; choose: (id: string | null) => void; sel: string | null; max: number }) {
  return (
    <div role="listitem" className={`gu-row${on ? ' on' : ''}`} onMouseEnter={() => setHov(g.gateway_id)} onMouseLeave={() => setHov(null)}>
      <button type="button" className="gu-row__n" onClick={() => choose(sel === g.gateway_id ? null : g.gateway_id)} onDoubleClick={() => navigate(`/gateways/${encodeURIComponent(g.gateway_id)}`)} onFocus={() => setHov(g.gateway_id)} onBlur={() => setHov(null)}>
        <Tip text={t(`noc.trust.${trustOf(g)}`)}><i style={{ background: tcol(trustOf(g)) }} /></Tip><span>{nm}</span>
      </button>
      {q && (q.state === 'active' || q.state === 'suggested') && <Tip text={t(q.state === 'active' ? 'qz.badge.active_hint' : 'qz.badge.suggested_hint', { until: q.until ? new Date(q.until).toLocaleString() : '—' })}><span className="gu-q" tabIndex={0}>{q.state === 'active' ? '⛨' : '◌'}</span></Tip>}
      <span className="gu-row__b">{bridges.map((b) => { const c = g.cells[b.id]; return <Tip key={b.id} text={c ? t('gwu.l.dot_h', { b: b.direct ? t('noc.direct') : b.name, p: num(c.packets) }) : t('gwu.l.dot_none', { b: b.direct ? t('noc.direct') : b.name })}><i tabIndex={0} className={c ? 'on' : ''} style={{ ['--c' as string]: bcol(b) }} /></Tip> })}</span>
      <Tip text={t('gwu.l.pk_h', { p: num(g.total.packets), u: pct(g.uniqueness * 100) })}><span className="gu-row__p" tabIndex={0}><i style={{ width: `${Math.max(3, (g.total.packets / Math.max(1, max)) * 100)}%` }} /><b>{short(g.total.packets)}</b></span></Tip>
      <ScorePill g={g} />
    </div>
  )
}

function Detail({ g, bridges, zog, nm, quar, me, pinned, top }: { g: MGateway | null; bridges: MBridge[]; zog: Record<string, string>; nm: string; quar?: { state?: string; until?: string | null }; me: PageProps['me']; pinned: boolean; top: boolean }) {
  if (!g) return <div className="gu-hint gu-hint--pad">{t('gwu.d.none')}</div>
  const heard = bridges.filter((b) => g.cells[b.id])
  return (
    <div className="gu-d">
      <div className="gu-d__h">
        <EntityChip kind="gateway" id={g.gateway_id} name={nm} />
        <Tip text={t('gwu.d.trust_h')}><span className="gu-pill" tabIndex={0} style={{ ['--c' as string]: tcol(trustOf(g)) }}>{t(`noc.trust.${trustOf(g)}`)}</span></Tip>
        <Tip text={t('gwu.d.zone_h')}><span className="gu-pill" tabIndex={0}>{zoneName(zog[g.gateway_id])}</span></Tip>
        {quar && (quar.state === 'active' || quar.state === 'suggested') && <Tip text={t(quar.state === 'active' ? 'qz.badge.active_hint' : 'qz.badge.suggested_hint', { until: quar.until ? new Date(quar.until).toLocaleString() : '—' })}><span className="gu-pill gu-pill--q" tabIndex={0}>{t(quar.state === 'active' ? 'qz.badge.active' : 'qz.badge.suggested')}</span></Tip>}
        {pinned && <span className="gu-pill gu-pill--pin">{t('gwu.d.pinned')}</span>}
        {top && <Tip text={t('gwu.d.top_h')}><span className="gu-pill gu-pill--pin" tabIndex={0}>{t('gwu.d.top')}</span></Tip>}
      </div>
      <div className="gu-d__k">
        <Tip text={t('gwu.k.packets_h')}><span tabIndex={0}><small>{t('noc.packets')}</small><b>{num(g.total.packets)}</b></span></Tip>
        <Tip text={t('gwu.k.unique_h')}><span tabIndex={0}><small>{t('noc.heat.unique')}</small><b>{num(g.total.unique_pkts)}</b></span></Tip>
        <Tip text={t('noc.gw.first_hint')}><span tabIndex={0}><small>{t('noc.heat.first')}</small><b>{pct(g.total.first_win_pct)}</b></span></Tip>
        <Tip text={t('noc.gw.uniq_hint')}><span tabIndex={0}><small>{t('noc.gw.uniq')}</small><b>{pct(g.uniqueness * 100)}</b></span></Tip>
        <Tip text={t('noc.gw.dups_hint')}><span tabIndex={0}><small>{t('noc.gw.dups')}</small><b>{num(g.total.dup_copies)}</b></span></Tip>
        <Tip content={<ScoreBreakdown info={g.score_info} score={g.score} />}><span tabIndex={0}><small>{t('gwu.t.score')}</small><b style={{ color: scoreColor(g.score) }}>{g.score ?? '—'}</b></span></Tip>
      </div>
      <div className="gu-d__b">
        <small>{t('gwu.d.bridges')}</small>
        {heard.map((b) => <Tip key={b.id} text={t('gwu.l.dot_h', { b: b.direct ? t('noc.direct') : b.name, p: num(g.cells[b.id].packets) })}><span className="gu-bchip" tabIndex={0} style={{ ['--c' as string]: bcol(b) }}><i />{b.direct ? t('noc.direct') : b.name}<b>{short(g.cells[b.id].packets)}</b></span></Tip>)}
      </div>
      <div className="gu-d__a">
        <small>{t('noc.gw.last')}: {ago(g.last_heard)}</small>
        <button type="button" className="gu-btn" onClick={() => navigate(`/gateways/${encodeURIComponent(g.gateway_id)}`)}>{t('gwu.d.open')} →</button>
        <FilterButton context={{ gateway_id: g.gateway_id }} me={me} label={`⛔ ${t('noc.filter')}`} small />
        <QuarantineButton gw={g.gateway_id} name={nm} trust={g.trust} canAct={can(me.perms, 'gateways', 'configure')} cls="gu-btn" />
      </div>
    </div>
  )
}
