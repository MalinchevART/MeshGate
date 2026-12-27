/* Топлинна карта гейт × мост (малки множества): всяка клетка = пакети; тънка лента отдолу = дял „първи“;
 * отстрани — обща лента на гейта, отгоре — на моста. Клик на ред/колона = фокус, който свети и в Sankey-то на зоните. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { usePrefs } from '../../core/prefs'
import { motionBus } from '../../core/motion/bus'
import { echoProps, isEcho, useEcho } from '../../core/motion/echo'
import { Glyph, Tip, NodeLabelText } from '../../components/kit'
import { entityColor } from '../../core/colors'
import { navigate } from '../../core/router'
import { t } from '../../i18n'
import { useMatrix, useZoneOfGateway } from './data'
import type { MGateway } from './data'
import { hoursFor, nocSetFocus, nocToggleFocus, useNoc } from './store'
import { num, pct, short } from './viz'
import { peekTitle } from '../../names'

const trustGlyph = (g: MGateway) => (g.trust === 'trusted' ? 'trusted' : g.trust === 'observed' ? 'watched' : 'unknown')

export function useFocusFns() {
  const { focus } = useNoc()
  const zg = useZoneOfGateway()
  return {
    focus,
    any: !!(focus.bridge || focus.gateway || focus.zone),
    gw: (id: string) => !(focus.gateway || focus.zone) || focus.gateway === id || (!!focus.zone && zg[id] === focus.zone),
    br: (id: string) => !focus.bridge || focus.bridge === id,
    zoneOfGw: zg,
  }
}

export default function Heat({ rows = 12, compact = false, pick, groups = true }: { rows?: number; compact?: boolean; pick?: (g: MGateway) => boolean; groups?: boolean }) {
  const s = useNoc()
  const hours = hoursFor(s)
  const m = useMatrix(hours)
  const ff = useFocusFns()
  const d = m.data
  // Е1ж: редът на гейта проблясва, когато гейтът чуе пакет; посоченият гейт светва и в другите графики (ехо)
  const echo = useEcho()
  // евтино и при стотици пакети/s: чутите се трупат в ref, екранът се опреснява най-много 4 пъти в секунда
  const { motion } = usePrefs()
  const [ping, setPing] = useState<Record<string, number>>({})
  const hot = useRef<Record<string, { t: number; n: number }>>({})   // кога за последно и колко пъти е чут (четността на броя рестартира проблясването)
  useEffect(() => {
    if (motion === 'off') { hot.current = {}; setPing({}); return }
    const off = motionBus.subscribe((e) => { if (e.k === 'heard') { const h = hot.current[e.gw]; hot.current[e.gw] = { t: Date.now(), n: (h?.n ?? 0) + 1 } } })
    const iv = setInterval(() => {
      const now = Date.now(), next: Record<string, number> = {}
      for (const [k, v] of Object.entries(hot.current)) { if (now - v.t < 800) next[k] = v.n; else delete hot.current[k] }
      setPing((p) => { const a = Object.keys(p), b = Object.keys(next); return a.length === b.length && a.every((k) => p[k] === next[k]) ? p : next })
    }, 250)
    return () => { off(); clearInterval(iv) }
  }, [motion])
  const gws = useMemo(() => [...(d?.gateways ?? [])].filter((g) => !pick || pick(g)).sort((a, b) => b.total.packets - a.total.packets).slice(0, rows), [d, rows])
  const cols = useMemo(() => [...(d?.bridges ?? [])].sort((a, b) => (a.direct ? -1 : b.direct ? 1 : b.total.packets - a.total.packets)), [d])
  const grp = useMemo(() => (['trusted', 'observed', 'unknown'] as const).map((k) => {
    const L = (d?.gateways ?? []).filter((g) => (k === 'unknown' ? g.trust !== 'trusted' && g.trust !== 'observed' : g.trust === k))
    const cells: Record<string, number> = {}; let tot = 0
    L.forEach((g) => { tot += g.total.packets; Object.entries(g.cells).forEach(([b, c]) => { cells[b] = (cells[b] ?? 0) + c.packets }) })
    return { k, n: L.length, cells, tot }
  }), [d])
  if (!d) return <div className="noc-empty">{t('noc.loading')}</div>
  if (!gws.length) return <div className="noc-empty">{t('noc.empty')}</div>
  const max = Math.max(1, ...gws.flatMap((g) => Object.values(g.cells).map((c) => c.packets)))
  const maxRow = Math.max(1, ...gws.map((g) => g.total.packets))
  const level = (v: number) => Math.round(12 + 78 * Math.sqrt(v / max))
  return (
    <div className="noc-heat" style={{ ['--cols' as any]: cols.length }}>
      <div className="noc-heat__row noc-heat__row--head">
        <div className="noc-heat__name">{t('noc.gateway')}</div>
        {cols.map((b) => (
          <Tip key={b.id} content={<><strong>{b.direct ? t('noc.direct') : b.name}</strong><div>{num(b.total.packets)} {t('noc.packets')} · {t('noc.heat.first')} {pct(b.total.first_win_pct)}</div><div className="kit-tip__detail">{b.direct ? t('noc.direct_hint') : t('noc.heat.col_hint')}</div></>}>
            <button type="button" className={`noc-heat__col${ff.focus.bridge === b.id ? ' on' : ''}`} style={{ ['--c' as any]: b.direct ? 'var(--text-muted)' : entityColor('bridge', b.id) }}
              onClick={() => nocToggleFocus('bridge', b.id)}><i /><span className="noc-heat__colt">{b.direct ? t('noc.direct') : b.name}</span></button>
          </Tip>
        ))}
        <div className="noc-heat__tot">Σ</div>
      </div>
      {groups && grp.map((r) => {
        const gmax = Math.max(1, ...grp.flatMap((x) => Object.values(x.cells)))
        return (
          <div key={r.k} className="noc-heat__row noc-heat__row--grp">
            <div className="noc-heat__name"><Glyph id={r.k === 'trusted' ? 'trusted' : r.k === 'observed' ? 'watched' : 'unknown'} /><strong>{t(`noc.trust.${r.k}`)}</strong><span className="noc-dim">{r.n}</span></div>
            {cols.map((b) => { const v = r.cells[b.id] ?? 0; return <div key={b.id} className={`noc-heat__cell${v ? '' : ' zero'}`} style={{ ['--c' as any]: b.direct ? 'var(--accent-primary)' : entityColor('bridge', b.id), ['--l' as any]: `${v ? Math.round(12 + 78 * Math.sqrt(v / gmax)) : 0}%` }}><span>{v ? short(v) : '·'}</span></div> })}
            <div className="noc-heat__tot"><span>{short(r.tot)}</span></div>
          </div>)
      })}
      {groups && <div className="noc-heat__sep" />}
      {gws.map((g) => {
        const dim = !ff.gw(g.gateway_id)
        // Е1ж: гейт без трафик „заспива“ (сиво, неподвижно) — не е чут от 30 мин и не е чут сега
        const asleep = !ping[g.gateway_id] && (!g.last_heard || Date.now() - Date.parse(g.last_heard) > 30 * 60e3)
        return (
          <div key={g.gateway_id} className={`noc-heat__row${dim ? ' dim' : ''}${ff.focus.gateway === g.gateway_id ? ' sel' : ''}${ping[g.gateway_id] ? (ping[g.gateway_id] % 2 ? ' noc-heat__row--ping' : ' noc-heat__row--ping2') : ''}${isEcho(echo, 'gateway', g.gateway_id) ? ' mv-echo' : ''}${asleep ? ' noc-heat__row--sleep' : ''}`} {...echoProps('gateway', g.gateway_id)}>
            <div className="noc-heat__name" title={asleep ? t('mv.sleep') : undefined}>
              <Glyph id={trustGlyph(g)} />
              <button type="button" className="noc-heat__gw" style={{ ['--c' as any]: entityColor('gateway', g.gateway_id) }} onClick={() => nocToggleFocus('gateway', g.gateway_id)}
                title={`${peekTitle(g.gateway_id, g.name)} · ${g.gateway_id}`}><i /><span className="noc-heat__gwn"><NodeLabelText id={g.gateway_id} name={g.name} /></span></button>
              <button type="button" className="noc-heat__open" onClick={() => navigate(`/gateways/${encodeURIComponent(g.gateway_id)}`)} title={t('noc.open_profile')} aria-label={t('noc.open_profile')}>›</button>
            </div>
            {cols.map((b) => {
              const c = g.cells[b.id]
              const v = c?.packets ?? 0
              const col = !ff.br(b.id)
              return (
                <Tip key={b.id} content={<><strong><NodeLabelText id={g.gateway_id} name={g.name} /> → {b.direct ? t('noc.direct') : b.name}</strong>
                  <div>{num(v)} {t('noc.packets')}{c ? ` · ${t('noc.heat.unique')} ${num(c.unique_pkts)} · ${t('noc.heat.first')} ${pct(c.first_win_pct)}` : ` · ${t('noc.heat.none')}`}</div></>}>
                  <button type="button" className={`noc-heat__cell${col ? ' dim' : ''}${v ? '' : ' zero'}${ff.focus.gateway === g.gateway_id && ff.focus.bridge === b.id ? ' sel' : ''}`}
                    onClick={() => nocSetFocus(ff.focus.gateway === g.gateway_id && ff.focus.bridge === b.id ? {} : { gateway: g.gateway_id, bridge: b.id })}
                    style={{ ['--c' as any]: b.direct ? 'var(--accent-primary)' : entityColor('bridge', b.id), ['--l' as any]: `${v ? level(v) : 0}%` }}>
                    <span>{v ? short(v) : '·'}</span>
                    {c && c.first_win_pct != null && <em style={{ width: `${c.first_win_pct}%` }} />}
                  </button>
                </Tip>
              )
            })}
            <div className="noc-heat__tot"><span>{short(g.total.packets)}</span><i style={{ width: `${(g.total.packets / maxRow) * 100}%`, background: entityColor('gateway', g.gateway_id) }} /></div>
          </div>
        )
      })}
      {!compact && <div className="noc-heat__foot noc-dim">{t('noc.heat.legend')}</div>}
    </div>
  )
}
