/* Роли и права: мястото, където правата се НАСТРОЙВАТ (NOC и Метро). Стъпки: роля → всички с нея или един акаунт → отметки
 * по екрани. Нивата са като в Linux: 4 вижда + 1 управлява + 2 настройва = 0–7. „Акаунти“ стои заключено под администратор. */
import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../api'
import { Glyph, Tip } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../help'
import type { ItUi } from '../integrations/IntegrationsScreen'
import { useConfirm, useDo } from './common'
import { BITS, RUN, SET, VIEW, changed, toggleBit } from './rights'
import type { Levels } from './rights'
import './screens.css'

type R = { id: string; name: string; base: string; builtin: boolean; customized: boolean; levels: Levels; defaults: Levels | null }
type A = { id: string; username: string; base: string; role_id: string; kind: string; disabled: boolean; own: boolean; levels: Levels }
type Data = { super: { configured: boolean; url: string }; modules: string[]; admin_only: string[]; roles: R[]; accounts: A[] }
const BASE = ['admin', 'operator', 'viewer']
const BIT_KEY: Record<number, string> = { [VIEW]: 'view', [RUN]: 'run', [SET]: 'set' }
export const roleName = (r: { id: string; name: string }): string => (BASE.includes(r.id) ? t(`adx.role.${r.id}`) : r.name)

