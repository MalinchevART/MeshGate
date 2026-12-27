/* №25: „Парк“ — разпределение по версия на фърмуера, хардуер и роля + подсказки
 * („стар фърмуер“, „ROUTER в гъст район“). Имената идват от резолвера на сървъра. */
import { useState } from 'react'
import { useLive } from '../core/live'
import { navigate } from '../core/router'
import { t, useLang } from '../i18n'
import './panels.css'

type Dist = { key: string; label: string; count: number; share: number }[]
type Hint = { kind: 'old_firmware' | 'router_dense' | 'firmware_unknown'; count: number; nodes: string[]; names: Record<string, string>
  latest?: string | null; radius_km?: number; near_min?: number; items?: { node: string; near: number; role: string }[] }
type Fleet = { total: number; latest: string | null; days: number; firmware: Dist; hardware: Dist; role: Dist; hints: Hint[] }

function Bars({ title, rows }: { title: string; rows: Dist }) {
  const max = Math.max(1, ...rows.map((r) => r.count))
  return (
    <div>
      <h3>{title}</h3>
      {rows.length === 0 ? <p className="mgp__hint">—</p> : (
        <ul className="mgp__facts">{rows.slice(0, 12).map((r) => (
          <li key={r.key}><div className="mgp__row" style={{ justifyContent: 'space-between' }}><b>{r.label}</b><span>{r.count} · {Math.round(r.share * 100)}%</span></div>
            <div className="mgp__meter" aria-hidden="true"><i style={{ width: `${(r.count / max) * 100}%` }} /></div></li>))}</ul>)}
    </div>
  )
}

export default function FleetPanel() {
  useLang()
  const [days, setDays] = useState(30)
  const q = useLive<Fleet>(`/v1/fleet?days=${days}`, { interval: 60_000 })
  const d = q.data
  if (!d) return <div className="mgp">{t('hist.loading')}</div>
  return (
    <div className="mgp">
      <div className="mgp__row">
        <label>{t('fleet.period')} <select value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 30, 90].map((x) => <option key={x} value={x}>{t('fleet.days', { n: x })}</option>)}</select></label>
        <span><b>{d.total}</b> {t('fleet.nodes')}{d.latest && <> · {t('fleet.latest')} <b>{d.latest}</b></>}</span>
      </div>
      {d.hints.length > 0 && <div><h3>{t('fleet.hints')}</h3>
        <ul className="mgp__facts">{d.hints.map((h) => (
          <li key={h.kind} className="warn"><b>{t(`fleet.hint.${h.kind}`, { n: h.count, v: h.latest ?? '', km: h.radius_km ?? '', m: h.near_min ?? '' })}</b>
            <div className="mgp__hint">{t(`fleet.hint.${h.kind}.d`)}</div>
            {h.nodes.length > 0 && <div className="mgp__chips">{h.nodes.map((n) => <button key={n} type="button" className="mgp__chip" onClick={() => navigate(`/nodes/${encodeURIComponent(n)}`)}>{h.names[n] ?? n}{h.items ? ` · ${h.items.find((i) => i.node === n)?.near ?? ''}` : ''}</button>)}</div>}
          </li>))}</ul></div>}
      <div className="mgp__stats" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', alignItems: 'start' }}>
        <Bars title={t('fleet.firmware')} rows={d.firmware} /><Bars title={t('fleet.hardware')} rows={d.hardware} /><Bars title={t('fleet.role')} rows={d.role} />
      </div>
    </div>
  )
}
