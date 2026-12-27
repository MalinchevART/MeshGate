/* Служебните стойности от API-то („own“, „exempt“, „placeholder“) → дума за човека; непозната стойност остава каквато е. */
import { t } from '../i18n/core.ts'

export function label(group: 'zone' | 'quar' | 'cred' | 'sys' | 'attr', v: string | null | undefined): string {
  if (!v) return '—'
  if (group === 'zone' && v.startsWith('bridge:')) return t('val.zone.bridge')
  const k = `${group === 'attr' ? 'np.attr' : `val.${group}`}.${v}`
  const x = t(k)
  return x === k ? v : x
}
