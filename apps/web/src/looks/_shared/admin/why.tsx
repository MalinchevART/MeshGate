/* „Защо“: чужда парола, блокиране и чистене на одита искат причина — тя остава завинаги в одита. */
import { useCallback, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Modal } from '../../../components/ui'
import { t } from '../../../i18n'

export function useWhy() {
  const [q, setQ] = useState<{ title: ReactNode; extra?: ReactNode } | null>(null)
  const [v, setV] = useState('')
  const res = useRef<((x: string | null) => void) | null>(null)
  const askWhy = useCallback((title: ReactNode, extra?: ReactNode) => new Promise<string | null>((ok) => { res.current = ok; setV(''); setQ({ title, extra }) }), [])
  const close = (x: string | null) => { setQ(null); res.current?.(x); res.current = null }
  const good = v.trim().length >= 3
  const whyDialog = (
    <Modal open={!!q} onClose={() => close(null)} title={q?.title} width={560}
      footer={<><button type="button" className="ui-btn" onClick={() => close(null)}>{t('ui.cancel')}</button><button type="submit" form="adx-why" className="ui-btn ui-btn--go" disabled={!good}>{t('ui.confirm')}</button></>}>
      <form id="adx-why" className="adx-form" onSubmit={(e: FormEvent) => { e.preventDefault(); if (good) close(v.trim()) }}>
        {q?.extra}
        <label>{t('adx.why')}<input autoFocus value={v} onChange={(e) => setV(e.target.value)} maxLength={300} placeholder={t('adx.why_ph')} /></label>
        <p className="adx-dim">{t('adx.why_h')}</p>
      </form>
    </Modal>)
  return { askWhy, whyDialog }
}
