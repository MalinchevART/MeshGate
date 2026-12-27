/* Етап 2 + 3 — филтри в точка и посока + фабричните правила на нивото (зоната).
 * Като списък за достъп на интерфейс: всеки филтър е закачен за точката И за посоката
 * (↓ навътре — от точката към нас; ↑ навън — от нас към точката).
 * „Запази“ записва и пуска правилото веднага — по подразбиране в НАБЛЮДЕНИЕ (брои, не спира).
 * След първия час всяко правило казва дали хваща нещо (Хваща / Не хваща / Събира данни). */
import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { useLive, liveStore } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../../_shared/help'
import { Card } from '../kit'
import { ago, num } from '../viz'

type Dir = 'in' | 'out'
type Verdict = { verdict: 'hits' | 'no_hits' | 'learning'; hits_24h: number; age_s: number; last_hit_at: string | null; learn_left_s: number }
type PRule = Verdict & { id: string; name: string; action: string; mode: string; status: string; direction: Dir
  match: { channels?: string[]; portnums?: number[]; from_nodes?: number[] }; last_24h: Record<string, number> }
type FRule = Verdict & { id: string; tpl: string; name: string; action: string; status: string; params: { per_min?: number }; last_24h: Record<string, number> }
export type Factory = { level: number; off: boolean; supported: boolean; mode: string; enabled: boolean; enforce_from: string
  watch_min_h: number; templates: string[]; known_channels: number; rules: FRule[] }
type Chan = { channel: string; packets_24h: number; known: boolean }
type Resp = { supported: Record<Dir, { ok: boolean; stage: number | null; why: string | null }>
  bar: { in: number; out: number; off: number; watch: number }; rules: PRule[]; factory?: Factory; channels?: Chan[] }
type Preview = { direction: Dir; note?: string; would_stop_24h?: number; unique_loss_24h?: number; nodes?: number; packets_24h?: number }

/** Често ползваните типове пакети (Meshtastic portnum). */
const PORTS: [string, string][] = [['TEXT_MESSAGE_APP', 'pf.port.text'], ['POSITION_APP', 'pf.port.position'],
  ['NODEINFO_APP', 'pf.port.nodeinfo'], ['TELEMETRY_APP', 'pf.port.telemetry'], ['ROUTING_APP', 'pf.port.routing'],
  ['TRACEROUTE_APP', 'pf.port.traceroute'], ['NEIGHBORINFO_APP', 'pf.port.neighbor'], ['MAP_REPORT_APP', 'pf.port.map']]

/** Знаците на действията: СТОП — червен осмоъгълник; ПУСНИ — зелен кръг с ▶; ОГРАНИЧИ — оранжев с уред. */
export function ActIcon({ a, size = 44 }: { a: string; size?: number }) {
  if (a === 'deny') {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden className="pf-ico">
        <polygon points="14,2 34,2 46,14 46,34 34,46 14,46 2,34 2,14" fill="#d32f2f" stroke="#fff" strokeWidth="2.5" />
        <text x="24" y="29.5" textAnchor="middle" fontSize="12.5" fontWeight="800" fill="#fff" fontFamily="Arial, sans-serif">STOP</text>
      </svg>
    )
  }
  if (a === 'allow') {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden className="pf-ico">
        <circle cx="24" cy="24" r="22" fill="#2e7d32" stroke="#fff" strokeWidth="2.5" />
        <polygon points="19,14 35,24 19,34" fill="#fff" />
      </svg>
    )
  }
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden className="pf-ico">
      <circle cx="24" cy="24" r="22" fill="#f59e0b" stroke="#fff" strokeWidth="2.5" />
      <path d="M11 30 A13 13 0 0 1 37 30" fill="none" stroke="#fff" strokeWidth="4" strokeLinecap="round" />
      <line x1="24" y1="30" x2="31" y2="19" stroke="#fff" strokeWidth="3.5" strokeLinecap="round" />
      <circle cx="24" cy="30" r="3" fill="#fff" />
    </svg>
  )
}

