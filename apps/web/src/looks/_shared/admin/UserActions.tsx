/* Действията върху чужд акаунт — еднакви в NOC и Метро. Кой може какво идва от стълбата (rights.ts = app/accounts.py). */
import { useState } from 'react'
import { api } from '../../../api'
import { t } from '../../../i18n'
import { Modal } from '../../../components/ui'
import { useDo } from './common'
import { outranks } from './rights'
import { useWhy } from './why'

export interface UserLike { id: string; username: string; role: string; kind: string; disabled: boolean; locked: boolean; sessions: number }

export function useUserActions(me: { id: string; role: string }, refresh: () => void) {
  const run = useDo()
  const { askWhy, whyDialog } = useWhy()
  const [pw, setPw] = useState<{ user: string; pw: string } | null>(null)
  const go = async (fn: () => Promise<unknown>, ok: string) => { if (await run(fn, ok)) refresh() }
  const send = (path: string, method: string, body?: object) => api<any>(path, { method, body: body ? JSON.stringify(body) : undefined })

  async function reset(u: UserLike) {
    const reason = await askWhy(t('adx.reset_t', { u: u.username }), <p>{t('adx.reset_x')}</p>)
    if (!reason) return
    await go(async () => { const r = await send(`/v1/admin/users/${u.id}/reset-password`, 'POST', { force_change: true, reason }); setPw({ user: u.username, pw: r.password }) }, t('ui.saved'))
  }
  async function block(u: UserLike) {
    if (u.disabled) return go(() => send(`/v1/admin/sessions/block/${u.id}`, 'POST', { blocked: false }), t('adx.unblocked'))
    const reason = await askWhy(t('adx.block_t', { u: u.username }), <p>{t('adx.block_x')}</p>)
    if (reason) await go(() => send(`/v1/admin/sessions/block/${u.id}`, 'POST', { reason }), t('adx.blocked'))
  }
  async function remove(u: UserLike) {
    const reason = await askWhy(t('adx.delete_t', { u: u.username }), <p>{t('adx.delete_x')}</p>)
    if (reason) await go(() => send(`/v1/users/${u.id}`, 'DELETE', { reason }), t('adx.deleted'))
  }

  /** null = нищо не мога с този акаунт */
  const actions = (u: UserLike) => {
    if (u.id === me.id) return null
    const below = outranks(me.role, u.role), human = u.kind !== 'service' && u.kind !== 'suite_product'
    const canPw = human && (below || (me.role === 'admin' && u.role === 'admin' && u.sessions === 0))
    if (!below && !canPw) return <span className="adx-dim">{t('adx.peer')}</span>
    return (
      <div className="adx-acts">
        {canPw && <button type="button" className="ui-btn ui-btn--sm" onClick={() => void reset(u)}>{t('adx.b_reset')}</button>}
        {below && u.locked && <button type="button" className="ui-btn ui-btn--sm" onClick={() => void go(() => send(`/v1/admin/users/${u.id}`, 'PATCH', { unlock: true }), t('ui.saved'))}>{t('admin.users.unlock')}</button>}
        {below && u.sessions > 0 && <button type="button" className="ui-btn ui-btn--sm" onClick={() => void go(() => send(`/v1/admin/users/${u.id}/sessions`, 'DELETE'), t('admin.users.sessions_revoked'))}>{t('admin.users.revoke_all')}</button>}
        {below && <button type="button" className={`ui-btn ui-btn--sm${u.disabled ? '' : ' ui-btn--danger'}`} onClick={() => void block(u)}>{t(u.disabled ? 'adx.b_unblock' : 'adx.b_block')}</button>}
        {below && <button type="button" className="ui-btn ui-btn--sm ui-btn--danger" onClick={() => void remove(u)}>{t('ui.delete')}</button>}
      </div>)
  }
  const dialogs = (
    <>{whyDialog}
      <Modal open={!!pw} onClose={() => setPw(null)} title={t('adx.pw_t', { u: pw?.user ?? '' })} width={560} footer={<button type="button" className="ui-btn ui-btn--go" onClick={() => setPw(null)}>{t('adx.done')}</button>}>
        <p>{t('adx.pw_x')}</p><p className="adx-pw">{pw?.pw}</p>
      </Modal></>)
  return { actions, dialogs }
}
