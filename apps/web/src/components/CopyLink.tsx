/* Вълна 1 №31: „Копирай връзка" — постоянен адрес на профил (/nodes/!id, /gateways/!id, /anomalies/<id>). */
import { copyText } from '../core/copy'
import { useState } from 'react'
import { t, useT } from '../i18n'

export function absoluteLink(path: string): string {
  return `${location.origin}${path}`
}

export function CopyLink({ path, className = 'nav-btn' }: { path: string; className?: string }) {
  useT()
  const [done, setDone] = useState(false)
  async function copy() {
    const url = absoluteLink(path)
    if (!await copyText(url)) return
    setDone(true); setTimeout(() => setDone(false), 1800)
  }
  return <button type="button" className={className} title={absoluteLink(path)} onClick={copy}>{done ? t('link.copied') : t('link.copy')}</button>
}
