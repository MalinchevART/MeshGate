import { useEsc } from '../core/useEsc'
import { useState } from 'react'
import { api } from '../api'
import { useT } from '../i18n'

/** forced: смяната е задължителна (администратор е поискал) — без „Затвори“. */
export default function ChangePassword({ onClose, onDone, forced = false }: {
  onClose: () => void; onDone: () => void; forced?: boolean
}) {
  const t = useT()
  const [oldPw, setOldPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [repeat, setRepeat] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [okMsg, setOkMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    if (newPw.length < 8) return setError(t('pw.too_short'))
    if (newPw !== repeat) return setError(t('pw.mismatch'))
    setBusy(true)
    try {
      await api('/v1/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ old_password: oldPw, new_password: newPw }),
      })
      setOkMsg(t('pw.done'))
      setTimeout(() => { onDone(); onClose() }, 1200)
    } catch (err: any) {
      setError(policyMessage(err.message, t))
    } finally {
      setBusy(false)
    }
  }

  useEsc(forced ? null : onClose)
  return (
    <div className="modal-back" onClick={okMsg && !forced ? onClose : undefined}>
      <form className="modal card" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <h2>{t('pw.title')}</h2>
        {forced && <div className="banner">{t('pw.forced')}</div>}
        <input type="password" autoFocus placeholder={t('pw.current')} value={oldPw}
               onChange={(e) => setOldPw(e.target.value)} />
        <input type="password" placeholder={t('pw.new')} value={newPw}
               onChange={(e) => setNewPw(e.target.value)} />
        <input type="password" placeholder={t('pw.repeat')} value={repeat}
               onChange={(e) => setRepeat(e.target.value)} />
        {error && <div className="error">{error}</div>}
        {okMsg && <div className="ok-box">{okMsg}</div>}
        <div className="form-row">
          {!forced && <button type="button" className="ghost-btn" onClick={onClose} disabled={!!okMsg}>{t('ui.close')}</button>}
          <button disabled={busy || !oldPw || !newPw}>{busy ? '…' : t('pw.submit')}</button>
        </div>
      </form>
    </div>
  )
}

/** „validation_failed: password_policy min_length:12,require_upper“ → четимо съобщение. */
export function policyMessage(msg: string, t: (k: string, v?: Record<string, string | number>) => string): string {
  const m = /password_policy (.+)$/.exec(msg || '')
  if (!m) return msg
  return m[1].split(',').map((r) => {
    const [k, v] = r.split(':')
    return t(`pw.rule.${k}`, { n: v ?? '' })
  }).join('; ')
}
