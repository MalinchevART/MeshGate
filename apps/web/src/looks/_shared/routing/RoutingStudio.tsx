/* Правила за рутиране (идея от „Неон“, пренесена общо за NOC и Метро) — визуален редактор на MQTT правила:
 * Източник → Филтър по тема → Филтър по съдържание → Трансформация → Цели като цветни блокове; избор на блок → свойства,
 * тест на сухо с резултат, изглед „Блокове / JSON / Преглед“. Работи върху СЪЩОТО API и СЪЩАТА дефиниция като класическите Помощник и Канвас.
 * Само токени (нула hex), без светене/стъкло; шрифт 13 px; всяко число се обяснява; имената на мостове — от API-то.
 * Рамката (карта, заглавие) идва от облика през `ui`, стилът — от variant (noc = строг и плосък, sp = закръглен, „станции“). */
import { useEffect, useState } from 'react'
import type { ComponentType, ReactNode } from 'react'
import { api } from '../../../api'
import { VizSwitch, NodeText, Tip } from '../../../components/kit'
import { useToast } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { useRoute } from '../../../core/router'
import { can } from '../../../core/perms'
import { t, useLang } from '../../../i18n'
import { normalizeDefinition, topicVerdict, isGroup } from './RoutingRulesHelpers'
import type { Bridge as RBridge, Definition, Rule, Sample, Template } from './RoutingRulesHelpers'
import type { PageProps } from '../../types'
import { kfmt as short, loc } from '../fmt'
import { useSize } from '../pano/util'
import './routing.css'
import { useConfirm } from '../admin/common'

const num = (n: number) => n.toLocaleString(loc())
const Pill = ({ children, tone = '' }: { children: ReactNode; tone?: string }) => <span className={`rt-pill${tone ? ` rt-pill--${tone}` : ''}`}>{children}</span>
const Empty = ({ children }: { children: ReactNode }) => <div className="rt-empty">{children}</div>

/** рамката на облика: карта и заглавие на страницата */
export interface RtUi {
  Panel: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode; className?: string; hint?: string; children?: ReactNode }>
  Head: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode }>
}

type Sel = { k: 'src' } | { k: 'topic' } | { k: 'payload' } | { k: 'transform' } | { k: 'dst'; i: number }
type Trace = { decision: string; input_topic: string; error?: string; steps?: { step: string }[]; outputs?: { target: string; topic: string; qos: number; retain: boolean }[] }
const OPS = ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'exists']
const same = (a: Sel, b: Sel) => a.k === b.k && (a.k !== 'dst' || (b as any).i === a.i)
const lines = (s: string) => s.split('\n').map((x) => x.trim()).filter(Boolean)
const GAP = 34

