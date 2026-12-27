/* Избор на възел по име: пишеш част от името, избираш от списъка. */
import { useId, useMemo, useState } from 'react'
import { useLive } from '../../../core/live'
import type { MonNet } from '../../../core/mon'
import { t } from '../../../i18n'

const useNet = () => useLive<MonNet>('/v1/monitoring/network', { interval: 30_000 })
export function useNodeNames(): (id: string) => string {
  const q = useNet()
  const m = useMemo(() => new Map((q.data?.nodes ?? []).map((n) => [n.id, n.name])), [q.data])
  return (id) => m.get(id) ?? id
}
export function NodeIn({ onPick, placeholder, gateways, value }: { onPick: (id: string) => void; placeholder?: string; gateways?: boolean; value?: string }) {
  const q = useNet(), id = useId()
  const [v, setV] = useState(value ?? '')
  const L = (q.data?.nodes ?? []).filter((n) => !gateways || n.g)
  const take = (s: string) => { const m = /(![0-9a-f]{8})/i.exec(s); if (m) { onPick(m[1].toLowerCase()); setV('') } }
  return <><input className="nt-in" list={id} value={v} placeholder={placeholder} aria-label={placeholder ?? t('noc.node')} onChange={(e) => { setV(e.target.value); if (/ · ![0-9a-f]{8}$/i.test(e.target.value)) take(e.target.value) }} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); take(v) } }} />
    <datalist id={id}>{L.map((n) => <option key={n.id} value={`${n.name} · ${n.id}`} />)}</datalist></>
}
