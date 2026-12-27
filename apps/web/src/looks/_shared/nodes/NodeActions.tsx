/* Действия върху възел (общи за NOC и Метро): „Заглуши / Пусни“ с резултат и „Отмени“, и „⛔ Филтрирай“ (2 клика).
 * Правило „не е телевизор“: профилът на възела не е само за гледане — от него се действа. */
import { can } from '../../../core/perms'
import type { Rights } from '../../../core/perms'
import { useState } from 'react'
import { api } from '../../../api'
import { FilterButton } from '../../../components/FilterModal'
import { useToast } from '../../../components/ui'
import { useNetwork } from '../mon/common'
import { navigate } from '../../../core/router'
import { hasKey, t, useLang } from '../../../i18n'
import { peekTitle } from '../../../names'
import { useConfirm } from '../admin/common'

type Dev = { id: string; muted: boolean }

export default function NodeActions({ id, me, cls, label }: { id: string; me: Rights; cls: string; label: string }) {
  useLang()
  const toast = useToast()
  const dev = useNetwork()
  const [busy, setBusy] = useState(false)
  const { ask, dialog } = useConfirm()
  const n = dev.by.get(id.toLowerCase())
  const d: Dev | null = n?.uuid ? { id: n.uuid, muted: !!n.muted } : null
  const name = peekTitle(id)
  async function flip(muted: boolean) {
    if (!d) return
    setBusy(true)
    try {
      await api(`/v1/devices/${d.id}/${muted ? 'mute' : 'unmute'}`, { method: 'POST' })
      await dev.refresh()
      toast.push('success', t(muted ? 'nact.muted' : 'nact.unmuted', { n: name }), { action: { label: t('nact.undo'), onClick: () => void flip(!muted) } })
    } catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  async function remove(x: Dev) {
    if (!(await ask(t('nact.del_ask', { n: name })))) return
    setBusy(true)
    try { await api(`/v1/devices/${x.id}`, { method: 'DELETE' }); await dev.refresh(); toast.push('success', t('nact.deleted', { n: name })); navigate('/nodes') } catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  return (
    <>
      {can(me.perms, 'nodes', 'configure') && d && <button type="button" className={cls} disabled={busy} title={t('nact.mute_h')} onClick={() => void flip(!d.muted)}>{d.muted ? `🔔 ${t('nact.unmute')}` : `🔇 ${t('nact.mute')}`}</button>}
      <FilterButton context={{ from: id }} me={me} label={label} />
      {can(me.perms, 'nodes', 'configure') && d && <button type="button" className={cls} disabled={busy} title={t('nact.del_h')} onClick={() => void remove(d)}>🗑 {t('nact.del')}</button>}
      {dialog}
    </>
  )
}
