/* Топлинна скала от студено към топло, обща за NOC и Метро (рисунката е на всеки облик): синьо → тъмнозелено → зелено → жълто → оранжево. */
import { t } from '../../i18n'
import './heat.css'

const STOPS = [[47, 107, 255], [22, 128, 96], [54, 200, 100], [255, 214, 64], [255, 132, 26]]
/** x от 0 до 1 → цвят */
export function heatColor(x: number): string {
  const p = Math.max(0, Math.min(1, x)) * (STOPS.length - 1), i = Math.min(STOPS.length - 2, Math.floor(p)), f = p - i
  return `rgb(${STOPS[i].map((c, k) => Math.round(c + (STOPS[i + 1][k] - c) * f)).join(' ')})`
}
export type HeatBy = 'all' | 'row'
/** Мястото на стойност по скалата. „all“ е спрямо всички (логаритмично, иначе един силен гейт прави останалите сини), „row“ е спрямо най-силния час на същия ред. */
export const heatAt = (v: number, rowMax: number, max: number, by: HeatBy) => (by === 'row' ? v / Math.max(1, rowMax) : Math.log1p(v) / Math.log1p(Math.max(1, max)))

export function HeatBar({ max, by, onBy, num }: { max: number; by: HeatBy; onBy: (b: HeatBy) => void; num: (n: number) => string }) {
  const mid = (x: number) => num(Math.round(Math.expm1(x * Math.log1p(max))))
  return (
    <div className="ht"><div className="ui-tabs" role="group">{(['all', 'row'] as const).map((k) => <button key={k} type="button" className={by === k ? 'on' : ''} aria-pressed={by === k} title={t(`ht.${k}_h`)} onClick={() => onBy(k)}>{t(`ht.${k}`)}</button>)}</div>
      <div className="ht-l"><span>{t('ht.cold')}</span><i style={{ background: `linear-gradient(90deg, ${[0, .25, .5, .75, 1].map(heatColor).join(', ')})` }} /><span>{t('ht.warm')}</span>
        {by === 'all' && <small>{[0.25, 0.5, 0.75, 1].map((x) => <span key={x}><b style={{ background: heatColor(x) }} />{x === 1 ? num(max) : `≈ ${mid(x)}`}</span>)}</small>}</div></div>)
}
