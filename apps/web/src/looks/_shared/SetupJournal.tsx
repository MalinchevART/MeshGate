/* „Настройка стъпка по стъпка“: кое е направено, кое остава, как се прави и журнал кога и от кого.
 * Прозорецът се отваря сам при всяко влизане на администратор, докато остава базова стъпка. Същото е и в „Първи старт“. */
import { useState } from 'react'
import { api } from '../../api'
import { Modal } from '../../components/ui'
import { useLive } from '../../core/live'
import { can } from '../../core/perms'
import { navigate } from '../../core/router'
import type { Me } from '../../core/types'
import { t, useLang } from '../../i18n'
import { useShell } from '../shellContext'
import { dayHhmm } from './fmt'
import './setup.css'

interface St { id: string; base: boolean; done: boolean; at: string | null; skipped: { at: string; by: string } | null }
interface Jr { steps: St[]; left: string[]; log: { at: string; step: string; what: string; by: string | null }[] }
const TO: Record<string, string> = { source: '/points', packet: '/packets', whose: '/points', channels: '/points', notify: '/automation', backup: '/admin/system#backup', operator: '/admin/users', rescue: '/admin/users' }

export function useSetup(me: Me) { return useLive<Jr>(can(me.perms, 'admin', 'configure') ? '/v1/setup' : null, { interval: 15_000 }) }

export function SetupPanel({ me, onGo }: { me: Me; onGo?: () => void }) {
  useLang()
  const q = useSetup(me), d = q.data, { openPassword } = useShell()
  const [pick, setPick] = useState<string | null>(null), [err, setErr] = useState('')
  if (!can(me.perms, 'admin', 'configure')) return null
  if (!d) return <p className="su-dim">{q.error ? q.error.message : t('ui.loading')}</p>
  const cur = pick ?? d.left[0] ?? null
  const base = d.steps.filter((s) => s.base), ok = base.filter((s) => s.done || s.skipped).length
  const act = async (id: string, action: 'skip' | 'remind') => { setErr(''); try { await api(`/v1/setup/${id}`, { method: 'POST', body: JSON.stringify({ action }) }); q.refresh?.() } catch (e: any) { setErr(e.message) } }
  const go = (id: string) => { onGo?.(); if (id === 'password') openPassword(); else navigate(TO[id]) }
  const row = (s: St, i: number) => {
    const open = cur === s.id
    return (
      <li key={s.id} className={`su-s${s.done ? ' done' : s.skipped ? ' skip' : ''}${open ? ' open' : ''}`}>
        <button type="button" className="su-h" aria-expanded={open} onClick={() => setPick(open ? '' : s.id)}>
          <span className="su-n">{s.done ? '✓' : s.skipped ? '–' : i + 1}</span><b>{t(`su.${s.id}`)}</b>
          <em>{s.done ? t('su.done', { d: s.at ? dayHhmm(s.at) : '' }) : s.skipped ? t('su.skipped', { u: s.skipped.by }) : t('su.todo')}</em></button>
        {open && <div className="su-b"><p>{t(`su.${s.id}.w`)}</p><ol>{t(`su.${s.id}.h`).split(' ¦ ').map((x) => <li key={x}>{x}</li>)}</ol>
          <div className="su-a"><button type="button" className={`ui-btn${s.done ? '' : ' ui-btn--go'}`} onClick={() => go(s.id)}>{t(s.done ? 'su.look' : 'su.open')}</button>
            {!s.done && s.id !== 'password' && <button type="button" className="ui-btn" onClick={() => void act(s.id, s.skipped ? 'remind' : 'skip')}>{t(s.skipped ? 'su.remind' : 'su.skip')}</button>}</div></div>}
      </li>)
  }
  return (
    <div className="su">
      <div className="su-top"><b>{ok} / {base.length}</b><span className="su-bar"><i style={{ width: `${(ok / base.length) * 100}%` }} /></span><span>{d.left.length ? t('su.left', { n: d.left.length }) : t('su.all')}</span></div>
      {err && <p className="error">{err}</p>}
      <h3>{t('su.base')}</h3><ol className="su-l">{base.map(row)}</ol>
      <h3>{t('su.extra')}</h3><ol className="su-l">{d.steps.filter((s) => !s.base).map((s, i) => row(s, base.length + i))}</ol>
      <details className="su-j"><summary>{t('su.log')} · {d.log.length}</summary>
        <table><tbody>{d.log.map((l, i) => <tr key={i}><td>{dayHhmm(l.at)}</td><td>{t(`su.${l.step}`)}</td><td>{t(`su.l.${l.what}`)}</td><td>{l.by ?? '—'}</td></tr>)}</tbody></table></details>
    </div>)
}

let shown = false   // веднъж на отваряне на програмата; при следващо отваряне — пак, докато остава базова стъпка
export default function SetupJournal({ me, look }: { me: Me; look: string }) {
  const q = useSetup(me), [closed, setClosed] = useState(shown)
  if (closed || me.must_change_password || me.away_from || !q.data?.left.length) return null
  const close = () => { shown = true; setClosed(true) }
  return <Modal open onClose={close} width="min(1180px, 95vw)" className={`su-m su-m--${look}`} title={t('su.title')}
    footer={<><span className="su-dim su-foot">{t('su.foot')}</span><button type="button" className="ui-btn" onClick={close}>{t('su.later')}</button></>}><SetupPanel me={me} onGo={close} /></Modal>
}
