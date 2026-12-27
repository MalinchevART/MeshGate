/* Версия на сглобката — за да личи от пръв поглед кой билд върви.
 * Стойностите идват от vite.config.ts (define) при самото сглобяване на образа. */
import { t } from '../../i18n'

export const MG_VERSION = typeof __MG_VERSION__ === 'string' ? __MG_VERSION__ : 'dev'
export const MG_BUILD = typeof __MG_BUILD__ === 'string' ? __MG_BUILD__ : 'dev'
export const MG_COMMIT = typeof __MG_COMMIT__ === 'string' ? __MG_COMMIT__ : 'dev'

export function BuildTag({ full = false }: { full?: boolean }) {
  const txt = full ? `${MG_VERSION} · ${MG_BUILD} · ${MG_COMMIT}` : MG_VERSION
  return <span className="kit-build" title={t('build.hint', { b: MG_BUILD, c: MG_COMMIT })}>{txt}</span>
}
