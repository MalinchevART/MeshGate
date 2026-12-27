/* Метро, филтрите като бариери: пътят на пакета е линия с три контролни пункта (вход → ядро → изход), всеки филтър е бариера на своя пункт.
 * Червена спира, жълта само брои, зелена пуска, сива е изключена. Клик отваря веригата и действията. */
import type { ReactNode } from 'react'
import { t } from '../../i18n'
import { num } from './kit'
import './points.css'

export interface FLRule { id: string; name: string; stage: string; status: string; action: string; order?: number | null }
const STAGES = ['edge', 'core', 'egress'] as const
export const barTone = (r: FLRule) => (r.status === 'off' || r.status === 'expired' ? 'off' : r.action === 'allow' ? 'go' : r.status === 'enforce' ? 'stop' : 'count')

export default function FilterLine<R extends FLRule>({ rules, day, sel, onSel, detail }: { rules: R[]; day: (r: R) => number; sel: string | null; onSel: (id: string | null) => void; detail: (r: R) => ReactNode }) {
  const chosen = rules.find((r) => r.id === sel)
  return (
    <div className="fline">
      <div className="fline-row">
        <span className="tl-end tl-end--out">{t('tl.outside')}</span>
        {STAGES.map((s) => { const L = rules.filter((r) => r.stage === s).sort((a, b) => (a.order ?? 999) - (b.order ?? 999)); return (
          <section key={s} className="fline-st"><h3><i>{L.length}</i>{t(`noc.flt.stage.${s}`)}</h3><p className="sp-dim">{t(`fln.${s}`)}</p>
            {!L.length ? <p className="sp-dim">{t('fln.none')}</p> : L.map((r) => <button key={r.id} id={`flt-${r.id}`} type="button" className={`fline-b fline-b--${barTone(r)}${sel === r.id ? ' on' : ''}`} aria-expanded={sel === r.id} onClick={() => onSel(sel === r.id ? null : r.id)}>
              <i aria-hidden="true" /><span><b>{r.name}</b><small>{t(`fln.t.${barTone(r)}`)}</small></span><em title={t('flt2.hits_h')}>{num(day(r))}</em></button>)}</section>) })}
        <span className="tl-end">{t('fln.end')}</span>
      </div>
      {chosen ? <div className="fline-d">{detail(chosen)}</div> : <p className="sp-dim">{t('fln.how')}</p>}
    </div>)
}

/** „Кой шуми“: линията е колко е пратил за 24 ч, спирката по нея е обичайното. */
export function NoiseLines({ L, top, acts, who }: { L: { kind: string; id: string; n: number; norm: number; times: number }[]; top: number; acts: (i: number) => ReactNode; who: (i: number) => ReactNode }) {
  return <div className="nline">{L.map((x, i) => { const w = Math.max(4, (x.n / top) * 100), at = Math.min(w, (x.norm / top) * 100); return (
    <div key={x.kind + x.id} className="nline-r"><div className="nline-w">{who(i)}</div>
      <div className="nline-t" title={t('nt.ns.times', { x: x.times, n: x.norm })}><i className="ok" style={{ width: `${at}%` }} /><i className="over" style={{ left: `${at}%`, width: `${w - at}%` }} /><b className="norm" style={{ left: `${at}%` }} /><b className="now" style={{ left: `${w}%` }}>{num(x.n)}</b></div>
      <strong>{t('fln.times', { n: x.times })}</strong><div className="nline-a">{acts(i)}</div></div>) })}</div>
}
