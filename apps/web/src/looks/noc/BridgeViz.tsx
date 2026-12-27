/* Мостовете в няколко изгледа (VizSwitch): хоризонтни графики · мрежа от спарклайни (малки множества защита × мост) · плочки · таблица.
 * Всичко се кропва от четката на Пулса; клик на мост = фокус (свети в топлинната карта и Sankey), › = карта на моста. */
import { Glyph, Tip, VizSwitch } from '../../components/kit'
import { entityColor } from '../../core/colors'
import { navigate } from '../../core/router'
import { t } from '../../i18n'
import { sliceIdx, sum } from './data'
import type { Bridge, Pulse } from './data'
import { GUARD_IDS, guardName, guardWithout, isSpike, modeGlyph, modeOf, useGuardsMany } from './guards'
import type { GuardsData } from './guards'
import { nocToggleFocus, span, useNoc } from './store'
import { Horizon, Spark, num, pct, short, useSize } from './viz'
import { useBlockFlash, useSlideKey } from '../../core/motion/hooks'

const healthGlyph = (h: string) => (h === 'up' ? 'online' : h === 'down' ? 'offline' : 'unknown')

export function GuardStrip({ data, to, size = 15 }: { data?: GuardsData; to?: string; size?: number }) {
  if (!data) return <span className="noc-strip noc-strip--empty" />
  return (
    <span className="noc-strip" role="img" aria-label={t('noc.guards')}>
      {data.guards.map((g) => {
        const m = modeOf(g)
        return (
          <Tip key={g.guard} more={to} content={<>
            <strong>{guardName(g.guard)}</strong> · <Glyph id={modeGlyph[m]} /> {t(`noc.mode.${m}`)}
            <div>{t('noc.guards.blocked_24h')}: <b>{num(g.counters.h24.block)}</b>{g.counters.h24.would_block > 0 && <> (+{num(g.counters.h24.would_block)} {t('noc.guards.would')})</>}</div>
            <div className="kit-tip__detail">{t('noc.guards.without')}: {guardWithout(g.guard)}</div></>}>
            <span className={`noc-strip__c noc-strip__c--${m}${isSpike(g) ? ' spike' : ''}`} style={{ width: size, height: size }} tabIndex={0} />
          </Tip>
        )
      })}
    </span>
  )
}

/** Е1ж: класовете на живия мост — паднал = пунктир и сиво; току-що спрял = червен пулс (четността рестартира пулса) */
const liveCls = (b: Bridge, fl: Record<string, number>) => `${b.health === 'down' ? ' mv-down' : ''}${fl[b.id] ? (fl[b.id] % 2 ? ' mv-hit' : ' mv-hit2') : ''}`
/** Е1ж: спарклайнът се плъзга наляво, когато дойде нова минута (ключът е началото на последната колона) */
function Slide({ k, step, children }: { k: number; step: number; children: JSX.Element }) {
  return <div key={k} className="mv-slide" style={{ ['--mv-step' as any]: `${Math.max(2, step)}px` }}>{children}</div>
}

function Row({ b, p, gd, ia, ib, max, hot, wide, fl }: { b: Bridge; p: Pulse; gd?: GuardsData; ia: number; ib: number; max: number; hot: number; wide: boolean; fl: Record<string, number> }) {
  const { focus, win } = useNoc()
  const slideKey = useSlideKey(p.t1, p.step, !win)
  const [ref, sz] = useSize<HTMLDivElement>(80)
  const bp = p.bridges.find((x) => x.id === b.id)
  const blk = bp ? bp.blk.slice(ia, ib) : [], recv = bp ? bp.recv.slice(ia, ib) : []
  const sb = sum(blk), sr = sum(recv)
  const dim = !!focus.bridge && focus.bridge !== b.id
  const spikes = gd?.guards.filter(isSpike) ?? []
  return (
    <div className={`noc-brow${dim ? ' dim' : ''}${focus.bridge === b.id ? ' sel' : ''}${liveCls(b, fl)}`} title={b.health === 'down' ? t('mv.down') : undefined} style={{ ['--c' as any]: entityColor('bridge', b.id) }}>
      <div className="noc-brow__name">
        <Glyph id={healthGlyph(b.health)} />
        <button type="button" className="noc-brow__btn" onClick={() => nocToggleFocus('bridge', b.id)} title={t('noc.focus_hint')}><i />{b.name}</button>
        <button type="button" className="noc-heat__open" onClick={() => navigate(`/bridges/${b.id}`)} title={t('noc.open_bridge')} aria-label={t('noc.open_bridge')}>›</button>
        {!b.enabled && <span className="noc-tag">{t('noc.off')}</span>}
        {spikes.length > 0 && <Tip text={t('noc.guards.spike_hint')}><span className="noc-tag noc-tag--danger" tabIndex={0}>{t('noc.guards.spike')} ×{spikes.length}</span></Tip>}
        <span className="noc-sp" />
        <Tip text={t('noc.bridge.blocked_hint')}><span className="noc-brow__n" tabIndex={0}><b className={sb > 0 ? 'danger' : ''}>{short(sb)}</b> {t('noc.blocked')} · {pct(sr ? (sb / sr) * 100 : null)}</span></Tip>
      </div>
      <div className="noc-brow__chart" ref={ref}>{sz.w > 0 && <Slide k={slideKey} step={sz.w / Math.max(1, ib - ia)}><Horizon values={blk.length ? blk : [0]} w={sz.w} h={wide ? 34 : 28} max={max} color="var(--status-danger)" hot={hot} /></Slide>}</div>
      <GuardStrip data={gd} to={`/bridges/${b.id}`} size={13} />
    </div>
  )
}

