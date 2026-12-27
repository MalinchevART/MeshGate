/* „Докато те нямаше“: прозорец в ширина с важното от последното влизане. Отваря се сам след над 24 часа отсъствие (оператор и администратор)
 * и от „Новини“ на таблото. Затваря се с ×, „Затвори“, Esc или клик встрани; бутоните са винаги на екрана, дълъг е само списъкът вътре. */
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../api'
import { Modal } from '../../components/ui'
import { useLive } from '../../core/live'
import { can } from '../../core/perms'
import { navigate } from '../../core/router'
import type { Me } from '../../core/types'
import { getLang, t, useLang } from '../../i18n'
import { EntityChip } from '../../components/kit'
import { dayHhmm, kfmt } from './fmt'
import './away.css'

const EV = 'mg:digest'
export const openDigest = () => window.dispatchEvent(new Event(EV))
type An = { anomaly: number; kind: string; id: string; name: string; open: boolean; last: string }
type Grp = { n: number; open: number; top: An[] }
interface Dig {
  from: string; to: string; away_from: string | null; cut: boolean
  traffic: { packets: number; prev: number | null; blocked: number; off_s: number; off_n: number }
  bridges: { id: string; name: string; seconds: number; times: number; down: boolean; last: string }[]
  noisy: Grp; deaf: Grp; other: Grp
  new_gw: { n: number; top: { id: string; name: string; first: string }[] }
  alarms: { n: number; open: number; kinds: string[] }
  advice: { n: number; top: { bg: string; en: string }[] }
}
const dur = (s: number) => (s >= 2 * 86400 ? t('aw.d', { n: Math.round(s / 86400) }) : s >= 5400 ? t('aw.h', { n: Math.round(s / 3600) }) : t('aw.m', { n: Math.max(1, Math.round(s / 60)) }))

export default function AwayDigest({ me, look, onSeen }: { me: Me; look: string; onSeen: () => void }) {
  useLang()
  const allowed = me.role !== 'viewer' && can(me.perms, 'dashboard', 'operate')
  const [open, setOpen] = useState(allowed && !!me.away_from && !me.must_change_password)
  // след отсъствие се влиза на Таблото, каквато и да е началната страница
  useEffect(() => { if (open && me.away_from) navigate('/dashboard', { replace: true }) }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!allowed) return; const f = () => setOpen(true); window.addEventListener(EV, f); return () => window.removeEventListener(EV, f) }, [allowed])
  if (!open) return null
  const close = () => { setOpen(false); if (me.away_from) void api('/v1/dashboard/digest/seen', { method: 'POST' }).then(onSeen).catch(() => { /* ще се покаже пак при следващото влизане */ }) }
  return <Body look={look} close={close} />
}

function Body({ look, close }: { look: string; close: () => void }) {
  const q = useLive<Dig>('/v1/dashboard/digest'), d = q.data
  const go = (to: string) => { close(); navigate(to) }
  const cards: { k: string; tone: 'bad' | 'warn' | 'info'; n: number; to: string; body: ReactNode; note?: string }[] = !d ? [] : [
    { k: 'bridges', tone: 'bad', n: d.bridges.length, to: '/bridges', body: d.bridges.slice(0, 4).map((b) => <Row key={b.id} a={<EntityChip kind="bridge" id={b.id} name={b.name} />} b={b.down ? `${t('aw.br_down', { d: dayHhmm(b.last) })}${b.times > 1 ? ` · ${t('aw.br_sum', { d: dur(b.seconds), n: b.times })}` : ''}` : t('aw.br_was', { d: dur(b.seconds) })} hot={b.down} />) },
    { k: 'alarms', tone: 'bad', n: d.alarms.n, to: '/monitor', note: t('aw.open_n', { n: d.alarms.open }), body: d.alarms.kinds.slice(0, 4).map((x) => <Row key={x} a={t(`aw.al.${x}`)} b="" />) },
    ...(['noisy', 'deaf', 'other'] as const).map((k) => ({ k, tone: 'warn' as const, n: d[k].n, to: k === 'noisy' ? '/filters' : '/monitor', note: d[k].open ? t('aw.open_n', { n: d[k].open }) : t('aw.gone'),
      body: d[k].top.slice(0, 4).map((a) => <Row key={a.anomaly} a={<EntityChip kind={k === 'deaf' ? 'gateway' : 'node'} id={a.id} name={a.name} />} b={k === 'other' ? t(`noc.ak.${a.kind}`) : dayHhmm(a.last)} hot={a.open} />) })),
    { k: 'new_gw', tone: 'info', n: d.new_gw.n, to: '/points', note: t('aw.whose'), body: d.new_gw.top.slice(0, 4).map((g) => <Row key={g.id} a={<EntityChip kind="gateway" id={g.id} name={g.name} />} b={dayHhmm(g.first)} />) },
    { k: 'advice', tone: 'info', n: d.advice.n, to: '/dashboard', body: d.advice.top.slice(0, 3).map((a, i) => <p key={i} className="aw-t">{a[getLang() === 'bg' ? 'bg' : 'en']}</p>) },
  ]
  const has = cards.filter((c) => c.n > 0), none = cards.filter((c) => !c.n), ch = d?.traffic.prev ? Math.round((d.traffic.packets / d.traffic.prev - 1) * 100) : null
  return (
    <Modal open onClose={close} width="min(1640px, 95vw)" className={`aw aw--${look}`} title={d?.away_from ? t('aw.title', { d: dur((Date.now() - Date.parse(d.away_from)) / 1000) }) : t('aw.title24')}
      footer={<><span className="aw-dim aw-foot">{d ? `${t('aw.period', { a: dayHhmm(d.from), b: dayHhmm(d.to) })}${d.cut ? ` ${t('aw.cut')}` : ''}` : ''}</span><button type="button" className="ui-btn ui-btn--go" onClick={close}>{t('ui.close')}</button></>}>
      {!d ? <p className="aw-dim">{q.error ? q.error.message : t('ui.loading')}</p> : <>
        <div className="aw-sum">
          <span><b>{kfmt(d.traffic.packets)}</b>{t('aw.packets')}{ch != null && <em className={ch < -30 ? 'bad' : ''}>{ch >= 0 ? '+' : ''}{ch} %</em>}</span>
          <span><b>{kfmt(d.traffic.blocked)}</b>{t('aw.blocked')}</span>
          <span className={d.traffic.off_s > 600 ? 'bad' : ''}><b>{d.traffic.off_s > 60 ? dur(d.traffic.off_s) : '0'}</b>{t('aw.off')}</span>
          {none.length > 0 && <span className="aw-none">✓ {t('aw.none')} {none.map((c) => t(`aw.c.${c.k}`).toLowerCase()).join(', ')}</span>}
        </div>
        {has.length ? <div className="aw-grid">{has.map((c) => (
          <section key={c.k} className={`aw-c aw-c--${c.tone}`}>
            <header><b>{c.n}</b><h3>{t(`aw.c.${c.k}`)}</h3>{c.note && <small>{c.note}</small>}</header>
            <div className="aw-l">{c.body}</div>
            <button type="button" className="aw-go" onClick={() => go(c.to)}>{t(`aw.go.${c.k}`)} →</button>
          </section>))}</div> : <p className="aw-calm">✓ {t('aw.calm')}</p>}
      </>}
    </Modal>)
}
const Row = ({ a, b, hot }: { a: ReactNode; b: string; hot?: boolean }) => <div className={`aw-r${hot ? ' hot' : ''}`}><span>{a}</span><small>{b}</small></div>
