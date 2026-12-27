/* №23: „Отчет за собственика“ на зле настроен гейт — готов текст BG/EN с доказателства и стъпки за поправка.
 * САМО за копиране: нищо не се изпраща автоматично. */
import { copyText } from '../core/copy'
import { useState } from 'react'
import { api } from '../api'
import { getLang } from '../i18n/core.ts'
import { t, useLang } from '../i18n'
import './panels.css'

const LANG_NAME = { bg: 'Български', en: 'English' } as const // i18n-ignore: имената на езиците са на собствения си език

type Rep = { lang: string; subject: string; text: string; evidence: string[]; steps: string[]; gateway: string; gateway_name: string | null }

export default function OwnerReport({ id }: { id: number | string }) {
  useLang()
  const [lang, setLang] = useState<'bg' | 'en'>(getLang() === 'en' ? 'en' : 'bg')
  const [rep, setRep] = useState<Rep | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const load = async (l: 'bg' | 'en') => {
    setLang(l); setErr(null); setCopied(false)
    try { setRep(await api<Rep>(`/v1/analytics/anomalies/${encodeURIComponent(String(id))}/owner-report?lang=${l}`)) } catch (e: any) { setErr(e.message) }
  }
  const copy = async () => {
    if (!rep) return
    if (await copyText(`${rep.subject}\n\n${rep.text}`)) setCopied(true)
    else (document.getElementById('owner-report-text') as HTMLTextAreaElement | null)?.select()      // остава Ctrl+C
  }
  return (
    <div className="mgp" role="region" aria-label={t('owner.title')}>
      <h3>{t('owner.title')}</h3>
      <p className="mgp__hint">{t('owner.what')}</p>
      {!rep ? <div className="mgp__row"><button type="button" className="mgp__btn" onClick={() => void load(lang)}>{t('owner.make')}</button></div> : (<>
        <div className="mgp__row">
          <div className="mgp__chips" role="group" aria-label={t('owner.lang')}>{(['bg', 'en'] as const).map((l) => <button key={l} type="button" aria-pressed={lang === l} className={`mgp__chip${lang === l ? ' on' : ''}`} onClick={() => void load(l)}>{LANG_NAME[l]}</button>)}</div>
          <button type="button" className="mgp__btn" onClick={() => void copy()}>{copied ? `✔ ${t('owner.copied')}` : t('owner.copy')}</button>
        </div>
        <p><b>{rep.subject}</b></p>
        <textarea id="owner-report-text" readOnly value={rep.text} rows={16} aria-label={t('owner.title')} onFocus={(e) => e.currentTarget.select()} />
        <p className="mgp__hint">{t('owner.no_send')}</p>
      </>)}
      {err && <p className="mgp__bad">{err}</p>}
    </div>
  )
}
