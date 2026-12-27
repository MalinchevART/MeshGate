import { useSyncExternalStore } from 'react'
import { getLang, subscribeLang, t, tn, translate, setLang, fmtDateTime, hasKey } from './core.ts'
import type { Lang, DictKey } from './core.ts'

export { t, tn, setLang, getLang, translate, fmtDateTime, hasKey }
export type { Lang, DictKey }
export { LANGS } from './core.ts'

/** Хук: връща текущия език и прерисува компонента при смяна. */
export function useLang(): Lang {
  return useSyncExternalStore(subscribeLang, getLang, getLang)
}

/** Хук за превод: const t = useT() — компонентът се прерисува при смяна на езика. */
export function useT() {
  useLang()
  return t
}
