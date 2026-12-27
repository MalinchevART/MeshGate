/* №16: жива таблица на договора /v1/ext — точки с нужен обхват и канали на живо с брой слушатели. */
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import './panels.css'

type C = { version: string; rest: { method: string; path: string; scope: string | null; summary?: string }[]
  channels: { channel: string; schema: string; scope: string; listeners: number }[]
  hub: { clients: number; emitted: number; delivered: number; dropped: number } }

export default function ContractTable() {
  useLang()
  const q = useLive<C>('/v1/integration/contract', { interval: 10_000 })
  const d = q.data
  if (!d) return <div className="mgp">{t('hist.loading')}</div>
  return (
    <div className="mgp">
      <div className="mgp__stats">
        <div className="mgp__stat"><b>v{d.version}</b><span>{t('contract.version')}</span></div>
        <div className="mgp__stat"><b>{d.hub.clients}</b><span>{t('contract.clients')}</span></div>
        <div className="mgp__stat"><b>{d.hub.delivered}</b><span>{t('contract.delivered')}</span></div>
        <div className="mgp__stat"><b>{d.hub.dropped}</b><span>{t('contract.dropped')}</span></div>
      </div>
      <h3>{t('contract.channels')}</h3>
      <table className="mgp__table"><thead><tr><th>{t('contract.channel')}</th><th>{t('contract.schema')}</th><th>{t('contract.scope')}</th><th>{t('contract.listeners')}</th></tr></thead>
        <tbody>{d.channels.map((c) => <tr key={c.channel}><td><b>{c.channel}</b></td><td className="mono">{c.schema}</td><td className="mono">{c.scope}</td><td>{c.listeners}</td></tr>)}</tbody></table>
      <h3>{t('contract.rest')}</h3>
      <table className="mgp__table"><thead><tr><th>{t('contract.method')}</th><th>{t('contract.path')}</th><th>{t('contract.scope')}</th><th>{t('contract.what')}</th></tr></thead>
        <tbody>{d.rest.map((r) => <tr key={r.method + r.path}><td><b>{r.method}</b></td><td className="mono">{r.path}</td><td className="mono">{r.scope ?? t('contract.any')}</td><td>{r.summary}</td></tr>)}</tbody></table>
    </div>
  )
}
