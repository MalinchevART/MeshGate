/* №7: Интеграции → „Чист поток“ — дедупликиран mg.packet.v1 на mg/clean/<зона>/<порт>:
 * включване, избор по зона и порт, брояч „публикувани / дубликати / отсети“, абонати, MQTT потребител само за четене. */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import './panels.css'

type St = { enabled: boolean; config: { zones: string[]; ports: string[] }; published: number; duplicates: number; filtered: number
  by_zone: Record<string, number>; last_at: number | null; topic: string; subscribers: { clientid: string; topic: string }[]; user: string }
const ZONES = ['own', 'external', 'iot', 'ha', 'air', 'internal', 'quarantine']
const PORTS = ['text_message', 'position', 'nodeinfo', 'telemetry', 'neighborinfo', 'traceroute', 'map_report', 'routing']

export default function CleanStreamPanel({ canAct, canCred }: { canAct: boolean; canCred: boolean }) {
  useLang()
  const st = useLive<St>('/v1/integrations/clean-stream', { interval: 5000 })
  const [zones, setZones] = useState<string[]>([])
  const [ports, setPorts] = useState<string[]>([])
  const [secret, setSecret] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const d = st.data
  useEffect(() => { if (d) { setZones(d.config.zones); setPorts(d.config.ports) } }, [d?.config.zones.join(), d?.config.ports.join()]) // eslint-disable-line
  if (!d) return <div className="mgp">{t('hist.loading')}</div>
  const save = async (body: object) => {
    setErr(null)
    try { await api('/v1/integrations/clean-stream', { method: 'PUT', body: JSON.stringify(body) }); void st.refresh() } catch (e: any) { setErr(e.message) }
  }
  const tog = (l: string[], v: string) => (l.includes(v) ? l.filter((x) => x !== v) : [...l, v])
  const mkCred = async () => {
    setErr(null)
    try { const r = await api<any>('/v1/integrations/clean-stream/credential', { method: 'POST' }); setSecret(r.password); void st.refresh() } catch (e: any) { setErr(e.message) }
  }
  return (
    <div className="mgp">
      <p className="mgp__hint">{t('clean.what')} <code>{d.topic}</code></p>
      <div className="mgp__row">
        <b>{d.enabled ? t('clean.on') : t('clean.off')}</b>
        {canAct && <button type="button" className="mgp__btn" onClick={() => void save({ enabled: !d.enabled })}>{d.enabled ? t('clean.disable') : t('clean.enable')}</button>}
      </div>
      <div className="mgp__stats">
        <div className="mgp__stat"><b>{d.published}</b><span>{t('clean.published')}</span></div>
        <div className="mgp__stat"><b>{d.duplicates}</b><span>{t('clean.dups')}</span></div>
        <div className="mgp__stat"><b>{d.filtered}</b><span>{t('clean.filtered')}</span></div>
        <div className="mgp__stat"><b>{d.subscribers.length}</b><span>{t('clean.subs')}</span></div>
      </div>
      <h3>{t('clean.zones')}</h3>
      <div className="mgp__chips">{ZONES.map((z) => <button key={z} type="button" disabled={!canAct} aria-pressed={zones.includes(z)} className={`mgp__chip${zones.includes(z) ? ' on' : ''}`} onClick={() => setZones(tog(zones, z))}>{z}{d.by_zone[z] ? ` · ${d.by_zone[z]}` : ''}</button>)}</div>
      <h3>{t('clean.ports')}</h3>
      <div className="mgp__chips">{PORTS.map((p) => <button key={p} type="button" disabled={!canAct} aria-pressed={ports.includes(p)} className={`mgp__chip${ports.includes(p) ? ' on' : ''}`} onClick={() => setPorts(tog(ports, p))}>{p}</button>)}</div>
      <p className="mgp__hint">{t('clean.empty_all')}</p>
      {canAct && <div className="mgp__row"><button type="button" className="mgp__btn" onClick={() => void save({ zones, ports })}>{t('clean.save')}</button>
        {canCred && <button type="button" className="mgp__btn" onClick={() => void mkCred()}>{t('clean.cred')}</button>}</div>}
      {secret && <div className="mgp__secret"><b>{t('clean.secret')}</b><p className="mono">{d.user} / {secret}</p></div>}
      {err && <p className="mgp__bad">{err}</p>}
      <h3>{t('clean.subscribers')}</h3>
      {d.subscribers.length === 0 ? <p className="mgp__hint">{t('clean.no_subs')}</p>
        : <table className="mgp__table"><tbody>{d.subscribers.map((s) => <tr key={s.clientid}><td><b>{s.clientid}</b></td><td className="mono">{s.topic}</td></tr>)}</tbody></table>}
      <p className="mgp__hint">{t('clean.readers')}</p>
    </div>
  )
}
