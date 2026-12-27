/* Сравнение на два моста (кръстосана връзка 6): „само A · и двата · само B“ по гейтове, дял на общите пакети и кой чува първи.
 * От списъка „само при A“ — „Филтрирай“ или към профила на гейта (Довери). Данните: /v1/bridges/compare + матрицата. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { motionBus } from '../../core/motion/bus'
import { EntityChip, VizSwitch } from '../../components/kit'
import { FilterButton } from '../../components/FilterModal'
import { entityColor } from '../../core/colors'
import { useLive } from '../../core/live'
import { navigate } from '../../core/router'
import type { Me } from '../../core/types'
import { t, useLang } from '../../i18n'
import type { Bridge } from './data'
import { useMatrix } from './data'
import { hoursFor, useNoc } from './store'
import { num, pct, short } from './viz'

type Cmp = { a: { id: string; name: string }; b: { id: string; name: string }; gateways: { both: number; only_a: number; only_b: number; jaccard: number }
  packets: { both: number; only_a: number; only_b: number; jaccard: number }; latency: { a_first_pct: number | null; faster: string | null; n: number; p50_signed_ms: number; p95_ms: number } | null }

export default function Compare({ me }: { me: Me }) {
  useLang()
  const s = useNoc()
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 20_000 })
  const hours = Math.max(24, hoursFor(s))
  const mx = useMatrix(hours)
  const list = br.data ?? []
  const [a, setA] = useState(''), [b, setB] = useState('')
  useEffect(() => { if (list.length > 1 && !a) { setA(list[0].id); setB(list[1].id) } }, [list, a])
  const cmp = useLive<Cmp>(a && b && a !== b ? `/v1/bridges/compare?a=${a}&b=${b}&hours=${hours}` : null, { interval: 60_000 })
  const sets = useMemo(() => {
    const gws = mx.data?.gateways ?? []
    const A = gws.filter((g) => g.cells[a]), B = gws.filter((g) => g.cells[b])
    return {
      onlyA: A.filter((g) => !g.cells[b]).sort((x, y) => y.cells[a].packets - x.cells[a].packets),
      both: A.filter((g) => g.cells[b]).sort((x, y) => (y.cells[a].packets + y.cells[b].packets) - (x.cells[a].packets + x.cells[b].packets)),
      onlyB: B.filter((g) => !g.cells[a]).sort((x, y) => y.cells[b].packets - x.cells[b].packets),
    }
  }, [mx.data, a, b])
  // Е1ж: общите гейтове пулсират в средата (и проблясват, когато чуят пакет); гейт, сменил колоната, се плъзга от старата си страна
  const where = useRef<{ pair: string; m: Map<string, 'a' | 'both' | 'b'> }>({ pair: '', m: new Map() })
  const pair = `${a}|${b}`
  const moved = useMemo(() => {
    const out = new Map<string, string>()
    const W = where.current
    if (W.pair === pair && W.m.size) {
      const side = { a: 0, both: 1, b: 2 } as const
      const mark = (list: typeof sets.onlyA, now: 'a' | 'both' | 'b') => list.forEach((g) => { const was = W.m.get(g.gateway_id); if (was && was !== now) out.set(g.gateway_id, side[was] < side[now] ? 'mv-from-l' : 'mv-from-r'); else if (!was) out.set(g.gateway_id, 'mv-from-0') })
      mark(sets.onlyA, 'a'); mark(sets.both, 'both'); mark(sets.onlyB, 'b')
    }
    return out
  }, [sets, pair]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const m = new Map<string, 'a' | 'both' | 'b'>()
    sets.onlyA.forEach((g) => m.set(g.gateway_id, 'a')); sets.both.forEach((g) => m.set(g.gateway_id, 'both')); sets.onlyB.forEach((g) => m.set(g.gateway_id, 'b'))
    where.current = { pair, m }
  }, [sets, pair])
  const [ping, setPing] = useState<Record<string, number>>({})
  useEffect(() => {
    const hot: Record<string, { t: number; n: number }> = {}   // кога за последно и колко пъти (четността рестартира проблясването)
    const off = motionBus.subscribe((e) => { if (e.k === 'heard') hot[e.gw] = { t: Date.now(), n: (hot[e.gw]?.n ?? 0) + 1 } })
    const iv = setInterval(() => {
      const now = Date.now(), next: Record<string, number> = {}
      for (const [k, v] of Object.entries(hot)) { if (now - v.t < 900) next[k] = v.n; else delete hot[k] }
      setPing((p) => { const x = Object.keys(p), y = Object.keys(next); return x.length === y.length && x.every((k) => p[k] === next[k]) ? p : next })
    }, 300)
    return () => { off(); clearInterval(iv) }
  }, [])
  const ca = entityColor('bridge', a), cb = entityColor('bridge', b)
  const nm = (id: string) => list.find((x) => x.id === id)?.name ?? '…'
  const col = (title: string, color: string, rows: typeof sets.onlyA, br: string, withFilter: boolean) => (
    <div className={`noc-cmp__col${withFilter ? '' : ' noc-cmp__col--both'}`} style={{ ['--c' as any]: color }}>
      <h4><i />{title} <b>{rows.length}</b></h4>
      {rows.length === 0 ? <div className="noc-dim">{t('noc.cmp.none')}</div> : rows.slice(0, 8).map((g) => (
        <div key={`${g.gateway_id}${moved.get(g.gateway_id) ?? ''}`} className={`noc-cmp__row ${moved.get(g.gateway_id) ?? ''}${ping[g.gateway_id] ? (ping[g.gateway_id] % 2 ? ' mv-ping' : ' mv-ping2') : ''}`}>
          <EntityChip kind="gateway" id={g.gateway_id} name={g.name} />
          <span className="noc-dim">{short(g.cells[br]?.packets ?? g.total.packets)}</span>
          {withFilter && <><FilterButton me={me} context={{ gateway_id: g.gateway_id }} label="⛔" small /><button type="button" className="noc-link" onClick={() => navigate(`/gateways/${encodeURIComponent(g.gateway_id)}#gw-mode`)}>{t('noc.cmp.trust')}</button></>}
        </div>))}
      {rows.length > 8 && <div className="noc-dim">+{rows.length - 8}</div>}
    </div>
  )
  const total = Math.max(1, (cmp.data?.gateways.only_a ?? 0) + (cmp.data?.gateways.both ?? 0) + (cmp.data?.gateways.only_b ?? 0))
  const g = cmp.data?.gateways, pk = cmp.data?.packets
  return (
    <div className="noc-cmp">
      <div className="noc-cmp__pick">
        <select value={a} onChange={(e) => setA(e.target.value)} aria-label="A" style={{ borderLeft: `6px solid ${ca}` }}>{list.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
        <span className="noc-dim">{t('noc.cmp.vs')}</span>
        <select value={b} onChange={(e) => setB(e.target.value)} aria-label="B" style={{ borderLeft: `6px solid ${cb}` }}>{list.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
        <button type="button" className="noc-act" disabled={a === b} title={t('noc.cmp.swap')} aria-label={t('noc.cmp.swap')} onClick={() => { setA(b); setB(a) }}>⇄</button>
      </div>
      {a === b ? <div className="noc-empty">{t('noc.cmp.same')}</div> : (
        <VizSwitch id="noc-cmp" views={[
          { id: 'cols', label: t('noc.cmp.v_cols'), render: () => <div className="noc-cmp__cols">{col(`${t('noc.cmp.only')} ${nm(a)}`, ca, sets.onlyA, a, true)}{col(t('noc.cmp.both'), 'var(--accent-primary)', sets.both, a, false)}{col(`${t('noc.cmp.only')} ${nm(b)}`, cb, sets.onlyB, b, true)}</div> },
          { id: 'venn', label: t('noc.cmp.v_bar'), render: () => (
            <div className="noc-cmp__bars">
              {[{ k: t('noc.gateways'), x: g }, { k: t('noc.packets'), x: pk }].map(({ k, x }) => {
                const tt = Math.max(1, (x?.only_a ?? 0) + (x?.both ?? 0) + (x?.only_b ?? 0))
                return <div key={k} className="noc-cmp__bar"><span>{k}</span>
                  <div><i style={{ flex: x?.only_a ?? 0, background: ca }}>{short(x?.only_a)}</i><i style={{ flex: x?.both ?? 0, background: 'var(--accent-primary)' }}>{short(x?.both)}</i><i style={{ flex: x?.only_b ?? 0, background: cb }}>{short(x?.only_b)}</i></div>
                  <b>{t('noc.cmp.jaccard')} {pct((x?.jaccard ?? 0) * 100)}</b><em className="noc-dim">/ {num(tt)}</em></div>
              })}
            </div>) },
          { id: 'first', label: t('noc.cmp.v_first'), render: () => (
            <div className="noc-cmp__first">
              <div className="noc-cmp__big"><b style={{ color: ca }}>{pct(cmp.data?.latency?.a_first_pct)}</b><span>{t('noc.cmp.a_first', { b: nm(a) })}</span></div>
              <div className="noc-cmp__big"><b>{cmp.data?.latency?.faster ? nm(cmp.data.latency!.faster) : '≈'}</b><span>{t('noc.cmp.faster', { n: num(cmp.data?.latency?.n) })}</span></div>
              <div className="noc-cmp__big"><b>{num(cmp.data?.latency?.p95_ms)} ms</b><span>{t('noc.cmp.p95')}</span></div>
            </div>) },
        ]} />
      )}
      <div className="noc-dim">{t('noc.cmp.foot', { n: total, h: hours })}</div>
    </div>
  )
}
