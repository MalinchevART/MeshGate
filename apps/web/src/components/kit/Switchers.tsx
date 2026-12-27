/* Превключватели за езика, палитрата и облика — ползват се в хедъра на всеки облик и в профила. */
import { setPref, usePrefs } from '../../core/prefs'
import { LOOKS } from '../../looks/registry'
import { LANGS, t, useLang } from '../../i18n'
import { PALETTE_IDS, PALETTES } from '../../theme/palettes'
import type { PaletteId } from '../../theme/palettes'

export function LangSwitch() {
  const lang = useLang()
  return (
    <div className="kit-seg" role="group" aria-label={t('sw.language')} title={t('sw.language')}>
      {LANGS.map((l) => (
        <button key={l} type="button" className={l === lang ? 'active' : ''} aria-pressed={l === lang}
                onClick={() => setPref({ language: l })}>{l.toUpperCase()}</button>
      ))}
    </div>
  )
}

export function PaletteSwitch() {
  const lang = useLang()
  const { palette } = usePrefs()
  return (
    <label className="kit-sel" title={t('sw.palette')}>
      <span className="kit-sel__ico" aria-hidden="true">◐</span>
      <span className="kit-sel__lbl">{t('sw.palette')}:</span>
      <select value={palette} aria-label={t('sw.palette')} onChange={(e) => setPref({ palette: e.target.value as PaletteId })}>
        {PALETTE_IDS.map((p) => <option key={p} value={p}>{PALETTES[p].name[lang]}</option>)}
      </select>
    </label>
  )
}

export function LookSwitch() {
  const lang = useLang()
  const { look } = usePrefs()
  if (LOOKS.length < 2) return null
  // При два облика падащото меню няма смисъл — бутони (решение 18.11).
  if (LOOKS.length <= 3) {
    return (
      <div className="kit-seg" role="group" aria-label={t('sw.look')} title={t('sw.look')}>
        {LOOKS.map((l) => (
          <button key={l.id} type="button" className={l.id === look ? 'active' : ''} aria-pressed={l.id === look}
                  onClick={() => setPref({ look: l.id })}>{l.name[lang]}</button>
        ))}
      </div>
    )
  }
  return (
    <label className="kit-sel" title={t('sw.look')}>
      <span className="kit-sel__ico" aria-hidden="true">▣</span>
      <span className="kit-sel__lbl">{t('sw.look')}:</span>
      <select value={look} aria-label={t('sw.look')} onChange={(e) => setPref({ look: e.target.value })}>
        {LOOKS.map((l) => <option key={l.id} value={l.id}>{l.name[lang]}</option>)}
      </select>
    </label>
  )
}
