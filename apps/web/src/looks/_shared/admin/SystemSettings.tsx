/* Основните настройки на сървъра (NOC и Метро): какво важи сега, какво е по подразбиране и избор от списък — нищо не се пише по памет.
 * Промененото се оцветява и се пази с един бутон. */
import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../../api'
import { hasKey, t, useLang } from '../../../i18n'
import { LANGS } from '../../../i18n'
import { PALETTES, PALETTE_IDS } from '../../../theme/palettes'
import { LOOKS } from '../../registry'
import { HelpQ } from '../help'
import type { ItUi } from '../integrations/IntegrationsScreen'
import { useDo } from './common'
import './screens.css'

type Ret = Record<string, { value: number | null; default: number }>
interface Sys { retention: Ret; defaults: Record<string, string>; factory: Record<string, string> }
// i18n-ignore: имената на езиците не се превеждат
const LANG_NAME: Record<string, string> = { bg: 'Български', en: 'English' }

/** всички часови зони, които браузърът знае; текущата е вътре дори да липсва в списъка */
const zones = (cur: string): string[] => {
  const all: string[] = (Intl as any).supportedValuesOf?.('timeZone') ?? ['Europe/Sofia', 'Europe/London', 'Europe/Berlin']
  return [...new Set(['UTC', cur, ...all])].sort()
}

export default function SystemSettings({ data, canAct, Panel, onSaved }: { data: Sys; canAct: boolean; Panel: ItUi['Panel']; onSaved: () => void }) {
  const lang = useLang()
  const run = useDo()
  const [def, setDef] = useState<Record<string, string>>({})     // само промененото
  const [ret, setRet] = useState<Record<string, string>>({})
  useEffect(() => { setDef({}); setRet({}) }, [JSON.stringify(data.defaults), JSON.stringify(data.retention)]) // eslint-disable-line react-hooks/exhaustive-deps
  const tz = useMemo(() => zones(data.defaults.timezone), [data.defaults.timezone])
  const opts: Record<string, [string, string][]> = {
    language: LANGS.map((l) => [l, LANG_NAME[l] ?? l]), palette: PALETTE_IDS.map((p) => [p, PALETTES[p].name[lang]]),
    look: LOOKS.map((l) => [l.id, l.name[lang]]), timezone: tz.map((z) => [z, z.replace(/_/g, ' ')]) }
  const name = (k: string, v: string) => opts[k]?.find(([id]) => id === v)?.[1] ?? v
  const LABEL: Record<string, string> = { language: t('sw.language'), palette: t('sw.palette'), look: t('sw.look'), timezone: t('admin.sys.timezone') }
  const dirtyD = Object.keys(def).filter((k) => def[k] !== data.defaults[k])
  const cur = (k: string) => { const v = data.retention[k]; return v.value == null ? '' : String(v.value) }
  const dirtyR = Object.keys(ret).filter((k) => ret[k] !== cur(k))
  const bad = dirtyR.some((k) => ret[k] !== '' && !(Number(ret[k]) >= 1 && Number(ret[k]) <= 3650))
  const save = async (body: object) => { if (await run(() => api('/v1/admin/system', { method: 'PUT', body: JSON.stringify(body) }), t('ui.saved'))) onSaved() }
  const bar = (n: number, go: () => void, off: () => void, no = false): ReactNode => n > 0 && (
    <div className="adx-save" role="status"><b>{t('adx.y_changed', { n })}</b><button type="button" className="ui-btn ui-btn--go" disabled={no} onClick={go}>{t('ui.save')}</button><button type="button" className="ui-btn" onClick={off}>{t('ui.cancel')}</button></div>)
  return (
    <div className="adx">
      <Panel title={t('admin.sys.defaults')} sub={t('admin.sys.defaults_hint')} hint={t('h.admin-system.defaults')}>
        <div className="adx-set">{Object.keys(LABEL).map((k) => { const v = def[k] ?? data.defaults[k], f = data.factory[k]; return (
          <label key={k} className={dirtyD.includes(k) ? 'ch' : ''}><span>{LABEL[k]}<HelpQ text={t(`adx.y_${k}_h`)} /></span>
            <select value={v} disabled={!canAct} onChange={(e) => setDef({ ...def, [k]: e.target.value })}>{!opts[k].some(([id]) => id === v) && <option value={v}>{v}</option>}{opts[k].map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select>
            <small>{v === f ? t('adx.y_is_def') : <>{t('adx.y_def', { v: name(k, f) })} {canAct && <button type="button" className="adx-lnk" onClick={(e) => { e.preventDefault(); setDef({ ...def, [k]: f }) }}>{t('adx.y_back')}</button>}</>}</small></label>) })}</div>
        {bar(dirtyD.length, () => void save({ defaults: Object.fromEntries(dirtyD.map((k) => [k, def[k]])) }), () => setDef({}))}
      </Panel>
      <Panel title={t('admin.sys.retention')} sub={t('adx.y_ret_sub')} hint={t('h.admin-system.retention')}>
        <div className="adx-set adx-set--ret">{Object.entries(data.retention).filter(([k]) => k !== 'outbound_log_days').map(([k, r]) => { const v = ret[k] ?? cur(k), eff = v === '' ? r.default : Number(v); return (
          <label key={k} className={dirtyR.includes(k) ? 'ch' : ''}><span>{hasKey(`admin.ret.${k}`) ? t(`admin.ret.${k}`) : k}</span>
            <input type="number" min={1} max={3650} value={v === '' ? r.default : v} disabled={!canAct} onChange={(e) => setRet({ ...ret, [k]: e.target.value === String(r.default) ? '' : e.target.value })} />
            <small>{eff === r.default ? t('adx.y_is_def') : <>{t('adx.y_def', { v: t('adx.y_days', { n: r.default }) })} {canAct && <button type="button" className="adx-lnk" onClick={(e) => { e.preventDefault(); setRet({ ...ret, [k]: '' }) }}>{t('adx.y_back')}</button>}</>}</small></label>) })}</div>
        {bar(dirtyR.length, () => void save({ retention: Object.fromEntries(dirtyR.map((k) => [k, ret[k] === '' ? null : Number(ret[k])])) }), () => setRet({}), bad)}
      </Panel>
    </div>)
}
