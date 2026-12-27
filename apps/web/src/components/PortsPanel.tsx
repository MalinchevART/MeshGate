/* Е1 т.7 (остатък от прегледа): таблица на портовете — свои портове (частните приложения на Meshtastic
 * са 256–511, или име …_APP) с етикет. Записаните не светват като „непознат порт“. Общ за NOC и Метро. */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useToast } from './ui'
import { NodeLabelText } from './kit'
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import { HelpQ } from '../looks/_shared/help'

type U = { port: number | string; count: number; total: number; nodes: string[]; gateways: string[] }
type D = { ports: Record<string, string>; unknown_today: U[] }

export default function PortsPanel({ canAct }: { canAct: boolean }) {
  useLang()
  const toast = useToast()
  const q = useLive<D>('/v1/admin/ports', { interval: 60_000 })
  const [rows, setRows] = useState<[string, string][] | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (q.data && rows === null) setRows(Object.entries(q.data.ports)) }, [q.data, rows])
  if (!q.data || rows === null) return <div className="bkp-empty">{q.error ? q.error.message : '…'}</div>
  const saved = JSON.stringify(Object.entries(q.data.ports))
  const changed = JSON.stringify(rows.filter(([k, v]) => k.trim() && v.trim())) !== saved
  const noLabel = rows.filter(([k, v]) => k.trim() && !v.trim()).length   // ред без етикет не се пази — казва се
  async function save(next = rows!) {
    setBusy(true)
    try {
      const body = Object.fromEntries(next.filter(([k, v]) => k.trim() && v.trim()))
      const r = await api<D>('/v1/admin/ports', { method: 'PUT', body: JSON.stringify({ ports: body }) })
      setRows(Object.entries(r.ports)); toast.push('success', t('ports.saved')); await q.refresh()
    } catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  const set = (i: number, j: 0 | 1, v: string) => setRows(rows.map((r, n) => (n === i ? (j === 0 ? [v, r[1]] : [r[0], v]) : r)))
  return (
    <div className="bkp">
      <b className="bkp-sub">{t('ports.mine', { n: rows.length })}<HelpQ text={t('ports.mine_h')} /></b>
      <table className="noc-table">
        <thead><tr><th>{t('ports.port')}</th><th>{t('ports.label')}</th><th /></tr></thead>
        <tbody>
          {rows.map(([k, v], i) => (
            <tr key={i}>
              <td><input className="bkp-in bkp-num" value={k} disabled={!canAct} onChange={(e) => set(i, 0, e.target.value)} aria-label={t('ports.port')} /></td>
              <td><input className="bkp-in" value={v} disabled={!canAct} onChange={(e) => set(i, 1, e.target.value)} aria-label={t('ports.label')} /></td>
              <td className="r">{canAct && <button type="button" className="noc-act" onClick={() => setRows(rows.filter((_r, n) => n !== i))}>{t('ports.remove')}</button>}</td>
            </tr>))}
          {rows.length === 0 && <tr><td colSpan={3} className="bkp-dim">{t('ports.none')}</td></tr>}
        </tbody>
      </table>
      {canAct && (
        <div className="bkp-row">
          <button type="button" className="noc-act" onClick={() => setRows([...rows, ['', '']])}>{t('ports.add')}</button>
          {noLabel > 0 && <span className="bkp-warn">⚠ {t('ports.no_label', { n: noLabel })}</span>}
          {(changed || noLabel > 0) && <button type="button" className="noc-act noc-act--primary" disabled={busy || noLabel > 0} onClick={() => void save()}>{t('ui.save')}</button>}
        </div>
      )}
      <b className="bkp-sub">{t('ports.unknown', { n: q.data.unknown_today.length })}<HelpQ text={t('ports.unknown_h')} /></b>
      {q.data.unknown_today.length === 0 ? <div className="bkp-dim">{t('ports.unknown_none')}</div> : (
        <table className="noc-table"><thead><tr><th>{t('ports.port')}</th><th className="r">{t('ports.today')}</th><th>{t('ports.from')}</th><th /></tr></thead>
          <tbody>{q.data.unknown_today.map((u) => (
            <tr key={String(u.port)}>
              <td className="mono">{String(u.port)}</td><td className="r">{u.count}</td>
              <td>{u.nodes.slice(0, 3).map((n) => <span key={n} className="bkp-node"><NodeLabelText id={n} /></span>)}</td>
              <td className="r">{canAct && <button type="button" className="noc-act" onClick={() => setRows([...rows, [String(u.port), '']])}>{t('ports.to_table')}</button>}</td>
            </tr>))}</tbody></table>
      )}
    </div>
  )
}
