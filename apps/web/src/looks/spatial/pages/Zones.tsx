/* Зони: райони на транзитната карта и потоците между тях като firewall (пуснато / броено / отказано) — карта, матрица на политиките (редактира се), списък. Следва Машината на времето. */
import { TimeSlot } from '../TimeBar'
import { useState } from 'react'
import { api } from '../../../api'
import { EntityChip, Glyph, Tip, VizSwitch } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { can } from '../../../core/perms'
import { t, useLang } from '../../../i18n'
import { useDo } from '../../_shared/admin/common'
import type { PageProps } from '../../types'
import type { Flow } from '../data'
import { useNetCtx } from '../net'
import { Empty, Kpi, PageHead, Pill, SpPanel, lineColor, num, zoneColor } from '../kit'
import { useWidth } from '../useSize'
import { hhmmss } from '../../_shared/fmt'
import { ModelView } from '../../_shared/model/ModelView'
import { HelpQ } from '../../_shared/help'
import { DST, RuleEditor, SRC, cellOf } from '../../_shared/net/Zones'
import type { ZPolicy } from '../../_shared/net/Zones'

type ZoneRow = { zone: string; label: string; kind: string; members: number; out: { h24: { allow: number; deny: number; monitor: number } }; in: { h24: { allow: number; deny: number; monitor: number } } }
const ZN = (z: string, br: Record<string, string>) => (z.startsWith('bridge:') ? (z === 'bridge:*' ? t('sp.zones.any_bridge') : br[z.slice(7)] ?? t('spm.gone')) : t(`noc.zone.${z}`))