export function FilterBar({ bar, compact }: { bar?: Resp['bar']; compact?: boolean }) {
  useLang()
  if (!bar) return null
  const empty = !bar.in && !bar.out && !bar.off
  if (compact) {
    return empty ? <span className="pf-bar pf-bar--none">—</span>
      : <span className="pf-bar" title={t('pf.bar_hint')}><b>{bar.in}</b>↓ <b>{bar.out}</b>↑{bar.off ? <em> · {bar.off} {t('pf.off_short')}</em> : null}</span>
  }
  return (
    <span className="pf-bar pf-bar--big">
      {t('pf.bar', { i: bar.in, o: bar.out, x: bar.off })}
      {bar.watch ? <em className="pf-watch"> · {t('pf.watching', { n: bar.watch })}</em> : null}
      <HelpQ text={t('pf.bar_hint')} />
    </span>
  )
}

export function Status({ s }: { s: string }) {
  const k = s === 'enforce' ? 'enforce' : s === 'dry_run' ? 'watch' : 'off'
  return <span className={`pf-st pf-st--${k}`}>{t(`pf.st.${k}`)}</span>
}

/** Хваща ли правилото нещо — след първия час казва ясно. */
export function VerdictBadge({ v }: { v: Verdict }) {
  const body = v.verdict === 'hits'
    ? t('pf.v.hits', { n: num(v.hits_24h), a: v.last_hit_at ? ago(v.last_hit_at) : '—' })
    : v.verdict === 'learning'
      ? t('pf.v.learning', { m: Math.max(1, Math.ceil(v.learn_left_s / 60)) })
      : t('pf.v.no_hits', { a: ago(Date.now() - v.age_s * 1000) })
  return (
    <span className={`pf-v pf-v--${v.verdict}`}>
      <i aria-hidden>{v.verdict === 'hits' ? '●' : v.verdict === 'learning' ? '◔' : '○'}</i>{body}
      <HelpQ text={t('pf.v_h')} />
    </span>
  )
}

function what(r: PRule) {
  const p: string[] = []
  if (r.match.channels?.length) p.push(`${t('pf.f.channel')}: ${r.match.channels.join(', ')}`)
  if (r.match.portnums?.length) p.push(`${t('pf.f.type')}: ${r.match.portnums.join(', ')}`)
  if (r.match.from_nodes?.length) p.push(`${t('pf.f.from')}: ${r.match.from_nodes.map((n) => '!' + n.toString(16).padStart(8, '0')).join(', ')}`)
  return p.length ? p.join(' · ') : t('pf.all_traffic')
}

