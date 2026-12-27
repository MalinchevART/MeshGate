import { useEffect, useState } from 'react'
import { api } from '../api'
import { t, useLang } from '../i18n'

type Health = {
  sent_24h: number; failed_24h: number; unchecked: string[]; failing: string[]; simple_enabled: number
  channels: number; channels_enabled: number; level: string
  engine: { mode: string; leader: string; note: string }
}

/** „Система → Известия“: колко са пратени/провалени за 24 ч, има ли канал без проверка, кой двигател води. */
export default function NotifyHealth() {
  useLang()
  const [h, setH] = useState<Health | null>(null)
  useEffect(() => {
    const load = () => api<Health>('/v1/notifications/health').then(setH).catch(() => {})
    load()
    const iv = setInterval(load, 15000)
    return () => clearInterval(iv)
  }, [])
  if (!h) return null
  const warn = h.level !== 'ok' || h.unchecked.length > 0
  return (
    <section className="panel" style={{ fontSize: 'var(--fs-16)', margin: '12px 0' }} aria-label={t('nh.aria')}>
      <h2 style={{ fontSize: 'var(--fs-18, 1.2em)' }}>
        {t('nh.title', { state: warn ? t('nh.warn') : t('nh.ok') })}
      </h2>
      <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap' }}>
        <span><b>{h.sent_24h}</b> {t('nh.sent')}</span>
        <span style={{ color: h.failed_24h ? 'var(--status-danger)' : undefined }}><b>{h.failed_24h}</b> {t('nh.failed')}</span>
        <span style={{ color: h.unchecked.length ? 'var(--status-warning)' : undefined }}><b>{h.unchecked.length}</b> {t('nh.unchecked')}</span>
        <span><b>{h.channels_enabled}</b>/{h.channels} {t('nh.channels_on')}</span>
        <span><b>{h.simple_enabled}</b> {t('nh.simple')}</span>
      </div>
      {h.failing.length > 0 && <div style={{ marginTop: 6, color: 'var(--status-danger)' }}>{t('nh.failing', { list: h.failing.slice(0, 5).join(', ') })}{h.failing.length > 5 ? '…' : ''}</div>}
      <div className="muted small" style={{ marginTop: 6 }}>
        {t('nh.engine_lead')} <code>{h.engine.leader}</code> ({h.engine.mode === 'new' ? t('nh.mode_new') : t('nh.mode_old')}). {h.engine.note}
      </div>
      <div style={{ marginTop: 6 }}><a href="/automation">{t('nh.goto')}</a></div>
    </section>
  )
}