export default function RoutingStudio({ me, ui, variant }: Pick<PageProps, 'me'> & { ui: RtUi; variant: 'noc' | 'sp' }) {
  useLang()
  const { Panel, Head } = ui
  const [cvRef, cvSz] = useSize<HTMLDivElement>(300)
  const BW = Math.max(150, Math.min(230, Math.floor(((cvSz.w || 1000) - 32 - 4 * GAP) / 5))), BH = Math.max(112, Math.round(BW * 0.6))   // блоковете се разпъват по ширината на платното
  const toast = useToast()
  const { ask, dialog } = useConfirm()
  const rules = useLive<Rule[]>('/v1/routing', { interval: 8000 })
  const tpls = useLive<Template[]>('/v1/routing/templates')
  const brs = useLive<RBridge[]>('/v1/bridges', { interval: 20_000 })
  const smp = useLive<Sample[]>('/v1/routing/samples')
  const ok = can(me.perms, 'routing', 'configure')
  const [ruleId, setRuleId] = useState<string | null>(null)
  const [def, setDef] = useState<Definition>(() => normalizeDefinition(null))
  const [sel, setSel] = useState<Sel>({ k: 'src' })
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [valid, setValid] = useState<{ errors?: string[]; warnings?: string[] } | null>(null)
  const [trace, setTrace] = useState<Trace[] | null>(null)
  const [tab, setTab] = useState<'cfg' | 'test'>('cfg')
  const samples = smp.data ?? []
  const [testTopic, setTestTopic] = useState('msh/emul/2/e/LongFast/!7108919f')
  const [testPayload, setTestPayload] = useState('{"decoded":{"portnum":"TELEMETRY_APP"},"battery":15}')
  const L = rules.data ?? []

  // при първо зареждане — отвори правилото от адреса (/routing?rule=<id или име>, напр. от реда в Мониторинг), иначе първото
  const rq = useRoute().query.get('rule')
  useEffect(() => {
    if (dirty || !L.length) return
    const want = rq ? L.find((r) => r.id === rq || r.name === rq) : null
    if (want && want.id !== ruleId) load(want)
    else if (!ruleId) load(L[0])
  }, [L.length, rq]) // eslint-disable-line react-hooks/exhaustive-deps
  const load = (r: Rule) => { setRuleId(r.id); setDef(normalizeDefinition(r.draft ?? r.definition)); setDirty(false); setTrace(null); setValid(null); setErr(null); setSel({ k: 'src' }) }
  const fresh = (tp?: Template) => { setRuleId(null); setDef(normalizeDefinition(tp?.definition ?? null)); setDirty(true); setTrace(null); setValid(null); setErr(null); setSel({ k: 'src' }) }
  const patch = (fn: (d: Definition) => void) => { setDef((p) => { const d = JSON.parse(JSON.stringify(p)); fn(d); return normalizeDefinition(d) }); setDirty(true) }

  const hasTopic = true
  const terms = def.conditions.payload.terms
  const tr = def.transform
  const matching = samples.filter((s) => topicVerdict(def, s.topic).ok)
  const run = async <T,>(fn: () => Promise<T>): Promise<T | null> => { setBusy(true); setErr(null); try { return await fn() } catch (e: any) { setErr(e.message); return null } finally { setBusy(false) } }
  const body = (extra: object = {}) => JSON.stringify({ definition: { ...def, enabled: true }, topic: testTopic, payload: testPayload, ...extra })
  const dry = async () => { const o = await run(() => api<Trace[]>('/v1/routing/dry-run', { method: 'POST', body: body() })); if (o) { setTrace(o); setTab('test') } }
  const validate = async () => { const o = await run(() => api('/v1/routing/validate', { method: 'POST', body: body() })); if (o) setValid(o) }
  async function save(publish: boolean) {
    const v: any = await run(() => api('/v1/routing/validate', { method: 'POST', body: body() }))
    if (!v) return
    setValid(v)
    if (v.errors?.length) { setErr(t('rt.cannot_save') + ' ' + v.errors.join(' | ')); return }
    const r = await run(async () => {
      let id = ruleId
      if (id) await api(`/v1/routing/${id}`, { method: 'PATCH', body: JSON.stringify({ definition: def }) })
      else { const c: any = await api('/v1/routing', { method: 'POST', body: JSON.stringify({ definition: def }) }); id = c.id }
      if (publish && id) await api(`/v1/routing/${id}/publish`, { method: 'POST', body: JSON.stringify({ note: 'routing studio' }) })
      return id
    })
    if (r) { setRuleId(r); setDirty(false); toast.push('success', publish ? t('rt.published') : t('rt.saved')); await rules.refresh() }
  }
  async function toggle(r: Rule) { try { await api(`/v1/routing/${r.id}/${r.enabled ? 'disable' : 'enable'}`, { method: 'POST' }); await rules.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  async function remove(r: Rule) { if (!(await ask(t('rt.confirm_del', { n: r.name })))) return; try { await api(`/v1/routing/${r.id}`, { method: 'DELETE' }); setRuleId(null); fresh(); setDirty(false); await rules.refresh() } catch (e: any) { toast.push('danger', e.message) } }

  /* — блокове — */
  type Blk = { sel: Sel; kind: string; icon: string; title: string; lines: string[] }
  const blocks: Blk[] = [
    { sel: { k: 'src' }, kind: 'src', icon: '⇲', title: t('rt.b_src'), lines: [`${t('rt.broker')}: ${def.source.broker}`, def.source.topic_filter] },
    { sel: { k: 'topic' }, kind: 'flt', icon: '▽', title: t('rt.b_topic'), lines: [...def.conditions.topic.include.slice(0, 2).map((x) => `＋ ${x}`), ...def.conditions.topic.exclude.slice(0, 1).map((x) => `− ${x}`)].concat(!def.conditions.topic.include.length && !def.conditions.topic.exclude.length ? [t('rt.all_topics')] : []) },
    { sel: { k: 'payload' }, kind: 'pay', icon: '{ }', title: t('rt.b_payload'), lines: terms.length ? terms.slice(0, 3).map((x: any) => (isGroup(x) ? `[${x.mode}: ${x.terms.length}]` : `${String(x.path).replace('$.', '')} ${x.op} ${x.value ?? ''}`)) : [t('rt.no_conditions')] },
    { sel: { k: 'transform' }, kind: 'trf', icon: '⟳', title: t('rt.b_transform'), lines: [tr.topic_template ? `→ ${tr.topic_template}` : '', Object.keys(tr.set_fields).length ? `＋ ${Object.keys(tr.set_fields).length} ${t('rt.fields')}` : '', tr.remove_fields.length ? `− ${tr.remove_fields.length} ${t('rt.fields')}` : '', tr.add_envelope ? t('rt.envelope') : ''].filter(Boolean).concat(!tr.topic_template && !Object.keys(tr.set_fields).length && !tr.remove_fields.length && !tr.add_envelope ? [t('rt.passthrough')] : []) },
  ]
  const dests = def.destinations
  const nat = 32 + 4 * (BW + GAP) + BW, off = Math.max(0, Math.floor(((cvSz.w || 0) - nat) / 2))   // блоковете са по средата на платното
  const colX = (c: number) => 16 + off + c * (BW + GAP)
  const W = Math.max(nat, cvSz.w || 0)
  const H = Math.max(BH + 40, dests.length * (BH - 20) + 40)
  const destY = (i: number) => 20 + i * (BH - 20)
  const midY = H / 2 - BH / 2
  const bridgeName = (id: string) => (brs.data ?? []).find((b) => b.id === id)?.name ?? id.slice(0, 8)
  const destTitle = (d: Definition['destinations'][number]) => (d.type === 'http' ? 'HTTP' : t('rt.local'))
  const edges: { d: string; on: boolean }[] = []
  for (let c = 0; c < 3; c++) edges.push({ d: `M${colX(c) + BW},${midY + BH / 2} L${colX(c + 1)},${midY + BH / 2}`, on: !!trace })
  dests.forEach((_d, i) => { const x0 = colX(3) + BW, y0 = midY + BH / 2, x1 = colX(4), y1 = destY(i) + (BH - 30) / 2; edges.push({ d: `M${x0},${y0} C${x0 + GAP / 2 + 8},${y0} ${x1 - GAP / 2 - 8},${y1} ${x1},${y1}`, on: !!trace }) })
  const matched = trace?.some((x) => x.decision === 'match_forward')
  const selTitle = sel.k === 'dst' ? `${t('rt.b_dst')} ${sel.i + 1}` : blocks.find((b) => b.sel.k === sel.k)?.title

  const props = (
    <div className="rt-props">
      {sel.k === 'src' && <>
        <label>{t('rt.broker')}<select className="rt-in" disabled={!ok} value={def.source.broker} onChange={(e) => patch((d) => { d.source.broker = e.target.value })}><option value="local">{t('rt.local')}</option></select></label>
        <label>{t('rt.topic_filter')}<input className="rt-in rt-mono" disabled={!ok} value={def.source.topic_filter} onChange={(e) => patch((d) => { d.source.topic_filter = e.target.value })} /></label>
        <p className="rt-dim">{t('rt.src_hint')}</p></>}
      {sel.k === 'topic' && <>
        <label>{t('rt.include')}<textarea className="rt-in rt-mono" rows={3} disabled={!ok} value={def.conditions.topic.include.join('\n')} onChange={(e) => patch((d) => { d.conditions.topic.include = lines(e.target.value) })} /></label>
        <label>{t('rt.exclude')}<textarea className="rt-in rt-mono" rows={2} disabled={!ok} value={def.conditions.topic.exclude.join('\n')} onChange={(e) => patch((d) => { d.conditions.topic.exclude = lines(e.target.value) })} /></label>
        <p className="rt-dim">{t('rt.topic_hint')}</p>
        {matching.length > 0 && <div className="rt-chips">{matching.slice(0, 6).map((s, i) => <button type="button" key={i} className="rt-chipb rt-mono" onClick={() => { setTestTopic(s.topic); setTestPayload(s.payload); setTab('test') }}>{s.topic}</button>)}</div>}</>}
      {sel.k === 'payload' && <>
        <label>{t('rt.mode')}<select className="rt-in" disabled={!ok} value={def.conditions.payload.mode} onChange={(e) => patch((d) => { d.conditions.payload.mode = e.target.value })}><option value="all">{t('rt.mode_all')}</option><option value="any">{t('rt.mode_any')}</option></select></label>
        {terms.map((x: any, i: number) => isGroup(x) ? <div key={i} className="rt-dim">[{x.mode}: {x.terms.length}]</div> : (
          <div key={i} className="rt-term">
            <input className="rt-in rt-mono" disabled={!ok} value={x.path} onChange={(e) => patch((d) => { (d.conditions.payload.terms[i] as any).path = e.target.value })} aria-label={t('rt.path')} />
            <select className="rt-in" disabled={!ok} value={x.op} onChange={(e) => patch((d) => { (d.conditions.payload.terms[i] as any).op = e.target.value })} aria-label={t('rt.op')}>{OPS.map((o) => <option key={o}>{o}</option>)}</select>
            <input className="rt-in" disabled={!ok || x.op === 'exists'} value={x.value ?? ''} onChange={(e) => patch((d) => { const v = e.target.value; (d.conditions.payload.terms[i] as any).value = v !== '' && !isNaN(Number(v)) ? Number(v) : v })} aria-label={t('rt.value')} />
            {ok && <button type="button" className="rt-btn rt-btn--sm" onClick={() => patch((d) => { d.conditions.payload.terms.splice(i, 1) })} aria-label={t('ui.delete')}>✕</button>}
          </div>))}
        {ok && <button type="button" className="rt-btn" onClick={() => patch((d) => { d.conditions.payload.terms.push({ path: '$.decoded.portnum', op: 'eq', value: 'TELEMETRY_APP' }) })}>＋ {t('rt.add_term')}</button>}</>}
      {sel.k === 'transform' && <>
        <label>{t('rt.topic_tpl')}<input className="rt-in rt-mono" disabled={!ok} value={tr.topic_template ?? ''} placeholder="{topic}" onChange={(e) => patch((d) => { d.transform.topic_template = e.target.value || null })} /></label>
        <label>{t('rt.set_fields')}<textarea className="rt-in rt-mono" rows={3} disabled={!ok} placeholder="source=mesh" value={Object.entries(tr.set_fields).map(([k, v]) => `${k}=${v}`).join('\n')} onChange={(e) => patch((d) => { d.transform.set_fields = Object.fromEntries(lines(e.target.value).filter((l) => l.includes('=')).map((l) => [l.slice(0, l.indexOf('=')).trim(), l.slice(l.indexOf('=') + 1).trim()])) })} /></label>
        <label>{t('rt.remove_fields')}<input className="rt-in rt-mono" disabled={!ok} value={tr.remove_fields.join(', ')} onChange={(e) => patch((d) => { d.transform.remove_fields = e.target.value.split(',').map((x) => x.trim()).filter(Boolean) })} /></label>
        <label className="rt-chk"><input type="checkbox" disabled={!ok} checked={tr.add_envelope} onChange={(e) => patch((d) => { d.transform.add_envelope = e.target.checked })} /> {t('rt.envelope')}</label></>}
      {sel.k === 'dst' && dests[sel.i] && (() => { const i = sel.i, d0 = dests[i]; return <>
        <label>{t('rt.target')}<select className="rt-in" disabled={!ok} value={d0.type === 'http' ? 'http' : d0.target} onChange={(e) => patch((d) => { const v = e.target.value; if (v === 'http') { d.destinations[i].type = 'http'; d.destinations[i].target = 'http' } else { d.destinations[i].type = 'mqtt'; d.destinations[i].target = v } })}>
          <option value="local">{t('rt.local')}</option><option value="http">HTTP</option></select></label>
        <label>{t('rt.topic_tpl')}<input className="rt-in rt-mono" disabled={!ok} value={d0.topic_template} onChange={(e) => patch((d) => { d.destinations[i].topic_template = e.target.value })} /></label>
        {d0.type === 'http' && <label>URL<input className="rt-in rt-mono" disabled={!ok} value={d0.url ?? ''} onChange={(e) => patch((d) => { d.destinations[i].url = e.target.value })} /></label>}
        <div className="rt-row2"><label>QoS<select className="rt-in" disabled={!ok} value={d0.qos} onChange={(e) => patch((d) => { d.destinations[i].qos = Number(e.target.value) })}>{[0, 1, 2].map((q) => <option key={q}>{q}</option>)}</select></label>
          <label className="rt-chk"><input type="checkbox" disabled={!ok} checked={d0.retain} onChange={(e) => patch((d) => { d.destinations[i].retain = e.target.checked })} /> retain</label></div>
        {ok && dests.length > 1 && <button type="button" className="rt-btn" onClick={() => { patch((d) => { d.destinations.splice(i, 1) }); setSel({ k: 'dst', i: 0 }) }}>✕ {t('rt.del_dest')}</button>}</> })()}
    </div>
  )

  const canvas = (
    <div className="rt-rt__scroll" ref={cvRef}><div className={`rt-rt__cv${trace ? (matched ? ' ok' : ' bad') : ''}`} style={{ width: W, height: H }}>
      <svg width={W} height={H} className="rt-rt__edges" aria-hidden="true">
        {edges.map((e, i) => <g key={i}><path d={e.d} className="rt-rt__e" /><path d={e.d} className="rt-rt__e rt-rt__e--flow" /></g>)}
      </svg>
      {blocks.map((b, c) => (
        <button type="button" key={b.kind} className={`rt-rb rt-rb--${b.kind}${same(sel, b.sel) ? ' sel' : ''}`} style={{ left: colX(c), top: midY, width: BW, height: BH }} onClick={() => setSel(b.sel)}>
          <span className="rt-rb__h"><i>{b.icon}</i>{b.title}</span>
          {b.lines.slice(0, 4).map((l, i) => <span key={i} className="rt-rb__l">{l}</span>)}
          <span className="rt-rb__dot" />
        </button>))}
      {dests.map((d, i) => (
        <button type="button" key={i} className={`rt-rb rt-rb--dst${same(sel, { k: 'dst', i }) ? ' sel' : ''}`} style={{ left: colX(4), top: destY(i), width: BW, height: BH - 30 }} onClick={() => setSel({ k: 'dst', i })}>
          <span className="rt-rb__h"><i>⇱</i>{t('rt.b_dst')} {i + 1}</span>
          <span className="rt-rb__l"><b>{destTitle(d)}</b></span><span className="rt-rb__l">{d.topic_template}</span><span className="rt-rb__l rt-dim">QoS {d.qos}{d.retain ? ' · retain' : ''}</span>
          {trace && matched && <span className="rt-rb__ok">✓</span>}
          <span className="rt-rb__dot" />
        </button>))}
    </div></div>
  )

  return (
    <div className={`rt rt--${variant}`}>
      <Head title={t('nav.routing')} sub={t('rt.sub')} actions={<>
        {ok && <button type="button" className="rt-btn" onClick={() => fresh()}>＋ {t('rt.new')}</button>}
        {ok && <button type="button" className="rt-btn rt-btn--accent" disabled={busy || !dirty} onClick={() => void save(false)}>{t('rt.save')}</button>}
        {ok && <button type="button" className="rt-btn rt-btn--accent" disabled={busy || !ruleId && !dirty} onClick={() => void save(true)}>{t('rt.publish')}</button>}
        <button type="button" className="rt-btn" disabled={busy} onClick={() => void dry()}>▶ {t('rt.test')}</button></>} />
      <div className="rt-rules" role="tablist" aria-label={t('rt.rules')}>
        {L.map((r) => (
          <button type="button" key={r.id} role="tab" aria-selected={r.id === ruleId} className={`rt-rule${r.id === ruleId ? ' on' : ''}`} onClick={() => load(r)}>
            <i className={r.enabled ? 'on' : ''} /><b>{r.name}</b>
            <Tip text={t('rt.h.chip', { f: num(r.stats.forwarded), m: num(r.stats.matched), e: num(r.stats.errors) })}><span className="rt-dim" tabIndex={0}>{short(r.stats.forwarded)} / {short(r.stats.matched)}{r.stats.errors ? ` · ✕${r.stats.errors}` : ''}</span></Tip>
          </button>))}
        {!ruleId && <span className="rt-rule on"><i className="new" /><b>{def.name || t('rt.unsaved')}</b></span>}
        {!L.length && !dirty && <span className="rt-dim">{t('rt.none')}</span>}
        <span className="rt-sp" />
        {ok && (tpls.data ?? []).length > 0 && (
          <label className="rt-tpl">{t('rt.tpl')}<select className="rt-in" value="" onChange={(e) => { const x = (tpls.data ?? []).find((q) => q.id === e.target.value); if (x) fresh(x) }}><option value="">—</option>{(tpls.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</select></label>)}
      </div>
      {err && <div className="rt-err">{err}</div>}
      <Panel title={def.name || t('rt.unsaved')} sub={<>{dirty || !ruleId ? <Pill tone="warn">{t('rt.dirty')}</Pill> : <Pill tone="ok">{t('rt.clean')}</Pill>}{ruleId && L.find((r) => r.id === ruleId) && <> <Pill>v{L.find((r) => r.id === ruleId)!.current_version}</Pill> <Pill tone={L.find((r) => r.id === ruleId)!.enabled ? 'ok' : 'muted'}>{L.find((r) => r.id === ruleId)!.enabled ? t('rt.on') : t('rt.off')}</Pill></>}</>}
        actions={ruleId && ok ? <><button type="button" className="rt-btn rt-btn--sm" onClick={() => { const r = L.find((q) => q.id === ruleId); if (r) void toggle(r) }}>{L.find((r) => r.id === ruleId)?.enabled ? t('rt.disable') : t('rt.enable')}</button><button type="button" className="rt-btn rt-btn--sm" onClick={() => { const r = L.find((q) => q.id === ruleId); if (r) void remove(r) }} aria-label={t('ui.delete')}>✕</button></> : undefined}>
        <VizSwitch id="rt-view" views={[
          { id: 'flow', label: t('rt.v_flow'), render: () => (
            <>
              {canvas}
              {ok && <div className="rt-palette"><span className="rt-dim">{t('rt.palette')}:</span>
                <button type="button" className="rt-pb rt-pb--pay" onClick={() => { patch((d) => { d.conditions.payload.terms.push({ path: '$.decoded.portnum', op: 'eq', value: 'TELEMETRY_APP' }) }); setSel({ k: 'payload' }) }}>{'{ }'} {t('rt.add_term')}</button>
                <button type="button" className="rt-pb rt-pb--trf" onClick={() => { patch((d) => { d.transform.add_envelope = true }); setSel({ k: 'transform' }) }}>⟳ {t('rt.add_transform')}</button>
                <button type="button" className="rt-pb rt-pb--dst" onClick={() => { patch((d) => { d.destinations.push({ type: 'mqtt', target: 'local', topic_template: '{topic}', qos: 0, retain: false }) }); setSel({ k: 'dst', i: dests.length }) }}>⇱ {t('rt.add_dest')}</button></div>}
            </>) },
          { id: 'json', label: 'JSON', render: () => <pre className="rt-pre rt-pre--tall">{JSON.stringify(def, null, 2)}</pre> },
          { id: 'sum', label: t('rt.v_sum'), render: () => (
            <table className="rt-table"><tbody>
              <tr><th>{t('rt.b_src')}</th><td className="rt-mono">{def.source.broker} · {def.source.topic_filter}</td></tr>
              <tr><th>{t('rt.b_topic')}</th><td className="rt-mono">{def.conditions.topic.include.join(', ') || '—'}{def.conditions.topic.exclude.length ? ` · − ${def.conditions.topic.exclude.join(', ')}` : ''}</td></tr>
              <tr><th>{t('rt.b_payload')}</th><td className="rt-mono">{terms.length ? `${def.conditions.payload.mode}: ${terms.map((x: any) => (isGroup(x) ? '[…]' : `${x.path} ${x.op} ${x.value ?? ''}`)).join(' ; ')}` : '—'}</td></tr>
              <tr><th>{t('rt.b_transform')}</th><td className="rt-mono">{tr.topic_template || '—'}</td></tr>
              <tr><th>{t('rt.dests')} ({dests.length})</th><td className="rt-mono">{dests.map((d) => `${destTitle(d)}: ${d.topic_template} (qos ${d.qos})`).join(' ; ')}</td></tr>
              <tr><th>{t('rt.stats')}</th><td>{ruleId && L.find((r) => r.id === ruleId) ? `${num(L.find((r) => r.id === ruleId)!.stats.matched)} / ${num(L.find((r) => r.id === ruleId)!.stats.forwarded)} / ${num(L.find((r) => r.id === ruleId)!.stats.errors)}` : '—'}</td></tr>
            </tbody></table>) },
        ]} />
      </Panel>
      <div className="rt-grid">
        <Panel title={selTitle ?? t('rt.props')} sub={t('rt.props_sub')}><div className="rt-ptone" style={{ ['--k' as any]: `var(--k-${sel.k === 'src' ? 'src' : sel.k === 'topic' ? 'flt' : sel.k === 'payload' ? 'pay' : sel.k === 'transform' ? 'trf' : 'dst'})` }}>{props}</div></Panel>
        <Panel title={t('rt.general')} sub={t('rt.general_sub')}>
          <div className="rt-props">
            <label>{t('rt.name')}<input className="rt-in" disabled={!ok} value={def.name} onChange={(e) => patch((d) => { d.name = e.target.value })} /></label>
            <label>{t('rt.desc')}<textarea className="rt-in" rows={2} disabled={!ok} value={def.description ?? ''} onChange={(e) => patch((d) => { d.description = e.target.value })} /></label>
            <div className="rt-row2">
              <label>{t('rt.priority')}<input type="number" className="rt-in" disabled={!ok} value={def.priority} onChange={(e) => patch((d) => { d.priority = Number(e.target.value) || 100 })} /></label>
              <label>{t('rt.exec')}<select className="rt-in" disabled={!ok} value={def.execution_mode} onChange={(e) => patch((d) => { d.execution_mode = e.target.value })}><option value="first_match">{t('rt.first_match')}</option><option value="all_match">{t('rt.all_match')}</option></select></label>
              <label>{t('rt.on_fail')}<select className="rt-in" disabled={!ok} value={def.error_policy.on_destination_failure} onChange={(e) => patch((d) => { d.error_policy.on_destination_failure = e.target.value })}><option value="continue">{t('rt.continue')}</option><option value="halt">{t('rt.halt')}</option></select></label>
            </div>
            <label className="rt-chk"><input type="checkbox" disabled={!ok} checked={def.error_policy.dead_letter} onChange={(e) => patch((d) => { d.error_policy.dead_letter = e.target.checked })} /> {t('rt.dead_letter')}</label>
          </div>
        </Panel>
        <Panel title={t('rt.test_title')} sub={t('rt.test_sub')} actions={<div className="rt-seg"><button type="button" className={tab === 'cfg' ? 'on' : ''} onClick={() => setTab('cfg')}>{t('rt.message')}</button><button type="button" className={tab === 'test' ? 'on' : ''} onClick={() => setTab('test')}>{t('rt.result')}</button></div>}>
          {tab === 'cfg' ? (
            <div className="rt-props">
              <label>{t('rt.topic')}<input className="rt-in rt-mono" data-raw value={testTopic} onChange={(e) => setTestTopic(e.target.value)} /></label>
              <label>Payload (JSON)<textarea className="rt-in rt-mono" rows={4} value={testPayload} onChange={(e) => setTestPayload(e.target.value)} /></label>
              <div className="rt-btns"><button type="button" className="rt-btn rt-btn--accent" disabled={busy} onClick={() => void dry()}>▶ {t('rt.run')}</button><button type="button" className="rt-btn" disabled={busy} onClick={() => void validate()}>✓ {t('rt.validate')}</button></div>
              {valid && <div className={valid.errors?.length ? 'rt-err' : 'rt-okb'}>{valid.errors?.length ? valid.errors.join(' | ') : t('rt.valid_ok')}{valid.warnings?.map((w, i) => <div key={i} className="warn">⚠ {w}</div>)}</div>}
            </div>
          ) : !trace ? <Empty>{t('rt.no_result')}</Empty> : (
            <div>{trace.map((x, i) => (
              <div key={i} className={`rt-trace ${x.decision === 'match_forward' ? 'ok' : 'bad'}`}>
                <div className="rt-trace__h"><b>{x.decision === 'match_forward' ? `✓ ${t('rt.matched')}` : `✕ ${t('rt.not_matched')}`}</b> <NodeText className="rt-mono rt-dim" text={x.input_topic} /></div>
                {x.error && <div className="danger">{x.error}</div>}
                <ol className="rt-tl">{(x.steps ?? []).map((s, j) => <li key={j}><span className="ok">✓</span>{s.step}</li>)}</ol>
                {(x.outputs ?? []).map((o, j) => <div key={j} className="rt-mono">→ {o.target}: {o.topic} <span className="rt-dim">(qos {o.qos}{o.retain ? ', retain' : ''})</span></div>)}
              </div>))}</div>)}
        </Panel>
      </div>
      {dialog}
    </div>
  )
}