function ZoneMap({ flows, zones, bn, sel, onSel }: { flows: Flow[]; zones: ZoneRow[]; bn: Record<string, string>; sel: string | null; onSel: (k: string | null) => void }) {
  const [ref, W] = useWidth<HTMLDivElement>(640)
  const bridgesInFlows = [...new Set(flows.flatMap((f) => [f.src, f.dst]).filter((z) => z.startsWith('bridge:') && z !== 'bridge:*'))]
  const left = ['internal', 'own', 'external', 'iot'], right = ['ha', 'air']
  const nb = bridgesInFlows.length
  const H = Math.max(460, 110 + Math.max(left.length, nb) * 92)
  const pos: Record<string, { x: number; y: number; w: number; h: number; c: string }> = {}
  const nw = Math.min(250, W * 0.18)
  const span = (i: number, n: number, h: number) => 40 + (n <= 1 ? (H - 80 - h) / 2 : i * ((H - 80 - h) / (n - 1)))
  left.forEach((z, i) => { pos[z] = { x: 24, y: span(i, left.length, 60), w: nw, h: 60, c: zoneColor(z) } })
  bridgesInFlows.forEach((z, i) => { pos[z] = { x: W * 0.31, y: span(i, nb, 56), w: nw, h: 56, c: lineColor(z.slice(7)) } })
  pos.core = { x: W * 0.56, y: H / 2 - 70, w: nw, h: 140, c: 'var(--accent-primary)' }
  right.forEach((z, i) => { pos[z] = { x: W - nw - 24, y: span(i, right.length, 60), w: nw, h: 60, c: zoneColor(z) } })
  const zr = (z: string) => zones.find((x) => x.zone === z)
  const mx = Math.max(1, ...flows.map((f) => f.total))
  const anchor = (z: string, side: 'l' | 'r', off = 0) => { const p = pos[z]; return p ? { x: side === 'r' ? p.x + p.w : p.x, y: p.y + p.h / 2 + off } : null }
  const outFl = flows.filter((f) => pos[f.src === 'bridge:*' ? 'core' : f.src] && pos[f.dst])
  return (
    <div ref={ref} className="sp-zmap">
      {W > 0 && (
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t('sp.zones.aria')}>
          {outFl.map((f, i) => {
            const sKey = f.src === 'bridge:*' ? 'core' : f.src
            const a = anchor(sKey, sKey === 'core' && f.dst !== 'core' ? 'r' : 'r', (i % 3 - 1) * 9), b = anchor(f.dst, 'l', (i % 3 - 1) * 9)
            if (!a || !b) return null
            const key = `${f.src}>${f.dst}`
            const wv = 2 + Math.min(18, (Math.log10(1 + f.total) / Math.log10(1 + mx)) * 18)
            const denyOnly = f.deny > 0 && f.allow === 0
            const col = denyOnly ? 'var(--status-danger)' : zoneColor(sKey === 'core' ? f.src : f.src)
            const wd = f.total ? Math.max(2.5, wv * (f.deny / f.total)) : 0
            const mx2 = (a.x + b.x) / 2
            return (
              <Tip key={key} content={<><b>{ZN(f.src, bn)} → {ZN(f.dst, bn)}</b><div>{t('sp.flow.allow')}: {num(f.allow)}</div><div>{t('sp.flow.deny')}: {num(f.deny)}</div><div>{t('sp.flow.monitor')}: {num(f.monitor)}</div>{f.policy && <div>{t('sp.zones.policy')}: {t(`sp.act.${f.policy}`)}</div>}<div className="kit-tip__detail">{t('sp.zones.click_flow')}</div></>}>
                <g style={{ cursor: 'pointer' }} onClick={() => onSel(sel === key ? null : key)} tabIndex={0} role="button" aria-label={key}>
                  <path d={`M ${a.x} ${a.y} C ${mx2} ${a.y}, ${mx2} ${b.y}, ${b.x} ${b.y}`} fill="none" stroke={col} strokeWidth={wv} strokeLinecap="round" strokeDasharray={f.deny > 0 && f.allow === 0 ? '10 8' : undefined} opacity={sel && sel !== key ? 0.25 : 0.85} />
                  {!denyOnly && f.deny > 0 && <path d={`M ${a.x} ${a.y} C ${mx2} ${a.y}, ${mx2} ${b.y}, ${b.x} ${b.y}`} fill="none" stroke="var(--status-danger)" strokeWidth={wd} strokeDasharray="3 7" strokeLinecap="round" opacity={sel && sel !== key ? 0.2 : 0.95} />}
                  {f.monitor > 0 && <path d={`M ${a.x} ${a.y + wv / 2 + 3} C ${mx2} ${a.y + wv / 2 + 3}, ${mx2} ${b.y + wv / 2 + 3}, ${b.x} ${b.y + wv / 2 + 3}`} fill="none" stroke="var(--status-warning)" strokeWidth={3} strokeDasharray="2 6" opacity={0.9} />}
                  <path d={`M ${a.x} ${a.y} C ${mx2} ${a.y}, ${mx2} ${b.y}, ${b.x} ${b.y}`} fill="none" stroke="transparent" strokeWidth={Math.max(wv, 16)} />
                  {f.deny > 0 && <text x={mx2} y={(a.y + b.y) / 2 - 8} textAnchor="middle" className="sp-svg-t" fill="var(--status-danger)">✋ {num(f.deny)}</text>}
                </g>
              </Tip>
            )
          })}
          {Object.entries(pos).map(([z, p]) => {
            const r = zr(z)
            const n = z === 'core' ? flows.filter((f) => f.dst === 'core').reduce((s, f) => s + f.total, 0) : flows.filter((f) => f.src === z || f.dst === z).reduce((s, f) => s + f.total, 0)
            const on = sel?.startsWith(`${z}>`) || sel?.endsWith(`>${z}`)
            return (
              <g key={z} className={`sp-zn${on ? ' on' : ''}`} style={{ cursor: 'pointer' }} role="button" tabIndex={0} aria-label={z === 'core' ? t('noc.zone.core') : ZN(z, bn)} onClick={() => { const top = [...flows].filter((f) => (f.src === z || f.dst === z || (z === 'core' && f.src === 'bridge:*'))).sort((a, b) => b.total - a.total)[0]; if (top) onSel(`${top.src}>${top.dst}`) }}>
                <rect x={p.x} y={p.y} width={p.w} height={p.h} rx={16} fill={p.c} fillOpacity={0.14} stroke={p.c} strokeWidth={on ? 4 : 2.5} strokeDasharray={z === 'air' ? '8 5' : undefined} />
                <text x={p.x + 14} y={p.y + (p.h > 70 ? 32 : 26)} className="sp-svg-t">{z === 'core' ? t('noc.zone.core') : ZN(z, bn)}</text>
                <text x={p.x + 14} y={p.y + (p.h > 70 ? 54 : 46)} className="sp-svg-s">{num(n)} {t('sp.zones.msgs')}{r ? ` · ${r.members} ${t('sp.zones.members')}` : ''}</text>
                {z === 'air' && <text x={p.x + p.w - 30} y={p.y + 36} className="sp-svg-m">🛡</text>}
              </g>
            )
          })}
        </svg>
      )}
    </div>
  )
}

