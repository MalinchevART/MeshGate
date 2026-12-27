/* „Копирай“ → „Копирано“; ако браузърът откаже — казва го, не мълчи. */
import { useState } from 'react'
import type { CSSProperties } from 'react'
import { copyText } from '../../core/copy'
import { t, useLang } from '../../i18n'

export function CopyButton({ text, className = 'nav-btn', style }: { text: string; className?: string; style?: CSSProperties }) {
  useLang()
  const [st, setSt] = useState<'' | 'ok' | 'no'>('')
  return <button type="button" className={className} style={style} aria-live="polite"
    onClick={() => void copyText(text).then((ok) => { setSt(ok ? 'ok' : 'no'); setTimeout(() => setSt(''), 1800) })}>
    {t(st === 'ok' ? 'ui.copied' : st === 'no' ? 'ui.copy_no' : 'ui.copy')}</button>
}
