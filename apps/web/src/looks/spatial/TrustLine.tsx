/* Метро, „Линията на доверието“: седемте нива са спирки между MeshGate и външния свят. Колкото по-близо до MeshGate, толкова повече доверие;
 * големината е броят точки. В картата на една точка същата линия показва къде е тя. */
import { t } from '../../i18n'
import { HelpQ } from '../_shared/help'
import type { Level } from '../noc/pages/ZoneLadder'
import { num } from './kit'
import './points.css'

export const trustTone = (lv: number) => (lv <= 3 ? 'ok' : lv === 4 ? 'dmz' : 'out')
const BANDS = [['ok', 3], ['dmz', 1], ['out', 3]] as const

export default function TrustLine({ counts, levels, sel, onSel, at }: { counts?: Record<string, number>; levels?: Level[]; sel?: number | null; onSel?: (lv: number | null) => void; /** нивото на една точка: останалите са само ориентир */ at?: number }) {
  const mx = Math.max(1, ...Object.values(counts ?? {}))
  return (
    <div className={`tl${at != null ? ' tl--one' : ''}`} role="group" aria-label={t('tl.title')}>
      <div className="tl-bands" aria-hidden="true"><span />{BANDS.map(([k, n]) => <b key={k} className={`tl-b tl--${k}`} style={{ gridColumn: `span ${n}` }}>{t(`tl.band.${k}`)}</b>)}<span /></div>
      <div className="tl-row">
        <span className="tl-end">MeshGate</span>
        {[1, 2, 3, 4, 5, 6, 7].map((lv) => {
          const n = counts?.[String(lv)] ?? 0, z = levels?.find((x) => x.level === lv), on = at != null ? at === lv : sel === lv, d = at != null ? (on ? 46 : 22) : 34 + 30 * Math.sqrt(n / mx)
          const mode = !z || !z.templates.length ? null : !z.enabled ? 'off' : z.mode === 'enforce' ? 'enforce' : 'watch', hit = z ? (mode === 'enforce' ? z.last_24h.deny : z.last_24h.would_deny) ?? 0 : 0
          const body = <><i style={{ width: d, height: d }}>{at != null ? (on ? lv : '') : num(n)}</i><strong>{lv} · {t(`pt.lv.${lv}`)}</strong>{at != null ? on && <small>{t('tl.here')}</small> : mode && <small className={`tl-m tl-m--${mode}`}>{t(`pf.st.${mode}`)}{hit > 0 && mode !== 'off' ? ` · ${num(hit)}` : ''}</small>}</>
          return onSel ? <button key={lv} type="button" className={`tl-s tl--${trustTone(lv)}${on ? ' on' : ''}`} aria-pressed={on} title={t(`pt.lv.d${lv}`)} onClick={() => onSel(on ? null : lv)}>{body}</button> : <span key={lv} className={`tl-s tl--${trustTone(lv)}${on ? ' on' : ''}`} title={t(`pt.lv.d${lv}`)}>{body}</span>
        })}
        <span className="tl-end tl-end--out">{t('tl.outside')}</span>
      </div>
      {onSel && <p className="sp-dim">{t('tl.how')}<HelpQ text={t('tl.h')} /></p>}
    </div>)
}