export default function BridgeViz({ p, bridges, id = 'noc-bridges', grid = false }: { p: Pulse; bridges: Bridge[]; id?: string; grid?: boolean }) {
  const s = useNoc()
  const guards = useGuardsMany(bridges.map((b) => b.id))
  const [ia, ib] = sliceIdx(p, span(s))
  const max = Math.max(3, ...p.bridges.map((b) => Math.max(0, ...b.blk.slice(ia, ib))))
  const hot = -1
  const fl = useBlockFlash()
  const slideKey = useSlideKey(p.t1, p.step, !s.win)   // плъзга се само при нова колона, докато прозорецът следва „сега“
  const views = [
    { id: 'horizon', label: t('noc.viz.horizon'), render: () => (
      <div className="noc-brows">
        {bridges.map((b) => <Row key={b.id} b={b} p={p} gd={guards[b.id]} ia={ia} ib={ib} max={max} hot={hot} wide={false} fl={fl} />)}
        <div className="noc-dim noc-brows__legend">{t('noc.horizon.legend', { max: num(max) })}</div>
      </div>) },
    ...(grid ? [{ id: 'grid', label: t('noc.viz.sparkgrid'), render: () => <GuardGrid p={p} bridges={bridges} ia={ia} ib={ib} guards={guards} /> }] : []),
    { id: 'tiles', label: t('noc.viz.tiles'), render: () => (
      <div className="noc-tiles">
        {bridges.map((b) => {
          const bp = p.bridges.find((x) => x.id === b.id)
          const blk = bp ? bp.blk.slice(ia, ib) : [], recv = bp ? bp.recv.slice(ia, ib) : []
          const gd = guards[b.id]
          const nStop = gd?.guards.filter((g) => modeOf(g) === 'stop').length ?? 0, nCount = gd?.guards.filter((g) => modeOf(g) === 'count').length ?? 0
          const top = gd ? [...gd.guards].sort((a, c) => c.counters.h24.block - a.counters.h24.block)[0] : null
          return (
            <div key={b.id} className={`noc-tile${s.focus.bridge === b.id ? ' sel' : ''}${liveCls(b, fl)}`} title={b.health === 'down' ? t('mv.down') : undefined} style={{ ['--c' as any]: entityColor('bridge', b.id) }}>
              <div className="noc-tile__top"><Glyph id={healthGlyph(b.health)} /><button type="button" className="noc-brow__btn" onClick={() => nocToggleFocus('bridge', b.id)}><i />{b.name}</button>
                <button type="button" className="noc-heat__open" onClick={() => navigate(`/bridges/${b.id}`)} aria-label={t('noc.open_bridge')}>›</button></div>
              <button type="button" className="noc-tile__big noc-tile__big--go" title={t('noc.bridge.blocked_hint')} onClick={() => navigate(`/bridges/${b.id}`)}><b className={sum(blk) ? 'danger' : ''}>{short(sum(blk))}</b><span>{t('noc.blocked')}</span></button>
              <div className="noc-tile__spark"><Slide k={slideKey} step={220 / Math.max(1, ib - ia)}><Spark values={blk.length ? blk : [0]} w={220} h={36} color="var(--status-danger)" /></Slide></div>
              <div className="noc-dim">{short(sum(recv))} {t('noc.recv')} · {pct(sum(recv) ? (sum(blk) / sum(recv)) * 100 : null)}</div>
              <GuardStrip data={gd} to={`/bridges/${b.id}`} />
              <div className="noc-dim">{nStop} {t('noc.mode.stop.short').toLowerCase()} · {nCount} {t('noc.mode.count.short').toLowerCase()}{top && top.counters.h24.block > 0 ? ` · ${guardName(top.guard)}` : ''}</div>
            </div>
          )
        })}
      </div>) },
    { id: 'table', label: t('noc.viz.table'), render: () => (
      <div className="noc-scroll"><table className="noc-table">
        <thead><tr><th>{t('noc.bridge')}</th><th>{t('noc.state')}</th><th>{t('noc.direction')}</th><th className="r">{t('noc.recv')}</th><th className="r">{t('noc.blocked')}</th><th className="r">%</th><th>{t('noc.guards')}</th></tr></thead>
        <tbody>{bridges.map((b) => {
          const bp = p.bridges.find((x) => x.id === b.id)
          const sb = sum(bp?.blk ?? [], ia, ib), sr = sum(bp?.recv ?? [], ia, ib)
          return (
            <tr key={b.id} className={`${s.focus.bridge === b.id ? 'sel' : ''}${liveCls(b, fl)}`} onClick={() => nocToggleFocus('bridge', b.id)}>
              <td><button type="button" className="noc-brow__btn" style={{ ['--c' as any]: entityColor('bridge', b.id) }} onClick={(e) => { e.stopPropagation(); navigate(`/bridges/${b.id}`) }}><i />{b.name}</button></td>
              <td><Glyph id={healthGlyph(b.health)} /> {t(`noc.health.${b.health}`)}</td>
              <td>{t(`noc.dir.${b.direction}`)}</td>
              <td className="r">{num(sr)}</td><td className="r"><b className={sb ? 'danger' : ''}>{num(sb)}</b></td><td className="r">{pct(sr ? (sb / sr) * 100 : null)}</td>
              <td><GuardStrip data={guards[b.id]} to={`/bridges/${b.id}`} size={13} /></td>
            </tr>)
        })}</tbody></table></div>) },
  ]
  return <VizSwitch id={id} views={views} />
}

