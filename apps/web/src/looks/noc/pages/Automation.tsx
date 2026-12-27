/* Автоматизация „ако → то“: правилата като конвейер (събитие → условия → действия), шаблони с един клик, двигател (броячи, паритет).
 * Каналите за известия и разширените правила: ?advanced=1 (в рамката на облика). */
import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { can } from '../../../core/perms'
import { useLive } from '../../../core/live'
import { Link, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import AutomationPanel from '../../../components/AutomationPanel'
import NotifyCenter from '../../../components/NotifyCenter'
import { Card, Kpi, PageTitle } from '../kit'
import { ago, num, short } from '../viz'
import { flashTo } from '../../../core/flash'
import { useConfirm } from '../../_shared/admin/common'
import { HelpQ } from '../../_shared/help'

type Rule = { id: string; name: string; enabled: boolean; origin: string; trigger: { kind: string; params: Record<string, any> }; conditions: { field: string; op: string; value: any }[]; actions: { type: string; params: Record<string, any> }[]; last_run: { ts: string; status: string } | null; fires_24h: number }
type Tpl = { id: string; title: string; rule: { name: string; trigger: Rule['trigger']; conditions: Rule['conditions']; actions: Rule['actions']; limits?: object } }
type Chan = { id: string; name: string; kind: string; enabled?: boolean }
type Stats = { mode: string; rules: number; counters: Record<string, number>; events_out: { enabled: boolean; kinds: string[] }; cpu: { process_s: number } }
const opSym: Record<string, string> = { eq: '=', ne: '≠', gt: '>', gte: '≥', lt: '<', lte: '≤', contains: '∋', exists: '∃', in: '∈' }

function Flow({ r, chans }: { r: { trigger: Rule['trigger']; conditions: Rule['conditions']; actions: Rule['actions'] }; chans: Chan[] }) {
  return (
    <div className="noc-flow">
      <span className="noc-flow__n noc-flow__n--t"><small>{t('noc.auto.when')}</small>{r.trigger.kind}{Object.keys(r.trigger.params ?? {}).length > 0 && <em> {Object.entries(r.trigger.params).map(([k, v]) => `${k} ${v}`).join(' · ').slice(0, 44)}</em>}</span>
      <span className="noc-flow__a">→</span>
      <span className="noc-flow__n noc-flow__n--c"><small>{t('noc.auto.if')}</small>{r.conditions.length ? r.conditions.map((c) => `${c.field} ${opSym[c.op] ?? c.op} ${Array.isArray(c.value) ? c.value.join(',') : c.value ?? ''}`).join(' & ').slice(0, 50) : t('noc.auto.always')}</span>
      <span className="noc-flow__a">→</span>
      <span className="noc-flow__n noc-flow__n--a"><small>{t('noc.auto.then')}</small>{r.actions.map((a) => `${a.type}${a.params?.channel_id ? ' → ' + (chans.find((c) => c.id === a.params.channel_id)?.name ?? '…') : ''}`).join(' · ')}</span>
    </div>
  )
}

/** Канали, преглед на сутрешния бриф и разширените правила — в рамката на облика, не като отделен „стар“ екран. */
function Advanced({ me }: { me: PageProps['me'] }) {
  const [digest, setDigest] = useState<string | null>(null)
  useEffect(() => {
    const load = () => api('/v1/notifications/digest').then((r: any) => setDigest(r.text)).catch(() => {})
    load(); const i = setInterval(load, 60_000); return () => clearInterval(i)
  }, [])
  return (
    <div className="mon">
      <PageTitle title={t('noc.auto.adv_title')} sub={t('noc.auto.adv_sub')} actions={<Link to="/automation" className="noc-act">← {t('nav.automation')}</Link>} />
      <div id="notify"><NotifyCenter me={me} /></div>
      {digest && <Card title={t('noc.auto.digest')} sub={t('noc.auto.digest_sub')}><pre className="noc-pre" style={{ maxHeight: 'none' }}>{digest}</pre></Card>}
      <div className="ops-skin"><AutomationPanel me={me} /></div>
    </div>
  )
}

export default function NocAutomation({ me }: PageProps) {
  useLang()
  const { query } = useRoute()
  if (query.get('advanced') === '1') return <Advanced me={me} />
  return <Auto me={me} />
}

function Auto({ me }: { me: PageProps['me'] }) {
  const toast = useToast()
  const { ask, dialog } = useConfirm()
  const rules = useLive<Rule[]>('/v1/automation', { interval: 8000 })
  const tpls = useLive<Tpl[]>('/v1/automation/templates')
  const chans = useLive<Chan[]>('/v1/channels', { interval: 20_000 })
  const stats = useLive<Stats>('/v1/automation/stats', { interval: 8000 })
  const [chan, setChan] = useState('')
  const C = chans.data ?? []
  const canCreate = can(me.perms, 'automation', 'operate'), admin = can(me.perms, 'automation', 'configure')
  const user = (rules.data ?? []).filter((r) => r.origin !== 'parity')
  const fired = user.reduce((a, r) => a + r.fires_24h, 0)
  const cid = chan || C[0]?.id || ''
  async function use(tp: Tpl) {
    const rule = JSON.parse(JSON.stringify(tp.rule)) as Tpl['rule']
    rule.actions.forEach((a) => { if ('channel_id' in (a.params ?? {})) a.params.channel_id = cid })
    try { await api('/v1/automation', { method: 'POST', body: JSON.stringify({ ...rule, enabled: false }) }); toast.push('success', t('noc.auto.created')); await rules.refresh() } catch (e: any) { toast.push('danger', e.message) }
  }
  async function tog(r: Rule) { try { await api(`/v1/automation/${r.id}/${r.enabled ? 'disable' : 'enable'}`, { method: 'POST' }); await rules.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  async function del(r: Rule) { if (!(await ask(t('noc.auto.confirm_del', { n: r.name })))) return; try { await api(`/v1/automation/${r.id}`, { method: 'DELETE' }); await rules.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  const ct = stats.data?.counters
  const funnel = useMemo(() => (ct ? [['events', ct.events], ['fired', ct.fired], ['skipped', ct.skipped], ['errors', ct.errors]] as [string, number][] : []), [ct])
  const maxF = Math.max(1, ...funnel.map((x) => x[1]))
  return (
    <>
      <PageTitle title={t('nav.automation')} sub={t('noc.auto.sub')} actions={<Link to="/automation?advanced=1" className="noc-act">{t('noc.auto.channels_btn', { n: C.length })} →</Link>} />
      <div id="notify"><NotifyCenter me={me} /></div>
      <div className="noc-kpis noc-kpis--4">
        <Kpi label={t('noc.auto.rules')} value={user.length} note={`${user.filter((r) => r.enabled).length} ${t('noc.auto.on')}`} onClick={() => flashTo('noc-auto-rules', { behavior: 'smooth' })} hint={t('noc.auto.rules_hint')} />
        <Kpi label={t('noc.auto.fired')} value={short(fired)} color="var(--status-success)" note={t('noc.auto.fired_note')} onClick={() => flashTo('noc-auto-funnel', { behavior: 'smooth' })} hint={t('noc.auto.fired_hint')} />
        <Kpi label={t('noc.auto.errors')} value={ct?.errors ?? '—'} color={ct?.errors ? 'var(--status-danger)' : 'var(--status-success)'} onClick={() => flashTo('noc-auto-funnel', { behavior: 'smooth' })} hint={t('noc.auto.errors_hint')} />
        <Kpi label={t('noc.auto.engine')} value={stats.data?.mode === 'new' ? t('noc.auto.new') : t('noc.auto.legacy')} color="var(--status-info)" note={t('noc.auto.engine_note')} to="/automation?advanced=1" hint={t('noc.auto.engine_hint')} />
      </div>
      <Card id="noc-auto-rules" title={t('noc.auto.my')} sub={t('noc.auto.my_sub')} hint={t('h.automation.rules')} flush>
        {!user.length ? <div className="noc-empty">{t('noc.auto.empty')}</div> : (
          <div className="noc-rules">{user.map((r) => (
            <div key={r.id} className={`noc-rule${r.enabled ? '' : ' off'}`}>
              <div className="noc-rule__h"><b>{r.name}</b><span className={`noc-tag ${r.enabled ? 'noc-tag--ok' : ''}`}>{r.enabled ? t('noc.auto.on') : t('noc.auto.off')}</span><span className="noc-sp" />
                <span className="noc-dim">{r.last_run ? `${t('noc.auto.last')} ${ago(r.last_run.ts)} · ${r.last_run.status}` : t('noc.auto.never')}</span><b title={t('noc.auto.fired_hint')}>{num(r.fires_24h)}×</b>
                {admin && <button type="button" className="noc-act" onClick={() => tog(r)}>{r.enabled ? '⏸' : '▶'}</button>}{(admin || (canCreate && !r.enabled)) && <button type="button" className="noc-act noc-act--danger" onClick={() => del(r)} aria-label={t('ui.delete')}>✕</button>}</div>
              <Flow r={r} chans={C} />
            </div>))}</div>)}
      </Card>
      <div className="noc-grid noc-g21">
        <Card title={t('noc.auto.tpl')} sub={t('noc.auto.tpl_sub')} hint={t('h.automation.tpl')} actions={C.length > 0 && <label className="noc-inline">{t('noc.auto.channel')}: <select value={cid} onChange={(e) => setChan(e.target.value)}>{C.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.kind})</option>)}</select></label>}>
          {!C.length && <div className="noc-note">{t('noc.auto.no_channel')} <Link to="/automation?advanced=1" className="noc-link">{t('noc.auto.channels_btn', { n: 0 })} →</Link></div>}
          <div className="noc-tpls">{(tpls.data ?? []).map((tp) => (
            <div key={tp.id} className="noc-tpl"><b>{tp.title}</b><Flow r={tp.rule} chans={C} />{canCreate && <button type="button" className="noc-act noc-act--primary" disabled={!cid} onClick={() => use(tp)}>{t('noc.auto.use')}</button>}</div>))}</div>
        </Card>
        <Card id="noc-auto-funnel" title={t('noc.auto.engine')} sub={t('noc.auto.funnel')} hint={t('h.automation.funnel')}>
          <div className="noc-hbars">{funnel.map(([k, v]) => <div key={k}><span>{t(`noc.auto.c.${k}`)}</span><i style={{ width: `${(v / maxF) * 100}%`, background: k === 'errors' ? 'var(--status-danger)' : k === 'fired' ? 'var(--status-success)' : undefined }} /><b>{short(v)}</b></div>)}</div>
          <div className="noc-dim" style={{ marginTop: 10 }}>{t('noc.auto.out')}: {stats.data?.events_out.enabled ? t('noc.auto.on') : t('noc.auto.off')} · {stats.data?.events_out.kinds.length ?? 0} {t('noc.auto.kinds')} <HelpQ text={t('h.automation.events_out')} /></div>
        </Card>
      </div>
      {dialog}
    </>
  )
}
