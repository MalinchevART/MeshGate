/* „Пусни пакет“ (NOC): кога всеки гейт е чул същия пакет. Първият минава към MeshGate, останалите са копия. Времената са истински; пускането ги забавя, за да се видят. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { EntityChip } from '../../components/kit'
import { useLive } from '../../core/live'
import { t, useLang } from '../../i18n'
import { num } from './viz'

type Heard = { ears: { gateway: string; gateway_name: string | null; bridge: string; bridge_id: string | null; copies: number; first_ts: string }[] }
const DUR = 2600
export default function PacketRace({ pid, from }: { pid: number; from: string }) {
  useLang()
  const q = useLive<Heard>(`/v1/packets/${pid}/heard?from=${encodeURIComponent(from)}`)
  const L = useMemo(() => { const e = q.data?.ears ?? [], t0 = Math.min(...e.map((x) => Date.parse(x.first_ts))); return e.map((x) => ({ ...x, ms: Date.parse(x.first_ts) - t0 })).sort((a, b) => a.ms - b.ms) }, [q.data])
  const [p, setP] = useState(1), raf = useRef(0), mx = Math.max(1, L[L.length - 1]?.ms ?? 1)
  useEffect(() => () => cancelAnimationFrame(raf.current), [])
  if (L.length < 2) return null
  const play = () => { cancelAnimationFrame(raf.current); if (document.documentElement.dataset.motion === 'off' || matchMedia('(prefers-reduced-motion: reduce)').matches) { setP(1); return } const s = performance.now(); const f = (n: number) => { const x = Math.min(1, (n - s) / DUR); setP(x); if (x < 1) raf.current = requestAnimationFrame(f) }; raf.current = requestAnimationFrame(f) }
  return (
    <div className="prace"><div className="prace-h"><button type="button" className="noc-act noc-act--primary" onClick={play}>▶ {t('sp2.run.go')}</button><span className="noc-dim">{t('prc.sub', { n: L.length, ms: num(mx) })}</span></div>
      {L.slice(0, 16).map((e, i) => { const at = e.ms / mx, on = p >= at; return (
        <div key={e.gateway + e.bridge} className={`prace-r${i ? '' : ' first'}${on ? ' on' : ''}`}><EntityChip kind="gateway" id={e.gateway} name={e.gateway_name ?? undefined} /><div><i style={{ width: `${Math.min(p, at) * 100}%` }} /><u style={{ left: `${Math.min(p, at) * 100}%` }} /></div><b>{on ? (i ? `+${num(e.ms)} ms` : t('prc.first')) : ''}</b></div>) })}
    </div>)
}
