/* Автоматизация „ако → то“ в метро езика: всяко правило е маршрут с три спирки — Т (тригер, кога) → У (условия) → Д (действие, къде).
 * Шаблони с един клик (създават се изключени), двигателят като фуния (събития → изпълнени → пропуснати → грешки), каналите за известия. */
import { useMemo, useState } from 'react'
import { api } from '../../../api'
import { VizSwitch } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import { useConfirm, useDo } from '../../_shared/admin/common'
import type { PageProps } from '../../types'
import NotifyCenter from '../../../components/NotifyCenter'
import { Empty, Kpi, PageHead, Pill, SpPanel, ago, num } from '../kit'
import { flashTo } from '../../../core/flash'
import { HelpQ } from '../../_shared/help'

type Rule = { id: string; name: string; enabled: boolean; origin: string; trigger: { kind: string; params: Record<string, any> }; conditions: { field: string; op: string; value: any }[]; actions: { type: string; params: Record<string, any> }[]; last_run: { ts: string; status: string } | null; fires_24h: number }
type Tpl = { id: string; title: string; rule: { name: string; trigger: Rule['trigger']; conditions: Rule['conditions']; actions: Rule['actions'] } }
type Chan = { id: string; name: string; kind: string; enabled?: boolean }
type Stats = { mode: string; rules: number; counters: Record<string, number>; events_out: { enabled: boolean; kinds: string[] } }
const OP: Record<string, string> = { eq: '=', ne: '≠', gt: '>', gte: '≥', lt: '<', lte: '≤', contains: '∋', exists: '∃', in: '∈' }