function FlowDetail({ f, bn, me, refresh }: { f: Flow; bn: Record<string, string>; me: PageProps['me']; refresh: () => void }) {
  const smp = useLive<{ samples: { ts: string; topic: string; reason?: string; verdict?: string }[] }>(`/v1/zones/samples?src=${encodeURIComponent(f.src)}&dst=${encodeURIComponent(f.dst)}&limit=6`)
  const run = useDo()
  // „към ядрото“ няма политика между зони — входящият трафик се решава от филтрите
  const toCore = f.dst === 'core'
  const ok = can(me.perms, 'zones', 'configure') && !toCore
  // политиката на потока се сменя оттук (като в матрицата): резултатът се показва, „Отмени“ връща предишната
  const setPol = async (action: string) => {
    const body = (a: string) => JSON.stringify({ cells: [{ src_zone: f.src.startsWith('bridge:') ? 'bridge:*' : f.src, dst_zone: f.dst.startsWith('bridge:') ? 'bridge:*' : f.dst, action: a }] })
    if (await run(() => api('/v1/zones/policy', { method: 'PUT', body: body(action) }), t('sp.saved'))) refresh()
  }
  return (
    <div className="sp-gdet">
      <div className="sp-gdet__h"><h3>{ZN(f.src, bn)} → {ZN(f.dst, bn)}</h3>{f.policy && <Pill tone={f.policy === 'deny' ? 'bad' : f.policy === 'monitor' ? 'warn' : 'ok'}>{t('sp.zones.policy')}: {t(`sp.act.${f.policy}`)}</Pill>}
        {ok && <div className="sp-seg" role="group" aria-label={t('sp.zones.policy')}>{['allow', 'monitor', 'deny'].map((a) => <button key={a} type="button" className={f.policy === a ? 'on' : ''} aria-pressed={f.policy === a} onClick={() => f.policy !== a && void setPol(a)}>{t(`sp.act.${a}`)}</button>)}</div>}</div>
      {toCore && <p className="sp-dim">{t('sp.zones.core_note')} <button type="button" className="sp-btn" onClick={() => navigate('/filters')}>{t('nav.filters')} →</button></p>}
      <div className="sp-gdet__nums"><div><span>{t('sp.flow.allow')}</span><b className="ok">{num(f.allow)}</b></div><div><span>{t('sp.flow.deny')}</span><b className={f.deny ? 'danger' : ''}>{num(f.deny)}</b></div><div><span>{t('sp.flow.monitor')}</span><b className={f.monitor ? 'warn' : ''}>{num(f.monitor)}</b></div></div>
      <h4>{t('sp.guard.samples')}</h4>
      {(smp.data?.samples ?? []).length === 0 ? <p className="sp-dim">{t('sp.guard.no_samples')}</p> : <ul className="sp-samples">{smp.data!.samples.map((s, i) => <li key={i}><span className="mono">{hhmmss(s.ts)}</span> {s.topic} <span className="sp-dim">{s.reason}</span></li>)}</ul>}
    </div>
  )
}