/** малки множества: ред = защита, колона = мост; всяка клетка е спарклайн на спрените в прозореца */
export function GuardGrid({ p, bridges, ia, ib, guards }: { p: Pulse; bridges: Bridge[]; ia: number; ib: number; guards: Record<string, GuardsData | undefined> }) {
  const { focus, win } = useNoc()
  const fl = useBlockFlash()
  const slideKey = useSlideKey(p.t1, p.step, !win)
  const rows = GUARD_IDS.map((g) => ({ g, per: bridges.map((b) => (p.bridges.find((x) => x.id === b.id)?.guards[g] ?? []).slice(ia, ib)) }))
  const maxAll = Math.max(1, ...rows.flatMap((r) => r.per.map((v) => Math.max(0, ...v))))
  return (
    <div className="noc-scroll noc-scroll--tall"><table className="noc-table noc-gg">
      <thead><tr><th>{t('noc.guards.guard')}</th>{bridges.map((b) => <th key={b.id} style={{ ['--c' as any]: entityColor('bridge', b.id) }}><button type="button" className="noc-brow__btn" title={t('noc.open_bridge')} onClick={() => navigate(`/bridges/${b.id}`)}><i />{b.name}</button></th>)}</tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.g}>
          <td><Tip content={<><strong>{guardName(r.g)}</strong><div className="kit-tip__detail">{t('noc.guards.without')}: {guardWithout(r.g)}</div></>}><span tabIndex={0}>{guardName(r.g)}</span></Tip></td>
          {bridges.map((b, i) => {
            const gd = guards[b.id]?.guards.find((x) => x.guard === r.g)
            const m = gd ? modeOf(gd) : 'off'
            const tot = sum(r.per[i])
            return (
              <td key={b.id} className={`${focus.bridge && focus.bridge !== b.id ? 'dim' : ''}${liveCls(b, fl)}`}>
                <span className="noc-gg__c"><Glyph id={modeGlyph[m]} /><span className="noc-gg__sp"><Slide k={slideKey} step={96 / Math.max(1, ib - ia)}><Spark values={r.per[i].length ? r.per[i] : [0]} w={96} h={26} max={maxAll} color={m === 'off' ? 'var(--text-muted)' : 'var(--status-danger)'} dot={false} /></Slide></span><b className={tot ? 'danger' : 'noc-dim'}>{short(tot)}</b></span>
              </td>)
          })}
        </tr>))}</tbody></table></div>
  )
}
