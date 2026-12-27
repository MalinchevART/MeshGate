/* Общи части на администрацията (NOC и Метро): потвърждение (вместо window.confirm), превод на API грешките, обвивка на действие с тост. */
import { useCallback, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Modal, useToast } from '../../../components/ui'
import { t, useT } from '../../../i18n'

/** const { ask, dialog } = useConfirm(); if (await ask(t('…'))) … ; {dialog} в JSX. */
export function useConfirm() {
  const [msg, setMsg] = useState<ReactNode | null>(null)
  const res = useRef<((v: boolean) => void) | null>(null)
  const ask = useCallback((m: ReactNode) => new Promise<boolean>((resolve) => { res.current = resolve; setMsg(m) }), [])
  const close = (v: boolean) => { setMsg(null); res.current?.(v); res.current = null }
  const dialog = (
    <Modal open={msg != null} onClose={() => close(false)} title={t('ui.confirm_title')} width={480}
           footer={<><button className="ghost-btn" onClick={() => close(false)}>{t('ui.cancel')}</button><button className="danger-btn" onClick={() => close(true)}>{t('ui.confirm')}</button></>}>
      <p>{msg}</p>
    </Modal>
  )
  return { ask, dialog }
}

/** Превежда кодовете на API грешките в четимо съобщение. */
export function errMsg(e: any): string {
  const m = String(e?.message ?? e)
  const key = ({
    locked: 'err.locked', rate_limited: 'err.rate_limited', unauthorized: 'err.unauthorized',
  } as Record<string, string>)[m]
  if (key) return t(key)
  const pol = /password_policy (.+)$/.exec(m)
  if (pol) return pol[1].split(',').map((r) => { const [k, v] = r.split(':'); return t(`pw.rule.${k}`, { n: v ?? '' }) }).join('; ')
  if (e?.code === 'conflict') return t('err.conflict', { msg: m })
  if (m.startsWith('conflict')) return t('err.conflict', { msg: m.replace(/^conflict:?\s*/, '') })
  if (m.startsWith('forbidden')) return t('err.forbidden', { msg: m.replace(/^forbidden:?\s*/, '') })
  return m
}

/** Обвива действие: тост при успех/грешка, връща true при успех. */
export function useDo() {
  const toast = useToast()
  return useCallback(async (fn: () => Promise<unknown>, okMsg?: string): Promise<boolean> => {
    try {
      await fn()
      if (okMsg) toast.push('success', okMsg)
      return true
    } catch (e) {
      toast.push('danger', errMsg(e))
      return false
    }
  }, [toast])
}
