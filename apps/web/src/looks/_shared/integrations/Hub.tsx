/* Хъбът: картина на всичко около MeshGate. „Нагласи“ отключва квадратчетата, влаченето се пази в профила (prefs.hub).
 * В средата: един голям квадрат MeshGate, в него уеб сървърът (управлението) и отдолу ядрото EMQX (MQTT). Второто ядро, мостът
 * между ядрата и вторият сървър са посивена заготовка. Цветът е само по живо състояние. */
import { useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent, ReactNode } from 'react'
import { NavIcon, Tip } from '../../../components/kit'
import { can } from '../../../core/perms'
import type { Me } from '../../../core/types'
import { setPref, usePrefs } from '../../../core/prefs'
import { navigate } from '../../../core/router'
import { t } from '../../../i18n'
import { DEFS, PLACES, clamp, placesOf, shown } from './catalog'
import type { Item, Overview, State, XY } from './catalog'
import Modules from './Modules'

export const defName = (d: { id: string; name?: string }): string => d.name ?? t(`itx.${d.id}`)
export const stateText = (x: Item | undefined): string => {
  const s = x?.state ?? 'off'
  if (x && (x.id === 'password' || x.id === 'users' || x.id === 'super')) return t(s === 'ok' ? 'itx.s.done' : 'itx.s.todo')
  if (x && s === 'ok' && x.of != null && x.of > 1) return t('itx.s.ok_n', { n: x.n ?? 0, m: x.of })
  return t(`itx.s.${s}`)
}