/** Метро: матрицата е табло с прелези — отворено, преброява се, затворено; клик отваря правилото. */
function PolicyMatrix({ flows, pol, bn, me, refresh }: { flows: Flow[]; pol: ZPolicy | undefined; bn: Record<string, string>; me: PageProps['me']; refresh: () => void }) {
  const [pick, setPick] = useState<[string, string] | null>(null)
  const cnt = (s: string, d: string) => flows.filter((f) => (s === 'bridge:*' ? f.src.startsWith('bridge:') : f.src === s) && (d === 'bridge:*' ? f.dst.startsWith('bridge:') : f.dst === d)).reduce((a, f) => a + f.total, 0)
  if (!pol) return <Empty>{t('sp.time.loading')}</Empty>
  return (
    <><div className="sp-scroll"><table className="sp-table sp-pm">
      <thead><tr><th>{t('sp.zones.from_to')}<HelpQ text={t('h.zones.matrix_sp')} /></th>{DST.map((d) => <th key={d}>{ZN(d, bn)}</th>)}</tr></thead>
      <tbody>{SRC.map((s) => (
        <tr key={s}><th scope="row">{ZN(s, bn)}</th>{DST.map((d) => {
          const c = cellOf(pol, s, d), n = cnt(s, d)
          return <td key={d} className={`sp-pm__c sp-pm__c--${c?.action ?? 'none'}`}>{s === d ? '—' : <button type="button" className="sp-btn sp-btn--sm" aria-pressed={pick?.[0] === s && pick[1] === d} onClick={() => setPick([s, d])}>{c?.action === 'deny' ? '✋' : c?.action === 'monitor' ? '◔' : '✓'} {t(c ? `nt.zn.a.${c.action}` : 'nt.zn.a.none')}{n > 0 && <small> · {num(n)}</small>}</button>}</td>
        })}</tr>))}</tbody>
    </table></div>{pick && <RuleEditor p={pol} src={pick[0]} dst={pick[1]} name={(z) => ZN(z, bn)} canEdit={can(me.perms, 'zones', 'configure')} refresh={refresh} onClose={() => setPick(null)} />}</>)
}

