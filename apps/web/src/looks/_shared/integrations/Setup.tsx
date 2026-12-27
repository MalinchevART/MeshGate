/* „Съветници“: какво е свързано и какво още не е. Всеки ред казва истинското състояние и води точно там, където се прави;
 * където има съветник, стъпките се отварят под реда и сами се отмятат. */
import { useState } from 'react'
import WizardPanel from '../../../components/WizardPanel'
import { NavIcon } from '../../../components/kit'
import { can } from '../../../core/perms'
import type { Me } from '../../../core/types'
import { Link } from '../../../core/router'
import { t } from '../../../i18n'
import type { ItUi } from './IntegrationsScreen'
import { DEFS, GROUPS, progress, shown } from './catalog'
import type { Overview } from './catalog'
import { defName, stateText } from './Hub'
import Modules from './Modules'

export default function Setup({ o, me, Panel }: { o: Overview; me: Me; Panel: ItUi['Panel'] }) {
  const [open, setOpen] = useState<string | null>(null)
  const [only, setOnly] = useState(false)
  const by = new Map(o.items.map((x) => [x.id, x]))
  const defs = DEFS.filter((d) => by.has(d.id) && can(me.perms, d.module) && shown(d, me.modules))
  const p = progress(defs.map((d) => by.get(d.id)!))
  return (
    <div className="its">
      <Panel title={t('itm.title')} sub={t('itm.sub')}><Modules o={o} /></Panel>
      <Panel title={t('itx.p.title', { n: p.ok, m: p.all })} sub={t(p.ok === p.all ? 'itx.p.all' : 'itx.p.sub')}
        actions={<div className="ui-tabs" role="group"><button type="button" className={only ? '' : 'on'} aria-pressed={!only} onClick={() => setOnly(false)}>{t('itx.p.show_all')}</button><button type="button" className={only ? 'on' : ''} aria-pressed={only} onClick={() => setOnly(true)}>{t('itx.p.show_left', { n: p.all - p.ok })}</button></div>}>
        <div className="its-bar" role="progressbar" aria-valuemin={0} aria-valuemax={p.all} aria-valuenow={p.ok}><i style={{ width: `${p.all ? (p.ok / p.all) * 100 : 0}%` }} /></div>
      </Panel>
      {GROUPS.map((g) => { const rows = defs.filter((d) => d.group === g && (!only || by.get(d.id)!.state !== 'ok')); return rows.length > 0 && (
        <Panel key={g} title={t(`itx.g.${g}`)} sub={t(`itx.g.${g}.d`)}>
          <ul className="its-list">{rows.map((d) => { const x = by.get(d.id)!, on = open === d.id; return (
            <li key={d.id} className={`its-row its-row--${x.state}`}>
              <div className="its-line">
                <span className={`its-mark its-mark--${x.state}`} aria-hidden>{x.state === 'ok' ? '✔' : x.state === 'bad' ? '!' : x.state === 'wait' ? '…' : ''}</span>
                <NavIcon id={d.icon} />
                <div className="its-what"><b>{defName(d)}</b><span>{t(`itx.${d.id}.d`)}</span></div>
                <span className={`its-state its-state--${x.state}`}>{stateText(x)}</span>
                <div className="its-btns">
                  {d.wiz && <button type="button" className="ui-btn" aria-expanded={on} onClick={() => setOpen(on ? null : d.id)}>{t(on ? 'itx.steps_hide' : 'itx.steps')}</button>}
                  {x.url && <a className="ui-btn" href={x.url} target="_blank" rel="noopener noreferrer">{t('itx.open_app')} ↗</a>}
                  {x.state === 'off' ? <Link to={d.add} className="ui-btn ui-btn--go">{d.group === 'base' ? t('itx.do') : `+ ${t('itx.add')}`}</Link>
                    : x.state === 'ok' ? <><Link to={d.to} className="ui-btn">{t('help.open')} →</Link>{d.add !== d.to && <Link to={d.add} className="ui-btn">+ {t('itx.more')}</Link>}</>
                    : <Link to={d.to} className="ui-btn ui-btn--go">{t(d.group === 'base' ? 'itx.do' : x.state === 'bad' ? 'itx.look' : 'itx.finish')}</Link>}
                </div>
              </div>
              {on && d.wiz && <div className="its-wiz"><WizardPanel kind={d.wiz} title={false} /></div>}
            </li>) })}</ul>
        </Panel>) })}
    </div>)
}
