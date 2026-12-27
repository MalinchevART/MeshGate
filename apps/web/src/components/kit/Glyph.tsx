/* Glyph — знак с ЕДНО значение навсякъде. Текстът при посочване идва от централния речник
 * core/glyphs.ts (двуезичен). Нов знак → добави го там (влиза и в панела „Знаци“). */
import type { ReactNode } from 'react'
import { GLYPHS } from '../../core/glyphs'
import { useLang } from '../../i18n'
import Tip from './Tip'

export interface GlyphProps {
  id: string
  /** допълнително, специфично за случая обяснение (под общото) */
  detail?: ReactNode
  /** клик → по-детайлен изглед */
  more?: string
  className?: string
}

export default function Glyph({ id, detail, more, className = '' }: GlyphProps) {
  const lang = useLang()
  const d = GLYPHS[id]
  if (!d) return <span className="glyph glyph--muted">{id}</span>
  const text = d[lang]
  return (
    <Tip content={<>{text}{detail && <div className="kit-tip__detail">{detail}</div>}</>} more={more}>
      <span className={`glyph glyph--${d.tone} ${className}`.trim()} role="img" aria-label={text} tabIndex={0}>{d.g}</span>
    </Tip>
  )
}
