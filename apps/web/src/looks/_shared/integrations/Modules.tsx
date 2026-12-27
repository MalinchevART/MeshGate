/* „Модули“: отметка „ползвам го“ за всяка програма около MeshGate. Без отметка тя не се показва никъде — нито в менютата,
 * нито в хъба, нито в „Съветници“. Изборът е общ за всички потребители (PUT /v1/integrations/overview/modules/<id>).
 * Скриването не спира програмата; ако още е свързана, първо се пита. */
import { useState } from 'react'
import { api } from '../../../api'
import { NavIcon } from '../../../components/kit'
import { can } from '../../../core/perms'
import { t } from '../../../i18n'
import { useShell } from '../../shellContext'
import { useConfirm, useDo } from '../admin/common'
import { DEFS } from './catalog'
import type { Overview } from './catalog'
import { defName, stateText } from './Hub'

export default function Modules({ o }: { o: Overview }) {
  const { me, refreshMe } = useShell()
  const run = useDo(), { ask, dialog } = useConfirm()
  const [busy, setBusy] = useState<string | null>(null)
  const on = me.modules ?? [], cfg = can(me.perms, 'integrations', 'configure')
  const by = new Map(o.items.map((x) => [x.id, x]))
  async function flip(id: string, name: string) {
    const now = on.includes(id), live = by.get(id)?.state
    if (now && live && live !== 'off' && !(await ask(t('itm.ask', { n: name })))) return
    setBusy(id)
    await run(() => api(`/v1/integrations/overview/modules/${id}`, { method: 'PUT', body: JSON.stringify({ on: !now }) }), t(now ? 'itm.off_ok' : 'itm.on_ok', { n: name }))
    await refreshMe(); setBusy(null)
  }
  return (
    <div className="itm" role="group" aria-label={t('itm.title')}>
      {DEFS.filter((d) => d.mod && by.has(d.id)).map((d) => { const v = on.includes(d.id), name = defName(d); return (
        <label key={d.id} className={`itm-c${v ? ' on' : ''}`}>
          <input type="checkbox" checked={v} disabled={!cfg || busy !== null} onChange={() => void flip(d.id, name)} />
          <NavIcon id={d.icon} /><span><b>{name}</b><small>{v ? stateText(by.get(d.id)) : t('itm.hidden')}</small></span>
        </label>) })}
      {dialog}
    </div>)
}
