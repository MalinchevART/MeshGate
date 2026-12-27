/* Home Assistant: „Добави“ стъпка по стъпка. Зелено е само когато Home Assistant наистина слуша в брокера, не когато сме включили изпращането. */
import { useState } from 'react'
import { api } from '../../../api'
import CleanStreamPanel from '../../../components/CleanStreamPanel'
import HaPublishedPanel from '../../../components/HaPublishedPanel'
import { can } from '../../../core/perms'
import type { Perms } from '../../../core/perms'
import { copyText } from '../../../core/copy'
import { useLive } from '../../../core/live'
import { t, useLang } from '../../../i18n'
import { useDo } from '../admin/common'
import type { ItUi } from './IntegrationsScreen'

type HA = { enabled: boolean; nodes: number; entities: number; connected: boolean | null; credential: boolean }
type Cred = { username: string; password: string; host: string; port: number }

export default function HomeAssistant({ perms, Panel }: { perms: Perms; Panel: ItUi['Panel'] }) {
  useLang()
  const run = useDo()
  const q = useLive<HA>('/v1/home-assistant', { interval: 5_000 })
  const [cred, setCred] = useState<Cred | null>(null)
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const cfg = can(perms, 'integrations', 'configure'), acc = can(perms, 'accounts', 'configure'), d = q.data
  if (!d) return <Panel title="Home Assistant"><p>{q.error ? q.error.message : t('ui.loading')}</p></Panel>
  const st = !d.enabled ? 'off' : d.connected ? 'ok' : 'wait'
  const go = async (fn: () => Promise<unknown>, ok?: string) => { setBusy(true); const r = await run(fn, ok); await q.refresh(); setBusy(false); return r }
  const set = (on: boolean) => go(() => api(`/v1/home-assistant/${on ? 'enable' : 'disable'}`, { method: 'POST' }), t(on ? 'ihx.on_ok' : 'ihx.off_ok'))
  const mk = () => go(async () => setCred(await api<Cred>('/v1/home-assistant/credential', { method: 'POST' })))
  const local = cred && ['localhost', '127.0.0.1'].includes(cred.host)
  const Row = ({ k, v }: { k: string; v: string }) => <div className="ihx-cr"><dt>{k}</dt><dd><code>{v}</code> <button type="button" className="ui-btn ui-btn--sm" onClick={() => void run(async () => { if (!(await copyText(v))) throw new Error(t('ihx.no_copy')) }, t('ui.copied'))}>{t('ui.copy')}</button></dd></div>
  const step = (n: number, done: boolean, title: string, body: React.ReactNode) => <li className={done ? 'done' : ''}><span className="ihx-n">{done ? '✔' : n}</span><div><b>{title}</b>{body}</div></li>
  return (
    <div className="its">
      <Panel title="Home Assistant" sub={t('ihx.sub')} actions={d.enabled && cfg ? <button type="button" className="ui-btn ui-btn--danger" disabled={busy} onClick={() => void set(false)}>{t('ihx.stop')}</button> : undefined}>
        <div className={`ihx-state ihx-state--${st}`} role="status"><b>{t(`ihx.s.${st}`)}</b><span>{t(`ihx.s.${st}.d`, { n: d.nodes })}</span></div>
        <ol className="ihx-steps">
          {step(1, d.enabled, t('ihx.1'), <><p>{t('ihx.1.d')}</p>{!d.enabled && cfg && <button type="button" className="ui-btn ui-btn--go" disabled={busy} onClick={() => void set(true)}>+ {t('ihx.1.b')}</button>}</>)}
          {step(2, d.credential, t('ihx.2'), <><p>{t('ihx.2.d')}</p>
            {acc ? <button type="button" className={`ui-btn${d.credential ? '' : ' ui-btn--go'}`} disabled={busy} onClick={() => void mk()}>{t(d.credential ? 'ihx.2.again' : 'ihx.2.b')}</button> : <p>{t('adx.r_acc_only')}</p>}
            {cred && <div className="ihx-cred"><p><b>{t('ihx.2.once')}</b></p><dl><Row k={t('ihx.f.host')} v={cred.host} /><Row k={t('ihx.f.port')} v={String(cred.port)} /><Row k={t('ihx.f.user')} v={cred.username} /><Row k={t('ihx.f.pass')} v={cred.password} /></dl>{local && <p>{t('ihx.local')}</p>}</div>}</>)}
          {step(3, !!d.connected, t('ihx.3'), <><p>{t('ihx.3.d')}</p>{d.connected === null && <p>{t('ihx.no_broker')}</p>}</>)}
          {step(4, false, t('ihx.4'), <><p>{t('ihx.4.d')}</p><button type="button" className="ui-btn" disabled={busy || !d.connected || !cfg} onClick={() => void go(() => api('/v1/home-assistant/test', { method: 'POST' })).then((r) => setSent(r))}>{t('ihx.4.b')}</button>{sent && <p role="status">{t('ihx.4.sent')}</p>}</>)}
        </ol>
      </Panel>
      <Panel title={t('ihx.clean')} sub={t('ihx.clean.d')}><CleanStreamPanel canAct={cfg} canCred={acc} /></Panel>
      <Panel title={t('hap.title')} sub={t('ihx.pub.d')}><HaPublishedPanel canAct={cfg} /></Panel>
    </div>)
}