/** Избор на канали: до 8 — бутони; повече — падащ списък с търсене и отметки. */
export function ChannelPicker({ options, value, onChange, noCounts }: { options: Chan[]; value: string[]; onChange: (v: string[]) => void; noCounts?: boolean }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const toggle = (c: string) => onChange(value.includes(c) ? value.filter((y) => y !== c) : [...value, c])
  const tag = (c: Chan) => (
    <>{c.channel}{!noCounts && <small>{num(c.packets_24h)}</small>}{!c.known && <em className="pf-unk">{t('pf.ch_unknown')}</em>}</>
  )
  if (options.length === 0) return <span className="pf-muted">{t('pf.ch_none')}</span>
  if (options.length <= 8) {
    return <>{options.map((c) => (
      <button key={c.channel} type="button" className={`pf-chip ${value.includes(c.channel) ? 'on' : ''}`} onClick={() => toggle(c.channel)}>{tag(c)}</button>))}</>
  }
  const s = q.trim().toLowerCase()
  const shown = options.filter((c) => !s || c.channel.toLowerCase().includes(s))
  return (
    <div className="pf-dd">
      <button type="button" className={`pf-dd__btn ${open ? 'on' : ''}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        {value.length ? t('pf.ch_picked', { n: value.length }) : t('pf.ch_pick', { n: options.length })} <span aria-hidden>{open ? '▴' : '▾'}</span>
      </button>
      {value.map((c) => <button key={c} type="button" className="pf-chip on" onClick={() => toggle(c)} title={t('pf.ch_remove')}>{c} ✕</button>)}
      {open && (
        <div className="pf-dd__panel">
          <input className="pf-in" autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('pf.ch_search')}
            onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false) }} />
          <div className="pf-dd__list">
            {shown.map((c) => (
              <label key={c.channel} className={value.includes(c.channel) ? 'on' : ''}>
                <input type="checkbox" checked={value.includes(c.channel)} onChange={() => toggle(c.channel)} />{tag(c)}
              </label>))}
            {shown.length === 0 && <span className="pf-muted">{t('pf.ch_nomatch')}</span>}
          </div>
          <button type="button" className="noc-act" onClick={() => setOpen(false)}>{t('pf.ch_done')}</button>
        </div>
      )}
    </div>
  )
}

function Builder({ id, dir0, sup, channels, me, onSaved, onCancel }: { id: string; dir0: Dir; sup: Resp['supported']; channels: Chan[]; me: PageProps['me']
  onSaved: (name: string) => void; onCancel: () => void }) {
  const toast = useToast()
  const [dir, setDir] = useState<Dir>(sup[dir0]?.ok ? dir0 : 'in')
  const [chans, setChans] = useState<string[]>([])
  const [free, setFree] = useState('')
  const [port, setPort] = useState('')
  const [from, setFrom] = useState('')
  const [action, setAction] = useState('deny')
  const [perMin, setPerMin] = useState(10)
  const [mode, setMode] = useState('dry_run')
  const [prev, setPrev] = useState<Preview | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const isAdmin = can(me.perms, 'filters', 'configure')
  const allChans = [...chans, ...free.split(',').map((x) => x.trim()).filter(Boolean)]
  const acts = dir === 'in' ? ['deny', 'allow', 'rate'] : ['deny', 'allow']
  useEffect(() => { if (!acts.includes(action)) setAction('deny') }, [dir])   // eslint-disable-line react-hooks/exhaustive-deps
  const body = () => ({
    direction: dir, action, mode,
    params: action === 'rate' ? { per_min: perMin } : {},
    what: { channels: allChans, ...(dir === 'in' && port ? { portnums: [port] } : {}), ...(dir === 'in' && from.trim() ? { from_nodes: [from.trim()] } : {}) },
  })
  const key = JSON.stringify(body())
  useEffect(() => {   // прегледът се обновява, докато човек избира
    let off = false
    setErr(null)
    if (dir === 'out' && !allChans.length) { setPrev(null); return }
    const tm = setTimeout(() => {
      api<Preview>(`/v1/endpoints/${id}/filters/preview`, { method: 'POST', body: key })
        .then((p) => { if (!off) setPrev(p) }).catch((e) => { if (!off) { setPrev(null); setErr(e.message) } })
    }, 350)
    return () => { off = true; clearTimeout(tm) }
  }, [key])   // eslint-disable-line react-hooks/exhaustive-deps
  async function save() {
    setBusy(true)
    try {
      const r = await api<{ name: string }>(`/v1/endpoints/${id}/filters`, { method: 'POST', body: key })
      toast.push('success', t('pf.saved', { n: r.name }))
      onSaved(r.name)
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <div className="pf-build">
      <h4>{t('pf.new')}</h4>
      <div className="pf-step">
        <b>1. {t('pf.s0')}<HelpQ text={t('pf.s0_h')} /></b>
        <div className="pf-dirs" role="radiogroup" aria-label={t('pf.s0')}>
          {(['in', 'out'] as Dir[]).map((d) => (
            <button key={d} type="button" role="radio" aria-checked={dir === d} disabled={!sup[d]?.ok}
              className={`pf-dirbtn ${dir === d ? 'on' : ''}`} onClick={() => setDir(d)}
              title={sup[d]?.ok ? '' : `${sup[d]?.stage == null ? t('pf.via_acc') : t('pf.not_yet', { n: sup[d]?.stage ?? '?' })} ${sup[d]?.why ?? ''}`}>
              <span className="pf-dirbtn__arrow">{d === 'in' ? '↓' : '↑'}</span>
              <span><strong>{t(d === 'in' ? 'pf.dir_in' : 'pf.dir_out')}</strong><small>{sup[d]?.ok ? t(d === 'in' ? 'pf.dir_in_s' : 'pf.dir_out_s') : sup[d]?.stage == null ? t('pf.via_acc_short') : t('pf.not_yet_short', { n: sup[d]?.stage ?? '?' })}</small></span>
            </button>))}
        </div>
      </div>
      <div className="pf-step">
        <b>2. {t('pf.s1')}<HelpQ text={t(dir === 'in' ? 'pf.s1_in_h' : 'pf.s1_out_h')} /></b>
        <div className="pf-row">
          <span className="pf-lbl">{t('pf.f.channel')}</span>
          <ChannelPicker options={channels} value={chans} onChange={setChans} />
          <input className="pf-in" value={free} onChange={(e) => setFree(e.target.value)} placeholder={t('pf.ch_ph')} />
        </div>
        {dir === 'in' && (
          <div className="pf-row">
            <span className="pf-lbl">{t('pf.f.type')}</span>
            <select className="pf-in" value={port} onChange={(e) => setPort(e.target.value)}>
              <option value="">{t('pf.any_type')}</option>
              {PORTS.map(([v, k]) => <option key={v} value={v}>{t(k)}</option>)}
            </select>
            <span className="pf-lbl">{t('pf.f.from')}</span>
            <input className="pf-in" value={from} onChange={(e) => setFrom(e.target.value)} placeholder="!a1b2c3d4" />
          </div>
        )}
      </div>
      <div className="pf-step">
        <b>3. {t('pf.s2')}<HelpQ text={t('pf.s2_h')} /></b>
        <div className="pf-signs" role="radiogroup" aria-label={t('pf.s2')}>
          {acts.map((a) => (
            <button key={a} type="button" role="radio" aria-checked={action === a} className={`pf-sign pf-sign--${a} ${action === a ? 'on' : ''}`} onClick={() => setAction(a)}>
              <ActIcon a={a} size={48} />
              <span><strong>{t(`pf.a.${a}`)}</strong><small>{t(`pf.a.${a}_s`)}</small></span>
            </button>))}
        </div>
        {action === 'rate' && <div className="pf-row"><span className="pf-lbl">{t('pf.limit')}</span><input className="pf-in pf-num" type="number" min={1} max={10000} value={perMin} onChange={(e) => setPerMin(Number(e.target.value) || 1)} /> {t('pf.per_min')}</div>}
      </div>
      <div className="pf-step">
        <b>4. {t('pf.s3')}<HelpQ text={t('pf.s3_h')} /></b>
        <div className="pf-modes">
          <button type="button" className={`pf-mode pf-mode--watch ${mode === 'dry_run' ? 'on' : ''}`} onClick={() => setMode('dry_run')}>
            <span aria-hidden>👁</span><span><strong>{t('pf.m.watch')}</strong><small>{t('pf.m.watch_s')}</small></span></button>
          <button type="button" className={`pf-mode pf-mode--enforce ${mode === 'enforce' ? 'on' : ''}`} disabled={!isAdmin} title={isAdmin ? '' : t('pf.m.admin_only')} onClick={() => setMode('enforce')}>
            <ActIcon a="deny" size={30} /><span><strong>{t('pf.m.enforce')}</strong><small>{t('pf.m.enforce_s')}</small></span></button>
        </div>
      </div>
      <div className="pf-prev">
        <b>{t('pf.prev')}<HelpQ text={t('pf.prev_h')} /></b>
        {err ? <span className="pt-warn">{err.replace(/^(validation_failed|not_yet): /, '')}</span>
          : !prev ? <span>{dir === 'out' && !allChans.length ? t('pf.prev_need_ch') : '…'}</span>
          : prev.note === 'out_no_history' ? <span>{t('pf.prev_out')}</span>
          : <span>{t('pf.prev_in', { n: num(prev.would_stop_24h ?? 0), u: num(prev.unique_loss_24h ?? 0), k: num(prev.nodes ?? 0) })}</span>}
      </div>
      <div className="pt-actions">
        <button type="button" className="noc-act noc-act--primary pf-save" disabled={busy || !!err || (dir === 'out' && !allChans.length)} onClick={() => void save()}>{t('pf.save')}</button>
        <button type="button" className="noc-act" onClick={onCancel}>{t('pf.cancel')}</button>
      </div>
    </div>
  )
}

/** Фабричните правила на нивото, които важат за тази точка. */
function FactoryBlock({ id, f, me, onChange }: { id: string; f: Factory; me: PageProps['me']; onChange: () => void }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const isAdmin = can(me.perms, 'filters', 'configure')
  async function setOff(off: boolean) {
    setBusy(true)
    try { await api(`/v1/endpoints/${id}/factory`, { method: 'POST', body: JSON.stringify({ off }) }); toast.push('success', t(off ? 'fz.p_off_done' : 'fz.p_on_done')); onChange() }
    catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  return (
    <div className="pf-fact">
      <div className="pf-fact__head">
        <b>{t('fz.p_title', { l: f.level })}</b><HelpQ text={t('fz.p_title_h')} />
        {f.supported && !f.off && f.rules.length > 0 && <Status s={f.enabled ? f.mode : 'off'} />}
        <span className="noc-sp" />
        <Link to={`/points?level=${f.level}`} className="noc-link">{t('fz.p_ladder')} →</Link>
      </div>
      {!f.supported ? <div className="pf-notyet">{t('fz.p_local')}</div>
        : f.off ? <div className="pf-notyet">{t('fz.p_is_off')}</div>
        : f.rules.length === 0 ? <div className="noc-empty">{t(f.level <= 2 ? 'fz.p_none_inside' : 'fz.p_none')}</div>
        : (
          <div className="pf-fact__list">
            {f.rules.map((r) => (
              <div key={r.id} className="pf-frule">
                <ActIcon a={r.action} size={36} />
                <div>
                  <strong>{t(`fz.tpl.${r.tpl}`, { n: r.params?.per_min ?? '' })}</strong>
                  <small>{t(`fz.tpl.${r.tpl}_d`)}</small>
                  <div className="pf-frule__cnt">{t('fz.cnt_level', { d: num(r.last_24h.deny ?? 0), w: num(r.last_24h.would_deny ?? 0), p: num(r.last_24h.pass ?? 0) })}<HelpQ text={t('fz.cnt_level_h')} /></div>
                  <VerdictBadge v={r} />
                </div>
              </div>))}
          </div>
        )}
      {f.supported && f.known_channels === 0 && f.level >= 4 && f.level <= 6 && !f.off && <div className="pf-notyet">{t('fz.p_no_known')} <Link to="/points#known" className="noc-link">{t('fz.known_title')} →</Link></div>}
      {f.supported && isAdmin && (
        <div className="pf-rule__act">
          {f.off
            ? <button type="button" className="noc-act" disabled={busy} onClick={() => void setOff(false)}>{t('fz.p_on')}</button>
            : <button type="button" className="noc-act" disabled={busy} onClick={() => void setOff(true)}>{t('fz.p_off')}</button>}
          <HelpQ text={t('fz.p_off_h')} />
        </div>
      )}
    </div>
  )
}

export function PointFilters({ id, me }: { id: string; me: PageProps['me'] }) {
  useLang()
  const toast = useToast()
  const ep = `/v1/endpoints/${id}/filters`
  const q = useLive<Resp>(ep, { interval: 30_000 })
  const [open, setOpen] = useState<Dir | null>(null)
  const [fresh, setFresh] = useState<string | null>(null)
  const canOp = can(me.perms, 'filters', 'operate')
  const d = q.data
  const anyOk = !!(d?.supported.in.ok || d?.supported.out.ok)
  const channels = useMemo(() => d?.channels ?? [], [d?.channels])
  async function off(r: PRule) {
    try { await api(`${ep}/${r.id}/off`, { method: 'POST' }); toast.push('success', t('pf.off_done')); await q.refresh(); await liveStore.refresh('/v1/endpoints') }
    catch (e: any) { toast.push('danger', e.message) }
  }
  const col = (dir: Dir) => {
    const sup = d?.supported[dir]
    const rules = (d?.rules ?? []).filter((r) => r.direction === dir)
    return (
      <div className="pf-col">
        <div className="pf-col__head">
          <span className="pf-arrow">{dir === 'in' ? '↓' : '↑'}</span>
          <b>{t(dir === 'in' ? 'pf.in' : 'pf.out')}</b>
          <HelpQ text={t(dir === 'in' ? 'pf.in_h' : 'pf.out_h')} />
          <span className="noc-sp" />
          {sup?.ok && canOp && !open && <button type="button" className="noc-act" onClick={() => setOpen(dir)}>+ {dir === 'in' ? '↓' : '↑'}</button>}
        </div>
        {sup && !sup.ok && <div className="pf-notyet">{sup.stage == null ? t('pf.via_acc') : t('pf.not_yet', { n: sup.stage ?? '?' })} {sup.why}</div>}
        {sup?.ok && rules.length === 0 && <div className="noc-empty">{t('pf.none')}</div>}
        {rules.map((r) => (
          <div key={r.id} className={`pf-rule pf-rule--${r.action} ${fresh === r.name ? 'pf-rule--new' : ''}`}>
            <div className="pf-rule__top"><ActIcon a={r.action} size={34} /><b>{r.name}</b><span className="noc-sp" /><Status s={r.status} /></div>
            <div className="pf-rule__what">{what(r)}</div>
            {r.status !== 'off' && r.status !== 'expired' && <VerdictBadge v={r} />}
            <div className="pf-rule__cnt">
              {t('pf.cnt', { d: num(r.last_24h.deny ?? 0), w: num(r.last_24h.would_deny ?? 0), p: num(r.last_24h.pass ?? 0) })}
              <HelpQ text={t('pf.cnt_h')} />
            </div>
            <div className="pf-rule__act">
              {canOp && r.status !== 'off' && r.status !== 'expired' && <button type="button" className="noc-act" onClick={() => void off(r)}>{t('pf.turn_off')}</button>}
              <Link to={`/filters?id=${encodeURIComponent(r.id)}`} className="noc-link">{t('pf.in_filters')} →</Link>
            </div>
          </div>
        ))}
      </div>
    )
  }
  return (
    <Card title={t('pf.title')} hint={t('pf.title_h')} actions={<FilterBar bar={d?.bar} />}>
      {canOp && anyOk && !open && (
        <button type="button" className="pf-new" onClick={() => setOpen(d?.supported.in.ok ? 'in' : 'out')}>
          <span aria-hidden>＋</span><span><strong>{t('pf.add')}</strong><small>{t('pf.add_s')}</small></span>
        </button>
      )}
      {open && d && <Builder id={id} dir0={open} sup={d.supported} channels={channels} me={me} onCancel={() => setOpen(null)}
        onSaved={(n) => { setOpen(null); setFresh(n); void q.refresh(); void liveStore.refresh('/v1/endpoints') }} />}
      <div className="pf-cols">{col('in')}{col('out')}</div>
      {d?.factory && <FactoryBlock id={id} f={d.factory} me={me} onChange={() => { void q.refresh(); void liveStore.refresh('/v1/endpoints') }} />}
    </Card>
  )
}
