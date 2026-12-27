/* Общият бутон „Защо ми го показваш?“ — ползват го NOC „Внимание“ и Метро „Какво чака теб“. Облекчен от CSS класа на облика. */
import type { ReactNode } from 'react'
import { t } from '../../i18n'

export function WhyButton({ open, onToggle, className, icon }: { open: boolean; onToggle: () => void; className: string; icon?: ReactNode }) {
  return <button type="button" className={className} aria-expanded={open} onClick={onToggle}>{icon}{icon ? ' ' : ''}{t('sp2.att.why')}</button>
}