function Route3({ r, chans }: { r: { trigger: Rule['trigger']; conditions: Rule['conditions']; actions: Rule['actions'] }; chans: Chan[] }) {
  const tp = Object.entries(r.trigger.params ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ')
  return (
    <div className="sp-route3">
      <span style={{ ['--c' as any]: 'var(--cat-1)' }}><small>{t('sp2.auto.when')}</small><b>{t(`sp2.auto.trg.${r.trigger.kind}`) !== `sp2.auto.trg.${r.trigger.kind}` ? t(`sp2.auto.trg.${r.trigger.kind}`) : r.trigger.kind}</b>{tp && <span className="sp-dim">{tp.slice(0, 60)}</span>}</span>
      <i />
      <span style={{ ['--c' as any]: 'var(--cat-3)' }}><small>{t('sp2.auto.if')}</small><b>{r.conditions.length ? r.conditions.map((c) => `${c.field} ${OP[c.op] ?? c.op} ${Array.isArray(c.value) ? c.value.join(',') : c.value ?? ''}`).join(' & ').slice(0, 70) : t('sp2.auto.always')}</b></span>
      <i />
      <span style={{ ['--c' as any]: 'var(--cat-2)' }}><small>{t('sp2.auto.then')}</small><b>{r.actions.map((a) => `${a.type}${a.params?.channel_id ? ` → ${chans.find((c) => c.id === a.params.channel_id)?.name ?? '…'}` : ''}`).join(' · ')}</b></span>
    </div>
  )
}

export default function SpAutomation({ me }: PageProps) {
  useLang()
  const rules = useLive<Rule[]>('/v1/automation', { interval: 8000 })
  const tpls = useLive<Tpl[]>('/v1/automation/templates')
  const chans = useLive<Chan[]>('/v1/channels', { interval: 20_000 })
  const stats = useLive<Stats>('/v1/automation/stats', { interval: 8000 })
  const run = useDo(); const { ask, dialog } = useConfirm()
  const [chan, setChan] = useState('')
  const C = chans.data ?? []
  const canCreate = can(me.perms, 'automation', 'operate'), admin = can(me.perms, 'automation', 'configure')
  const user = (rules.data ?? []).filter((r) => r.origin !== 'parity')
  const cid = chan || C[0]?.id || ''
  const use = async (tp: Tpl) => {
    const rule = JSON.parse(JSON.stringify(tp.rule)) as Tpl['rule']
    rule.actions.forEach((a) => { if ('channel_id' in (a.params ?? {})) a.params.channel_id = cid })
    if (await run(() => api('/v1/automation', { method: 'POST', body: JSON.stringify({ ...rule, enabled: false }) }), t('sp2.auto.created'))) void rules.refresh()
  }
  const tog = async (r: Rule) => { if (await run(() => api(`/v1/automation/${r.id}/${r.enabled ? 'disable' : 'enable'}`, { method: 'POST' }), t('sp.saved'))) void rules.refresh() }
  const del = async (r: Rule) => { if (await ask(t('sp2.auto.del_q', { n: r.name })) && await run(() => api(`/v1/automation/${r.id}`, { method: 'DELETE' }), t('sp.saved'))) void rules.refresh() }
  const ct = stats.data?.counters
  const funnel = useMemo(() => (ct ? ([['events', ct.events, 'var(--cat-1)'], ['fired', ct.fired, 'var(--status-success)'], ['skipped', ct.skipped, 'var(--text-muted)'], ['errors', ct.errors, 'var(--status-danger)']] as [string, number, string][]) : []), [ct])
  const mxF = Math.max(1, ...funnel.map((x) => x[1] ?? 0))
  const fired = user.reduce((a, r) => a + r.fires_24h, 0)
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp2.auto.kicker')} title={t('nav.automation')} sub={t('sp2.auto.sub')} actions={<>{([['grafana', '/automation/grafana', 'Grafana'], ['n8n', '/automation/n8n', 'n8n'], ['ha', '/automation/home-assistant', 'Home Assistant']] as const).filter(([m]) => !me.modules || me.modules.includes(m)).map(([m, to, n]) => <Link key={m} to={to} className="sp-btn">{n} →</Link>)}</>} />
      <div id="notify"><NotifyCenter me={me} /></div>
      <div className="sp-kpis sp-kpis--4">
        <Kpi label={t('sp2.auto.rules')} value={user.length} note={t('sp2.auto.on_n', { n: user.filter((r) => r.enabled).length })} hint={t('sp.auto.rules_h')} onClick={() => flashTo('sp-auto-rules', { behavior: 'smooth' })} />
        <Kpi label={t('sp2.auto.fired')} value={num(fired)} color="var(--status-success)" note={t('sp2.win24')} hint={t('sp.auto.fired_h')} onClick={() => flashTo('sp-auto-rules', { behavior: 'smooth' })} />
        <Kpi label={t('sp2.auto.errors')} value={ct?.errors ?? '—'} color={ct?.errors ? 'var(--status-danger)' : 'var(--status-success)'} hint={t('sp.auto.errors_h')} onClick={() => flashTo('sp-auto-rules', { behavior: 'smooth' })} />
        <Kpi label={t('sp2.auto.chans')} value={C.length} color="var(--cat-3)" note={C.map((c) => c.kind).slice(0, 3).join(' · ')} to="/automation#notify" hint={t('h.automation.chans')} />
      </div>
      <SpPanel id="sp-auto-rules" title={t('sp2.auto.my')} sub={t('sp2.auto.my_sub')} hint={t('sp2.auto.my_h')}>
        {!user.length ? <Empty>{t('sp2.auto.empty')}</Empty> : (
          <VizSwitch id="sp-auto" defaultView="routes" views={[
            { id: 'routes', label: t('sp2.auto.v_routes'), render: () => (
              <div className="sp-rules">{user.map((r) => (
                <div key={r.id} className={`sp-arule${r.enabled ? '' : ' off'}`}>
                  <div className="sp-arule__h"><b>{r.name}</b><Pill tone={r.enabled ? 'ok' : ''}>{r.enabled ? t('sp2.auto.on') : t('sp2.auto.off')}</Pill>
                    <span className="sp-dim">{r.last_run ? t('sp2.auto.last', { a: ago(r.last_run.ts), s: r.last_run.status }) : t('sp2.auto.never')}</span><span className="sp-sp" /><b title={t('sp.auto.fires_h')}>{num(r.fires_24h)}×</b>
                    {admin && <button type="button" className="sp-btn sp-btn--sm" onClick={() => void tog(r)}>{r.enabled ? `⏸ ${t('sp2.auto.pause')}` : `▶ ${t('sp2.auto.start')}`}</button>}
                    {(admin || (canCreate && !r.enabled)) && <button type="button" className="sp-btn sp-btn--sm sp-btn--danger" onClick={() => void del(r)} aria-label={t('sp.adm.delete')}>✕</button>}</div>
                  <Route3 r={r} chans={C} />
                </div>))}</div>) },
            { id: 'table', label: t('sp.viz.table'), render: () => (
              <div className="sp-scroll"><table className="sp-table"><thead><tr><th>{t('sp2.auto.name')}</th><th>{t('sp2.auto.when')}</th><th>{t('sp2.auto.then')}</th><th className="r">{t('sp2.u.h24')}<HelpQ text={t('sp.auto.fires_h')} /></th><th>{t('sp2.auto.state')}</th></tr></thead>
                <tbody>{user.map((r) => <tr key={r.id}><td><b>{r.name}</b></td><td>{r.trigger.kind}</td><td>{r.actions.map((a) => a.type).join(', ')}</td><td className="r">{num(r.fires_24h)}</td><td>{r.enabled ? t('sp2.auto.on') : t('sp2.auto.off')}</td></tr>)}</tbody></table></div>) },
          ]} />
        )}
      </SpPanel>
      <div className="sp-cols">
        <SpPanel title={<>{t('sp2.auto.tpl')}<HelpQ text={t('h.automation.tpl')} /></>} sub={t('sp2.auto.tpl_sub')} className="sp-c8" actions={C.length > 0 && <label className="sp-inline">{t('sp2.auto.channel')} <select value={cid} onChange={(e) => setChan(e.target.value)}>{C.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.kind})</option>)}</select></label>}>
          {!C.length && <p className="sp-dim">{t('sp2.auto.no_chan')}</p>}
          <div className="sp-rules">{(tpls.data ?? []).map((tp) => (
            <div key={tp.id} className="sp-arule"><div className="sp-arule__h"><b>{tp.title}</b><span className="sp-sp" />{canCreate && <button type="button" className="sp-btn sp-btn--go sp-btn--sm" disabled={!cid} onClick={() => void use(tp)}>＋ {t('sp2.auto.use')}</button>}</div><Route3 r={tp.rule} chans={C} /></div>))}</div>
        </SpPanel>
        <SpPanel title={<>{t('sp2.auto.engine')}<HelpQ text={t('h.automation.funnel')} /></>} sub={t('sp2.auto.engine_sub')} className="sp-c4">
          <div className="sp-funnel">{funnel.map(([k, v, c]) => <div key={k}><span>{t(`sp2.auto.c_${k}`)}</span><i style={{ width: `${((v ?? 0) / mxF) * 100}%`, background: c }} /><b>{num(v ?? 0)}</b></div>)}</div>
          <p className="sp-dim">{t('sp2.auto.out')}: {stats.data?.events_out.enabled ? t('sp2.auto.on') : t('sp2.auto.off')} · {stats.data?.events_out.kinds.length ?? 0} <HelpQ text={t('h.automation.events_out')} /></p>
          <h3 className="sp-h3">{t('sp2.auto.chans')}</h3>
          <ul className="sp-evs">{C.map((c) => <li key={c.id}><b>{c.name}</b><span className="sp-dim">{c.kind}</span></li>)}</ul>
        </SpPanel>
      </div>
      {dialog}
    </div>
  )
}
