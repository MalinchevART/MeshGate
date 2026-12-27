/* NOC, филтрите по пътя на пакета: вход → ядро → изход. Всеки филтър е порта в своя участък: червената спира, жълтата само брои, зелената пуска, сивата е изключена.
 * Лентата в портата е колко е хванала спрямо най-натоварената. Същата идея като в Метро, рисунката е на NOC. */
import type { ReactNode } from 'react'
import { t } from '../../i18n'
import type { FLRule } from '../spatial/FilterLine'
import { barTone } from '../spatial/FilterLine'
import { num } from './viz'
import './filterlane.css'

const STAGES = ['edge', 'core', 'egress'] as const, SIGN = { stop: '⛔', count: 'Σ', go: '▶', off: '○' }
export default function FilterLane<R extends FLRule>({ rules, day, sel, onSel, detail }: { rules: R[]; day: (r: R) => number; sel: string | null; onSel: (id: string | null) => void; detail: (r: R) => ReactNode }) {
  const mx = Math.max(1, ...rules.map(day)), chosen = rules.find((r) => r.id === sel)
  return (
    <div className="flane">
      <div className="flane-r">
        <div className="flane-e">{t('tl.outside')}</div>
        {STAGES.map((s, i) => { const L = rules.filter((r) => r.stage === s).sort((a, b) => (a.order ?? 999) - (b.order ?? 999)), stop = L.filter((r) => barTone(r) === 'stop').length, hit = L.reduce((a, r) => a + day(r), 0); return (
          <section key={s} className={`flane-s${s === 'core' ? ' core' : ''}`}><header><b>0{i + 1}</b><span><strong>{t(`noc.flt.stage.${s}`)}</strong><small>{t(`fln.${s}`)}</small></span></header>
            <p>{t('flane.sum', { n: L.length, s: stop, h: num(hit) })}</p>
            {!L.length ? <p className="none">{t('fln.none')}</p> : L.map((r) => { const k = barTone(r), n = day(r); return (
              <button key={r.id} id={`flt-${r.id}`} type="button" className={`flane-g flane-g--${k}${sel === r.id ? ' on' : ''}`} aria-expanded={sel === r.id} onClick={() => onSel(sel === r.id ? null : r.id)}>
                <i aria-hidden="true">{SIGN[k]}</i><span><b>{r.name}</b><small>{t(`fln.t.${k}`)}</small></span><em title={t('flt2.hits_h')}>{num(n)}</em><u style={{ width: `${n ? Math.max(1.5, (n / mx) * 100) : 0}%` }} /></button>) })}</section>) })}
        <div className="flane-e in">{t('fln.end')}</div>
      </div>
      {chosen ? <div className="flane-d">{detail(chosen)}</div> : <p className="noc-dim">{t('fln.how')}</p>}
    </div>)
}
