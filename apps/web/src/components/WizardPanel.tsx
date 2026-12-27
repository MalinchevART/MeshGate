/* №13: съветник за първо свързване (гейт, мост, Home Assistant, n8n, Telegram) — 3–4 стъпки с ЖИВА проверка:
 * „чакам първи пакет…“ → „получен от <име>“. Проверката пита /v1/wizards/<вид>?since=<от кога чакаме>. */
import { useState } from 'react'
import { useLive } from '../core/live'
import { navigate } from '../core/router'
import { t, useLang } from '../i18n'
import { useNodeTitle } from '../names'
import './panels.css'

export type WizKind = 'gateway' | 'bridge' | 'ha' | 'n8n' | 'telegram'
const GO: Record<string, string> = { 'gateway.credential': '/broker#mqtt-users', 'gateway.broker': '/broker', 'bridge.exists': '/bridges?add=1', 'bridge.enabled': '/bridges',
  'bridge.connected': '/bridges', 'ha.enabled': '/automation/home-assistant', 'ha.credential': '/automation/home-assistant', 'ha.connected': '/automation/home-assistant', 'n8n.reachable': '/automation/n8n', 'n8n.mqtt_user': '/automation/n8n', 'n8n.token': '/automation/n8n',
  'telegram.channel': '/automation#notify', 'telegram.enabled': '/automation#notify' }

type Res = { kind: WizKind; steps: { id: string; done: boolean; current: boolean }[]; done: boolean; current: string | null
  first: null | { gateway?: { id: string; name: string | null }; from?: { id: string; name: string | null }; bridge?: string; channel?: string; nodes?: number; entities?: number } }

export default function WizardPanel({ kind, title, bridge }: { kind: WizKind; title?: boolean; bridge?: string }) {
  useLang()
  const [since] = useState(() => new Date().toISOString())
  const label = useNodeTitle()
  const q = useLive<Res>(`/v1/wizards/${kind}?since=${encodeURIComponent(since)}${bridge ? `&bridge=${encodeURIComponent(bridge)}` : ''}`, { interval: 3000 })
  const d = q.data
  const who = (x?: { id: string; name: string | null }) => (x ? (x.name ?? label(x.id)) : '')
  const first = d?.first
  const gotText = !first ? '' : kind === 'gateway' ? t('wiz.got_gw', { gw: who(first.gateway), from: who(first.from) })
    : kind === 'bridge' ? t('wiz.got_br', { br: first.bridge ?? '', from: who(first.from) })
    : kind === 'ha' ? t('wiz.got_ha', { n: first.nodes ?? 0, e: first.entities ?? 0 }) : t('wiz.got_tg', { ch: first.channel ?? '' })
  return (
    <div className="mgp" role="region" aria-label={t(`wiz.${kind}.title`)}>
      {title !== false && <h3>{t(`wiz.${kind}.title`)}</h3>}
      <p className="mgp__hint">{t(`wiz.${kind}.intro`)}</p>
      <ol className="mgp__steps">
        {(d?.steps ?? []).map((s) => {
          const last = s.id === 'first_packet' || s.id === 'sent' || s.id === 'entities' || s.id === 'event'
          const to = kind === 'bridge' && bridge ? `/bridges/${bridge}` : GO[`${kind}.${s.id}`]
          return (
            <li key={s.id} className={s.done ? 'done' : ''} aria-current={s.current ? 'step' : undefined}>
              <b>{s.done ? '✔ ' : s.current ? '… ' : ''}{t(`wiz.${kind}.${s.id}`)}</b>
              <div className="mgp__hint">{t(`wiz.${kind}.${s.id}.d`)}</div>
              {s.current && last && <div role="status"><b>{t('wiz.waiting')}</b></div>}
              {s.done && last && first && <div role="status"><b>{gotText}</b></div>}
              {s.current && to && to.split('#')[0] !== window.location.pathname + window.location.search && !(kind === 'bridge' && window.location.pathname === '/bridges') && <button type="button" className="mgp__btn" onClick={() => navigate(to)}>{t('wiz.open')}</button>}
            </li>
          )
        })}
      </ol>
      {d?.done && <p className="mgp__facts"><span>✔ {t('wiz.all_done')}</span></p>}
    </div>
  )
}
