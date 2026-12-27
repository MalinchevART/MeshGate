/* Панел „Знаци“ (бутон ⓘ): всички знаци от централния речник, групирани, + цветовете на обектите.
 * Страница може да добави свои секции: <LegendButton extra={[{ title, items:[{ glyph:'guard_on', text }] }]} /> */
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { GLYPHS, GROUP_TITLES } from '../../core/glyphs'
import type { GlyphGroup } from '../../core/glyphs'
import { useLang, t } from '../../i18n'
import Glyph from './Glyph'

export interface LegendSection { title: string; items: { glyph?: string; node?: ReactNode; text: string }[] }

export function LegendPanel({ open, onClose, extra = [] }: { open: boolean; onClose: () => void; extra?: LegendSection[] }) {
  const lang = useLang()
  useEffect(() => {
    if (!open) return
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [open, onClose])
  if (!open) return null
  const groups = Object.keys(GROUP_TITLES) as GlyphGroup[]
  return createPortal(
    <div className="kit-drawer-back" onClick={onClose}>
      <aside className="kit-drawer" role="dialog" aria-modal="true" aria-label={t('kit.legend_title')} onClick={(e) => e.stopPropagation()}>
        <header className="kit-drawer__head">
          <h2>{t('kit.legend_title')}</h2>
          <button className="ghost-btn" onClick={onClose} aria-label={t('ui.close')}>✕</button>
        </header>
        <p className="muted">{t('kit.legend_hint')}</p>
        {[...extra].map((s) => (
          <section key={s.title}>
            <h3>{s.title}</h3>
            <dl className="kit-legend">
              {s.items.map((it, i) => (
                <div key={i}><dt>{it.glyph ? <Glyph id={it.glyph} /> : it.node}</dt><dd>{it.text}</dd></div>
              ))}
            </dl>
          </section>
        ))}
        {groups.map((g) => (
          <section key={g}>
            <h3>{GROUP_TITLES[g][lang]}</h3>
            <dl className="kit-legend">
              {Object.entries(GLYPHS).filter(([, d]) => d.group === g).map(([id, d]) => (
                <div key={id}><dt><Glyph id={id} /></dt><dd>{d[lang]}</dd></div>
              ))}
            </dl>
          </section>
        ))}
        <section>
          <h3>{t('kit.legend_colors')}</h3>
          <p className="muted">{t('kit.legend_colors_hint')}</p>
          <div className="kit-swatches">
            {Array.from({ length: 12 }, (_v, i) => <span key={i} style={{ background: `var(--cat-${i + 1})` }} />)}
          </div>
        </section>
      </aside>
    </div>,
    document.body,
  )
}

export function LegendButton({ extra }: { extra?: LegendSection[] }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className="nav-btn kit-legend-btn" onClick={() => setOpen(true)}
              title={t('kit.legend_title')} aria-label={t('kit.legend_title')}>ⓘ</button>
      <LegendPanel open={open} onClose={() => setOpen(false)} extra={extra} />
    </>
  )
}
