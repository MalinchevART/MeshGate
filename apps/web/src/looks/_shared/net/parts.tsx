/* Малките общи части на „Мрежа и трафик“: „Чий е?“, UP/DOWN, парола, която се вижда веднъж. */
import { useState } from 'react'
import { t } from '../../../i18n'
import { OWNERS, OWNER_LEVEL } from '../../../core/net'
import type { Owner } from '../../../core/net'
import { getLang } from '../../../i18n'
import './net.css'

export const UpDown = ({ up, dim }: { up: boolean; dim?: string }) => <span className={up ? 'nt-up' : 'nt-down'}>{up ? '▲ UP' : '▼ DOWN'}{dim && <span className="nt-dim"> · {dim}</span>}</span>
export const OwnerTag = ({ o }: { o: Owner | null }) => <span className={`nt-tag nt-tag--${o ?? 'none'}`}>{t(o ? `nt.own.${o}` : 'nt.own.none')}</span>
export const n0 = (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString(getLang() === 'bg' ? 'bg-BG' : 'en-GB'))

/** „Чий е?“ — от отговора следват нивото, профилът и каналите. */
export function OwnerPick({ value, onChange, disabled }: { value: Owner | null; onChange: (o: Owner) => void; disabled?: boolean }) {
  return (
    <div className="nt-own" role="radiogroup" aria-label={t('nt.own.q')}>{OWNERS.map((o) => (
      <button key={o} type="button" role="radio" aria-checked={value === o} disabled={disabled} className={value === o ? 'on' : ''} onClick={() => onChange(o)}>
        <b>{t(`nt.own.${o}`)}</b><span>{t(`nt.own.${o}.d`)}</span><span className="nt-dim">{t('nt.level', { l: OWNER_LEVEL[o] })}</span></button>))}</div>)
}

export function Secret({ user, password, note, onClose }: { user: string; password: string; note?: string; onClose: () => void }) {
  const [ok, setOk] = useState(false)
  const copy = async () => { try { await navigator.clipboard.writeText(password); setOk(true) } catch { /* полето се маркира с клик */ } }
  return (
    <div className="nt-box nt-box--ok" role="status">
      <b>{t('nt.secret')}</b>
      <span>{t('nt.user')}: <code>{user}</code></span><span>{t('nt.pass')}: <code>{password}</code></span>
      {note && <span>{note}</span>}
      <div className="nt-row"><button type="button" className="nt-btn" onClick={() => void copy()}>{t(ok ? 'nt.copied' : 'nt.copy')}</button><button type="button" className="nt-btn" onClick={onClose}>{t('nt.close')}</button></div>
    </div>)
}