export default function Hub({ o, me }: { o: Overview; me: Me }) {
  const [pick, setPick] = useState(false)
  const prefs = usePrefs()
  const [edit, setEdit] = useState(false)
  const [drag, setDrag] = useState<{ id: string; at: XY; off: XY; moved: boolean } | null>(null)
  const box = useRef<HTMLDivElement | null>(null)
  const saved = placesOf(prefs.hub)
  const at = (id: string): XY => (drag?.id === id ? drag.at : saved[id])
  const by = new Map(o.items.map((x) => [x.id, x]))
  const defs = DEFS.filter((d) => d.hub && can(me.perms, d.module) && by.has(d.id) && shown(d, me.modules))
  const moved = Object.keys(prefs.hub ?? {}).length > 0

  const rel = (e: PointerEvent): XY => { const r = box.current!.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height] }
  const put = (id: string, xy: XY) => setPref({ hub: { ...(prefs.hub ?? {}), [id]: [clamp(xy[0]), clamp(xy[1])] } })
  const grab = (id: string) => ({
    onPointerDown: (e: PointerEvent) => { if (!edit) return; e.preventDefault(); const p = rel(e), a = at(id); (e.currentTarget as Element).setPointerCapture(e.pointerId); setDrag({ id, at: a, off: [a[0] - p[0], a[1] - p[1]], moved: false }) },
    onPointerMove: (e: PointerEvent) => { if (drag?.id !== id) return; const p = rel(e); setDrag({ ...drag, at: [clamp(p[0] + drag.off[0]), clamp(p[1] + drag.off[1])], moved: true }) },
    onPointerUp: () => { if (drag?.id !== id) return; if (drag.moved) put(id, drag.at); setDrag(null) },
    onPointerCancel: () => setDrag(null),
    onKeyDown: (e: KeyboardEvent) => {
      const s = ({ ArrowLeft: [-0.01, 0], ArrowRight: [0.01, 0], ArrowUp: [0, -0.02], ArrowDown: [0, 0.02] } as Record<string, XY>)[e.key]
      if (!edit || !s) return
      e.preventDefault(); const a = at(id); put(id, [a[0] + s[0], a[1] + s[1]])
    },
  })
  const pos = (id: string) => ({ left: `${at(id)[0] * 100}%`, top: `${at(id)[1] * 100}%` })
  const cls = (id: string, state: State) => `ith-n ith-n--${state}${edit ? ' mv' : ''}${drag?.id === id ? ' drag' : ''}`
  const line = (id: string, to: string, state: State) => <line key={`${id}-${to}`} x1={at(id)[0] * 100} y1={at(id)[1] * 100} x2={at(to)[0] * 100} y2={at(to)[1] * 100} className={`ith-l ith-l--${state}`} vectorEffect="non-scaling-stroke" />
  const plan = (id: string, body: ReactNode) => <Tip key={id} text={edit ? undefined : t(`itx.${id}.d`)}><div className={`${cls(id, 'plan')} ith-n--${id}`} style={pos(id)} tabIndex={0} {...grab(id)}>{body}</div></Tip>

  return (
    <div className="ith">
      <div className="ith-bar">
        <button type="button" className={`ui-btn${edit ? ' ui-btn--go' : ''}`} aria-pressed={edit} onClick={() => setEdit(!edit)}>{t(edit ? 'itx.h.done' : 'itx.h.edit')}</button>
        <button type="button" className="ui-btn" aria-expanded={pick} onClick={() => setPick(!pick)}>{t('itm.title')} {pick ? '▴' : '▾'}</button>
        {moved && <button type="button" className="ui-btn" onClick={() => setPref({ hub: {} })}>{t('itx.h.reset')}</button>}
        <span className="ith-hint">{t(edit ? 'itx.h.edit_h' : 'itx.h.hint')}</span>
        <span className="ith-leg">{(['ok', 'wait', 'bad', 'off', 'plan'] as const).map((s) => <span key={s}><i className={`ith-dot ith-dot--${s}`} />{t(`itx.s.${s}`)}</span>)}</span>
      </div>
      {pick && <div className="ith-pick"><p>{t('itm.sub')}</p><Modules o={o} /></div>}
      <div className={`ith-map${edit ? ' edit' : ''}`} ref={box}>
        <svg className="ith-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
          {defs.map((d) => line(d.id, 'core', by.get(d.id)!.state))}
          {line('web2', 'core', 'plan')}{line('link', 'core', 'plan')}{line('core2', 'link', 'plan')}
        </svg>
        <div className={`ith-core${edit ? ' mv' : ''}${drag?.id === 'core' ? ' drag' : ''}`} style={pos('core')} {...grab('core')} tabIndex={edit ? 0 : -1}>
          <b className="ith-core__t">MeshGate</b>
          <button type="button" className="ith-part ith-part--ok" disabled={edit} onClick={() => navigate('/admin/system')}><NavIcon id="system" /><span><b>{t('itx.web')}</b><small>{t('itx.web.d')}</small></span></button>
          <i className="ith-core__j" aria-hidden />
          <button type="button" className={`ith-part ith-part--${o.core.up ? 'ok' : 'bad'}`} disabled={edit} onClick={() => navigate('/broker')}><NavIcon id="broker" /><span><b>{t('itx.core1')}</b><small>{o.core.up ? t('itx.core1.d', { n: o.core.clients ?? 0 }) : t('itx.core1.down')}</small></span></button>
        </div>
        {plan('web2', <><b className="ith-core__t">{t('itx.web2')}</b><span className="ith-part"><NavIcon id="system" /><span><b>{t('itx.web')}</b></span></span><i className="ith-core__j" aria-hidden /><span className="ith-part"><NavIcon id="broker" /><span><b>EMQX (MQTT)</b></span></span><small>{t('itx.s.plan')}</small></>)}
        {plan('link', <><NavIcon id="bridges" /><b>{t('itx.link')}</b></>)}
        {plan('core2', <><span className="ith-n__h"><NavIcon id="broker" /><b>{t('itx.core2')}</b></span><span>{t('itx.core2.s')}</span><small>{t('itx.s.plan')}</small></>)}
        {defs.map((d) => { const x = by.get(d.id)!, off = x.state === 'off'; return (
          <Tip key={d.id} text={edit ? undefined : `${t(`itx.${d.id}.d`)} ${t(off ? 'itx.h.click_add' : 'itx.h.click_open')}`}>
            <button type="button" className={cls(d.id, x.state)} style={pos(d.id)} {...grab(d.id)} onClick={() => { if (!edit) navigate(off ? d.add : d.to) }}>
              <span className="ith-n__h"><NavIcon id={d.icon} /><b>{defName(d)}</b><i className={`ith-dot ith-dot--${x.state}`} /></span>
              <span className="ith-n__s">{stateText(x)}</span>{off && <em>+ {t('itx.add')}</em>}
            </button>
          </Tip>) })}
      </div>
    </div>)
}
export { PLACES }