export default function RightsScreen({ me, ui }: PageProps & { ui: Pick<ItUi, 'Panel'> }) {
  useLang()
  const { Panel } = ui
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const live = useLive<Data>('/v1/admin/rights', { interval: 20_000 })
  const d = live.data
  const [rid, setRid] = useState('operator')
  const [aid, setAid] = useState<string | null>(null)
  const [draft, setDraft] = useState<Levels | null>(null)      // null = нищо не е пипано
  const [nu, setNu] = useState('')
  const role = d?.roles.find((r) => r.id === rid)
  const people = useMemo(() => (d?.accounts ?? []).filter((a) => a.role_id === rid), [d, rid])
  const acc = people.find((a) => a.id === aid) ?? null
  useEffect(() => { if (aid && d && !acc) setAid(null) }, [aid, d, acc])
  if (!d || !role) return <Panel title={t('nav.admin_roles')}><p className="adx-dim">{live.error ? String(live.error) : t('ui.loading')}</p></Panel>

  const base = (acc ?? role).levels, cur = draft ?? base
  const isAdmin = role.base === 'admin', self = acc?.id === me.id
  const locked = isAdmin || self
  const diff = draft ? changed(base, draft) : []
  const pick = (r: string, a: string | null) => { setRid(r); setAid(a); setDraft(null) }
  const set = (m: string, n: number) => setDraft({ ...cur, [m]: n })
  const all = (n: number) => setDraft(Object.fromEntries(d.modules.map((m) => [m, d.admin_only.includes(m) ? 0 : n])))

  async function save() {
    if (!draft) return
    const ok = await run(() => acc
      ? api(`/v1/admin/users/${acc.id}/rights`, { method: 'PUT', body: JSON.stringify({ levels: draft }) })
      : api(`/v1/admin/roles/${role!.id}`, { method: 'PUT', body: JSON.stringify({ perms: draft }) }), t('ui.saved'))
    if (ok) { await live.refresh(); setDraft(null) }
  }
  async function back() {
    const ok = acc ? await run(() => api(`/v1/admin/users/${acc.id}/rights`, { method: 'PUT', body: JSON.stringify({ levels: null }) }), t('ui.saved'))
      : await run(() => api(`/v1/admin/roles/${role!.id}`, { method: 'PUT', body: JSON.stringify({ perms: role!.defaults }) }), t('ui.saved'))
    if (ok) { await live.refresh(); setDraft(null) }
  }
  async function create() {
    const id = `r-${Math.random().toString(36).slice(2, 8)}`
    if (await run(() => api('/v1/admin/roles', { method: 'POST', body: JSON.stringify({ id, name: nu.trim(), base: 'operator', perms: d!.roles.find((r) => r.id === 'operator')!.levels }) }), t('admin.roles.created'))) { setNu(''); await live.refresh(); pick(id, null) }
  }
  async function remove() {
    if (await ask(t('admin.roles.confirm_delete', { role: role!.name })) && await run(() => api(`/v1/admin/roles/${role!.id}`, { method: 'DELETE' }), t('admin.roles.deleted'))) { pick('operator', null); void live.refresh() }
  }

  return (
    <div className="adx">
      <Panel title={t('adx.r_who')} sub={t('adx.r_who_sub')}>
        <div className="adx-step"><b>1</b><span>{t('adx.r_role')}</span>
          <div className="ui-tabs">{d.roles.map((r) => <button key={r.id} type="button" className={r.id === rid ? 'on' : ''} aria-pressed={r.id === rid} onClick={() => pick(r.id, null)}>{roleName(r)} · {d.accounts.filter((a) => a.role_id === r.id).length}</button>)}</div></div>
        <div className="adx-step"><b>2</b><span>{t('adx.r_acc')}</span>
          <div className="ui-tabs">
            <button type="button" className={!acc ? 'on' : ''} aria-pressed={!acc} onClick={() => pick(rid, null)}>{t('adx.r_all', { r: roleName(role) })}</button>
            {people.map((a) => <button key={a.id} type="button" className={a.id === aid ? 'on' : ''} aria-pressed={a.id === aid} onClick={() => pick(rid, a.id)}>{a.username}{a.own && <em title={t('adx.r_own')}> ✎</em>}</button>)}
            {!people.length && <span className="adx-dim">{t('adx.r_nobody')}</span>}
          </div></div>
      </Panel>

      <Panel title={acc ? t('adx.r_of_acc', { u: acc.username }) : t('adx.r_of_role', { r: roleName(role) })}
        sub={acc ? t(acc.own ? 'adx.r_is_own' : 'adx.r_is_role', { r: roleName(role) }) : t('adx.r_role_sub')}>
        {locked ? <div className="adx-note"><Glyph id="locked" /> {t(self ? 'adx.r_self' : 'adx.r_admin')}</div> : (
          <div className="adx-bar">
            <span>{t('adx.r_quick')}</span>
            <button type="button" className="ui-btn" onClick={() => all(7)}>{t('adx.r_full')}</button>
            <button type="button" className="ui-btn" onClick={() => all(5)}>{t('adx.r_run')}</button>
            <button type="button" className="ui-btn" onClick={() => all(4)}>{t('adx.r_see')}</button>
            <button type="button" className="ui-btn" onClick={() => all(0)}>{t('adx.r_none')}</button>
            {acc?.own && <button type="button" className="ui-btn" onClick={() => void back()}>{t('adx.r_back_role')}</button>}
            {!acc && role.builtin && role.customized && <button type="button" className="ui-btn" onClick={() => void back()}>{t('adx.r_back_def')}</button>}
            {!acc && !role.builtin && <button type="button" className="ui-btn ui-btn--danger" disabled={people.length > 0} title={people.length ? t('admin.roles.has_users') : ''} onClick={() => void remove()}>{t('adx.r_del_role')}</button>}
          </div>)}
        <div className="adx-scroll"><table className="adx-rights">
          <thead><tr><th>{t('adx.r_screen')}</th>{BITS.map((b) => <th key={b} className="c">{t(`adx.bit.${BIT_KEY[b]}`)} <small>{b}</small><HelpQ text={t(`adx.bit.${BIT_KEY[b]}_h`)} /></th>)}<th className="c">{t('adx.r_level')}<HelpQ text={t('adx.r_level_h')} /></th><th className="c">{t('adx.r_three')}<HelpQ text={t('adx.r_three_h')} /></th></tr></thead>
          <tbody>{d.modules.map((m) => {
            const n = cur[m] ?? 0, no = d.admin_only.includes(m) && !isAdmin, ch = diff.includes(m)
            return (
              <tr key={m} className={`${ch ? 'ch' : ''}${no ? ' no' : ''}`}>
                <td><b>{t(`admin.mod.${m}`)}</b><small>{no ? t('adx.r_acc_only') : t(`admin.mod.${m}_hint`)}</small></td>
                {BITS.map((b) => <td key={b} className="c">{no ? <Tip text={t('adx.r_acc_only')}><span tabIndex={0}><Glyph id="locked" /></span></Tip>
                  : <input type="checkbox" checked={(n & b) !== 0} disabled={locked} aria-label={`${t(`admin.mod.${m}`)}: ${t(`adx.bit.${BIT_KEY[b]}`)}`} onChange={(e) => set(m, toggleBit(n, b, e.target.checked))} />}</td>)}
                <td className="c"><span className={`adx-lv lv${n}`}>{n}</span>{ch && <small> {t('adx.r_was', { n: base[m] ?? 0 })}</small>}</td>
                <td className="c adx-mono">{BASE.map((r) => d.roles.find((x) => x.id === r)?.levels[m] ?? 0).join('')}</td>
              </tr>)
          })}</tbody></table></div>
        {!!diff.length && (
          <div className="adx-save" role="status"><b>{t('adx.r_diff', { n: diff.length, u: acc ? acc.username : t('adx.r_everyone', { r: roleName(role), n: people.filter((a) => !a.own).length }) })}</b>
            <button type="button" className="ui-btn ui-btn--go" onClick={() => void save()}>{t('ui.save')}</button><button type="button" className="ui-btn" onClick={() => setDraft(null)}>{t('ui.cancel')}</button></div>)}
      </Panel>

      <div className="adx-two">
        <Panel title={t('adx.role.super')}>
          <p>{t('adx.s_what')}</p>
          <p className={d.super.configured ? 'adx-ok' : 'adx-warn'}><b>{t(d.super.configured ? 'adx.s_on' : 'adx.s_off')}</b></p>
          <p>{t('adx.s_where')} <a className="adx-mono" href={d.super.url} target="_blank" rel="noopener noreferrer">{d.super.url}</a></p>
        </Panel>
        <Panel title={t('adx.r_new')} sub={t('adx.r_new_sub')}>
          <form className="adx-form adx-form--row" onSubmit={(e) => { e.preventDefault(); if (nu.trim()) void create() }}>
            <label>{t('admin.roles.name')}<input value={nu} onChange={(e) => setNu(e.target.value)} maxLength={60} /></label>
            <button type="submit" className="ui-btn ui-btn--go" disabled={!nu.trim()}>{t('ui.create')}</button>
          </form>
        </Panel>
      </div>
      {dialog}
    </div>)
}