export function SpZones({ me }: PageProps) {
  useLang()
  const net = useNetCtx()
  const zones = useLive<{ zones: ZoneRow[] }>('/v1/zones', { interval: 20_000 })
  const pol = useLive<ZPolicy>('/v1/zones/policy', { interval: 0 })
  const [sel, setSel] = useState<string | null>(null)
  const bn = Object.fromEntries(net.bridges.filter((b) => !b.direct).map((b) => [b.key, b.name]))
  const flows = net.flows.map((f) => ({ ...f, policy: f.policy ?? pol.data?.cells.find((c) => (c.src_zone === f.src || (c.src_zone === 'bridge:*' && f.src.startsWith('bridge:'))) && c.dst_zone === f.dst)?.action ?? null }))
  const selFlow = flows.find((f) => `${f.src}>${f.dst}` === sel)
  const tot = flows.reduce((a, f) => ({ a: a.a + f.allow, d: a.d + f.deny, m: a.m + f.monitor }), { a: 0, d: 0, m: 0 })
  // числата горе са преки пътища: клик → най-големият поток от този вид (отваря се с подробности и смяна на политиката)
  const pickTop = (k: 'allow' | 'deny' | 'monitor') => { const top = [...flows].sort((a, b) => b[k] - a[k])[0]; if (top && top[k] > 0) setSel(`${top.src}>${top.dst}`) }
  const own = net.gateways.filter((g) => g.zone === 'own').length, ext = net.gateways.filter((g) => g.zone === 'external').length, unk = net.gateways.filter((g) => g.zone === 'unknown').length
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp.zones.kicker')} title={t('nav.zones')} sub={t('sp.zones.sub')} />
      <div className="sp-kpis sp-kpis--4">
        <Kpi label={t('sp.flow.allow')} value={num(tot.a)} color="var(--status-success)" hint={t('sp.zones.top_h')} onClick={() => pickTop('allow')} />
        <Kpi label={t('sp.flow.deny')} value={num(tot.d)} color="var(--status-danger)" hint={t('sp.zones.deny_h')} onClick={() => pickTop('deny')} />
        <Kpi label={t('sp.flow.monitor')} value={num(tot.m)} color="var(--status-warning)" hint={t('sp.zones.mon_h')} onClick={() => pickTop('monitor')} />
        <Kpi label={t('sp.zones.districts')} value={`${own} · ${ext} · ${unk}`} color="var(--cat-3)" note={t('sp.zones.districts_n')} hint={t('h.zones.districts')} to="/gateways" />
      </div>
      <SpPanel id="model" title={t('mv.title')} sub={t('mv.sub')} hint={t('mv.hint')}><ModelView /></SpPanel>
      <TimeSlot />
      <SpPanel title={t('sp.zones.title')} sub={net.live ? t('sp2.zones.sub_live') : t('sp.zones.sub_past', { t: net.hourLabel })} hint={t('sp.zones.hint')}>
        {flows.length === 0 && !zones.data ? <Empty>{t('sp.time.loading')}</Empty> : (
          <VizSwitch id="sp-zones" defaultView="map" views={[
            { id: 'map', label: t('sp.viz.zmap'), render: () => <><ZoneMap flows={flows} zones={zones.data?.zones ?? []} bn={bn} sel={sel} onSel={setSel} />{selFlow && <FlowDetail f={selFlow} bn={bn} me={me} refresh={() => void pol.refresh()} />}</> },
            { id: 'matrix', label: t('sp.viz.policy'), render: () => <PolicyMatrix flows={flows} pol={pol.data} bn={bn} me={me} refresh={() => void pol.refresh()} /> },
            { id: 'list', label: t('sp.viz.list'), render: () => (
              <div className="sp-scroll"><table className="sp-table"><thead><tr><th>{t('sp.zones.from_to')}</th><th className="r">{t('sp.flow.allow')}<HelpQ text={t('h.zones.allow')} /></th><th className="r">{t('sp.flow.deny')}<HelpQ text={t('h.zones.deny')} /></th><th className="r">{t('sp.flow.monitor')}<HelpQ text={t('h.zones.monitor')} /></th><th>{t('sp.zones.policy')}<HelpQ text={t('h.zones.policy')} /></th></tr></thead>
                <tbody>{flows.map((f) => <tr key={`${f.src}>${f.dst}`} onClick={() => setSel(`${f.src}>${f.dst}`)} className={sel === `${f.src}>${f.dst}` ? 'on' : ''}><td><b>{ZN(f.src, bn)}</b> → {ZN(f.dst, bn)}</td><td className="r">{num(f.allow)}</td><td className={`r${f.deny ? ' danger' : ''}`}>{num(f.deny)}</td><td className="r">{num(f.monitor)}</td><td>{f.policy ? t(`sp.act.${f.policy}`) : t('sp.act.default')}</td></tr>)}</tbody></table>
                {selFlow && <FlowDetail f={selFlow} bn={bn} me={me} refresh={() => void pol.refresh()} />}</div>) },
          ]} />
        )}
      </SpPanel>
      <SpPanel title={<>{t('sp.zones.members_title')}<HelpQ text={t('h.zones.members_sp')} /></>} sub={t('sp.zones.members_sub')}>
        <div className="sp-chips">{net.gateways.filter((g) => g.zone !== 'external').slice(0, 24).map((g) => <EntityChip key={g.id} kind="gateway" id={g.id} name={g.name} own={g.zone === 'own'} />)}{!net.gateways.some((g) => g.zone !== 'external') && <span className="sp-dim"><Glyph id="external" /> {t('sp.zones.all_ext')}</span>}</div>
      </SpPanel>
    </div>
  )
}
