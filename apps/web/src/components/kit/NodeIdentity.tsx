/* NodeIdentity — „кой е този възел“ в профила: ЧЕСТНО откъде е името (от самия възел / от картата на
 * мрежата / временно, докато не научим истинското …), ID-то с бутон за копиране (единственото
 * място, освен подсказките, където ID се вижда) и бутон „Дай прякор“ (локален, не отива в мрежата). */
import { copyText } from '../../core/copy'
import { useState } from 'react'
import { api } from '../../api'
import { refreshNames, useNodeLabel } from '../../names'
import { t, useLang } from '../../i18n'
import Tip from './Tip'

export default function NodeIdentity({ id, canEdit = true, className }: { id: string; canEdit?: boolean; className?: string }) {
  useLang()
  const L = useNodeLabel()(id)
  const [done, setDone] = useState(false)
  const [edit, setEdit] = useState(false)
  const [val, setVal] = useState('')
  const [err, setErr] = useState<string | null>(null)
  async function copy() {
    if (!await copyText(id)) return
    setDone(true); setTimeout(() => setDone(false), 1800)
  }
  async function save(v: string | null) {
    try {
      await api(`/v1/nodes/${encodeURIComponent(id)}/alias`, { method: 'PUT', body: JSON.stringify({ alias: v }) })
      setEdit(false); setErr(null); await refreshNames()
    } catch (e: any) { setErr(e?.message ?? String(e)) }
  }
  return (
    <span className={`kit-ident${className ? ` ${className}` : ''}`}>
      <Tip text={t(`name.origin_h.${L.origin}`)}>
        <span className={`kit-ident__why kit-ident__why--${L.origin}`} tabIndex={0}>{L.mark ? `${L.mark} ` : ''}{t(`name.origin.${L.origin}`)}{L.note ? ` · ${L.note}` : ''}</span>
      </Tip>
      <span className="kit-ident__id"><span className="mono" data-node-id>{id}</span>{' '}
        <button type="button" className="kit-ident__btn" onClick={copy} title={t('name.copy_id')}>{done ? t('name.copied') : t('name.copy_id')}</button></span>
      {canEdit && !edit && <button type="button" className="kit-ident__btn" onClick={() => { setVal(L.alias ?? ''); setEdit(true) }}>{t('name.give_alias')}</button>}
      {edit && (
        <span className="kit-ident__edit">
          <input value={val} autoFocus maxLength={40} placeholder={t('name.alias_prompt')} aria-label={t('name.give_alias')}
                 onChange={(e) => setVal(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void save(val.trim() || null); if (e.key === 'Escape') setEdit(false) }} />
          <button type="button" className="kit-ident__btn" onClick={() => void save(val.trim() || null)}>OK</button>
          {L.alias && <button type="button" className="kit-ident__btn" onClick={() => void save(null)}>×</button>}
          <button type="button" className="kit-ident__btn" onClick={() => setEdit(false)}>Esc</button>
          {err && <span className="kit-ident__err">{err}</span>}
        </span>
      )}
    </span>
  )
}
