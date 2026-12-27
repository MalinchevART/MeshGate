import { useEffect, useState } from 'react'
import { api } from '../api'
import { navigate } from '../core/router'
import { t, useLang } from '../i18n'

type Active = { active: boolean; incident: { id: string; title: string } | null }

/** №34: червен бутон „Инцидент“ в горната лента (общ за NOC и Метро). Пулсира, докато инцидентът е активен. */
export default function IncidentButton({ canAct, className }: { canAct: boolean; className?: string }) {
  useLang()
  const [a, setA] = useState<Active | null>(null)
  useEffect(() => {
    let off = false
    const load = () => api<Active>('/v1/incidents/active').then((x) => { if (!off) setA(x) }).catch(() => {})
    void load()
    const h = setInterval(load, 20000)
    window.addEventListener('mg-incident', load)
    return () => { off = true; clearInterval(h); window.removeEventListener('mg-incident', load) }
  }, [])
  const on = !!a?.active
  if (!on && !canAct) return null
  return (
    <button type="button" className={`${className ?? ''} incident-btn${on ? ' incident-btn--on' : ''}`}
            onClick={() => navigate('/incident')} title={on ? t('inc.btn_on_tip') : t('inc.btn_tip')}>
      {on ? `● ${t('inc.btn_on')}` : `⚠ ${t('inc.btn')}`}
    </button>
  )
}
