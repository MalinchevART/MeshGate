/* Сервисите на MeshGate: един бутон в „Брокер“ („Services 7/7 UP“), който отваря седемте с причината и „Свали лог“;
 * в „Табло“ — ред само когато нещо не е горе. */
import { useEffect, useState } from 'react'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import type { Rights } from '../../../core/perms'
import { Link } from '../../../core/router'
import { t } from '../../../i18n'
import { HelpQ } from '../help'
import { dur, nf } from './common'

type S = 'up' | 'warn' | 'down'
export interface Service { id: string; state: S; why: string | null; value: number | null; since: number | null }
const GO: Record<string, string> = { ingest: '/packets', bridges: '/bridges', queues: '/automation', disk: '/admin/system', backup: '/admin/system#backup', database: '/admin/system' }
export function useServices() { return useLive<{ services: Service[] }>('/v1/monitoring/services', { interval: 10_000 }) }
const upper = (s: S) => (s === 'up' ? 'UP' : s === 'warn' ? 'WARN' : 'DOWN')
const gb = (b: number) => nf(Math.round((b / 1024 ** 3) * 10) / 10)
function measure(s: Service): string {
  if (s.value == null) return ''
  if (s.id === 'disk') return t('mo.sv.disk', { n: nf(s.value) })
  if (s.id === 'database') return `${gb(s.value)} GB`
  if (s.id === 'backup') return t('mo.sv.backup', { n: nf(Math.round(s.value)) })
  return s.id === 'ingest' ? t('mo.sv.ingest', { n: nf(Math.round(s.value)) }) : ''
}

export function ServicesBar({ me }: { me: Rights }) {
  const q = useServices(), toast = useToast()
  const L = q.data?.services ?? [], bad = L.filter((s) => s.state !== 'up')
  const [open, setOpen] = useState(false), [pick, setPick] = useState<string | null>(null)
  const want = typeof location !== 'undefined' && location.hash.startsWith('#service-') ? location.hash.slice(9) : null
  useEffect(() => { if (want) { setOpen(true); setPick(want) } }, [want])
  const tone = L.some((s) => s.state === 'down') ? 'bad' : bad.length ? 'warn' : 'ok'
  const log = async (id: string) => {
    try {
      const r = await fetch(`/api/v1/monitoring/services/${id}/log`, { credentials: 'include' })
      if (!r.ok) throw new Error(t('mo.sv.log_err'))
      const u = URL.createObjectURL(await r.blob()), a = document.createElement('a')
      a.href = u; a.download = `meshgate-${id}.log`; a.click(); setTimeout(() => URL.revokeObjectURL(u), 1000)
    } catch (e: any) { toast.push('danger', e.message) }
  }
  const s = L.find((x) => x.id === pick)
  return (
    <section className="mo-sv" id="services">
      <button type="button" className={`mo-sv__b mo-sv__b--${tone}`} aria-expanded={open} onClick={() => setOpen(!open)}>{q.data ? `Services ${L.length - bad.length}/${L.length} UP` : q.error ? t('mo.sv.none') : 'Services …'}{bad.length > 0 && ` · ${bad.map((x) => `${t(`mo.sv.${x.id}_n`)} ${upper(x.state)}`).join(', ')}`} <i aria-hidden>{open ? '▾' : '▸'}</i></button><HelpQ text={t('mo.sv.h')} />
      {open && <div className="mo-sv__l">{L.map((x) => <button key={x.id} type="button" className={`mo-sv__s mo-sv__s--${x.state}${pick === x.id ? ' on' : ''}`} aria-pressed={pick === x.id} onClick={() => setPick(pick === x.id ? null : x.id)}><b>{upper(x.state)}</b><span>{t(`mo.sv.${x.id}_n`)}</span><small>{measure(x)}</small></button>)}</div>}
      {open && s && <div className="mo-sv__d"><p><b>{t(`mo.sv.${s.id}_n`)}</b>: {t(`mo.sv.${s.id}_t`)}</p>
        <p className={s.state === 'up' ? 'mo-ok' : 'mo-err'}>{s.state === 'up' ? t('mo.sv.fine') : `${t(`mo.sv.${s.id}_bad`)}${s.why ? ` ${s.why}` : ''}${s.since ? ` · ${t('mo.since', { t: dur(s.since * 1000) })}` : ''}`}</p>
        <div className="mo-btns">{GO[s.id] && <Link to={GO[s.id]} className="ui-btn">{t('hlt.open')} →</Link>}{can(me.perms, 'broker', 'operate') && <button type="button" className="ui-btn" onClick={() => void log(s.id)}>{t('mo.sv.log')}</button>}</div></div>}
    </section>)
}

/** „Табло“: само неработещото, с връзка право при сервиса. */
export function ServicesProblem({ slim }: { slim?: boolean } = {}) {
  const bad = (useServices().data?.services ?? []).filter((s) => s.state !== 'up')
  if (!bad.length) return null
  return <div className={`mo-sv__p${slim ? ' mo-sv__p--slim' : ''}`} role="alert">{bad.map((s) => <Link key={s.id} to={`/broker#service-${s.id}`} className={`mo-sv__s mo-sv__s--${s.state}`}><b>{upper(s.state)}</b><span>{t(`mo.sv.${s.id}_n`)}</span><small>{t(`mo.sv.${s.id}_bad`)}{s.why ? ` ${s.why}` : ''}</small></Link>)}</div>
}
