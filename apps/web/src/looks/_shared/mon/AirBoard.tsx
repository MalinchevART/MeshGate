/* „Кой пречи“: едно изречение, отдолу сгънати групи; в тях един ред = едно устройство с всичките му причини от деветте проверки.
 * Подробностите при разгъване са същите редове като на страницата на възела (looks/_shared/air.tsx). */
import { useMemo } from 'react'
import { AIR_SHELVES, AIR_SRC, buildBoard } from '../../../core/airboard'
import { idsOf } from '../../../core/airboard'
import type { AirReason, AirShelf, AirSrc, AirSubject } from '../../../core/airboard'
import { flashTo } from '../../../core/flash'
import { CapturePanel, HopsPanel } from '../measure'
import { useLive } from '../../../core/live'
import { Link } from '../../../core/router'
import { inGroup } from '../../../core/mon'
import { fmtDateTime, hasKey, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { BeaconRow, ChoirRow, FingerRow, JamRow, KeyRow, OutRow, RoleRow, SpillRow, pc } from '../air'
import '../measure.css'
import { HelpQ } from '../help'
import { GroupPick, Who, nf, useGroup, useNetwork } from './common'
import type { MonUi } from './common'

export function useBoard() {
  // постоянен ред на хуковете: по една заявка на проверка
  const q = Object.fromEntries(AIR_SRC.map((k) => [k, useLive<any>(`/v1/measure/${k}${k === 'fingerprint' ? '?limit=1000' : ''}`, { interval: 300_000 })])) as Record<AirSrc, ReturnType<typeof useLive<any>>>
  const stamp = AIR_SRC.map((k) => q[k].updatedAt).join()
  const items = useMemo(() => Object.fromEntries(AIR_SRC.map((k) => [k, (q[k].data?.data ?? q[k].data)?.items ?? []])) as Record<AirSrc, any[]>, [stamp])
  const at = AIR_SRC.map((k) => (q[k].data?.data ?? q[k].data)?.computed_at).filter(Boolean).sort()
  return { board: useMemo(() => buildBoard(items), [items]), ready: AIR_SRC.every((k) => q[k].data || q[k].error), at: at[0] as string | undefined, error: AIR_SRC.map((k) => q[k].error).find(Boolean) }
}

export function Detail({ r }: { r: AirReason }) {
  const x = r.raw
  switch (r.src) {
    case 'roles': return <RoleRow r={x} />
    case 'keystone': return <KeyRow k={x} open0 />
    case 'fingerprint': return <FingerRow x={x} />
    case 'collisions': return <JamRow x={x} />
    case 'beacons': return <BeaconRow x={x} />
    case 'chorus': return <ChoirRow x={x} />
    case 'power': return <OutRow x={x} />
    case 'spill': return <SpillRow x={x} />
    case 'witnesses': return <article className="air-row air-row--neutral"><div className="air-who"><strong>{t('mo.air.src.witnesses')}</strong></div>
      <div className="air-nums">{(['hops', 'size', 'late'] as const).map((k) => <div key={k}><b className={x.why.includes(k) ? 'ms-bad' : ''}>{nf(x[k])}</b><small>{t(`air.w.${k}`)} · {pc(x[k] / x.shared)}</small></div>)}</div><div className="air-txt"><p>{t('air.w.do')}</p></div></article>
  }
}
export const say = (r: AirReason) => t(`mo.air.${r.key}`, r.v)
export const titleOf = (s: AirSubject) => (s.group === 'choir' ? t('mo.air.choir') : s.group === 'outage' ? t('mo.air.outage') : s.group === 'unknown' ? t('air.i.unknown') : s.group === 'one_of' ? t('mo.air.one_of', { l: s.title || '?' }) : s.title)

export default function AirBoard({ ui }: PageProps & { ui: MonUi }) {
  useLang()
  const { Panel, Head } = ui
  const { board, ready, at, error } = useBoard()
  const { net, by } = useNetwork()
  const G = useGroup()
  const keep = (s: AirSubject) => {
    if (G.g === 'all') return true
    return idsOf(s).some((id) => { const n = by.get(id); return !!n && inGroup(n, G.g, G.picked, by) })
  }
  const lists = Object.fromEntries(AIR_SHELVES.map((k) => [k, board[k].filter(keep)])) as Record<AirShelf, AirSubject[]>
  const lead: AirShelf[] = ['hurts', 'helps', 'key', 'jam', 'check', 'silent']
  const first = AIR_SHELVES.find((k) => k !== 'few' && lists[k].length)
  return (
    <>
      <Head title={t('nav.monitor_air')} sub={t('mo.air.sub')} />
      <Panel title={t('mo.air.title')} sub={at ? t('mo.air.at', { t: fmtDateTime(at) }) : undefined} hint={t('mo.air.h')}>
        <GroupPick {...G} net={net} />
        {error && <p className="mo-err">{String((error as any).message ?? error)}</p>}
        {!ready ? <p className="mo-dim">{t('ui.loading')}</p> : <>
          <p className="mo-lead">{lead.map((k) => <button key={k} type="button" className={`mo-lead__b mo-air--${k}`} disabled={!lists[k].length} onClick={() => { const d = document.getElementById(`air-${k}`) as HTMLDetailsElement | null; if (d) { d.open = true; flashTo(`air-${k}`) } }}><b>{lists[k].length}</b><span>{t(`mo.air.g_${k}`)}</span></button>)}</p>
          {AIR_SHELVES.map((k) => (
            <details key={k} id={`air-${k}`} className={`mo-shelf mo-air--${k}`} open={k === first ? true : undefined}>
              <summary><b>{t(`mo.air.g_${k}`)}</b> · {lists[k].length}<span className="mo-dim">{t(`mo.air.g_${k}_t`)}</span></summary>
              {!lists[k].length ? <p className="mo-dim">{t(`mo.air.g_${k}_0`)}</p> : lists[k].map((s) => (
                <details key={s.id} className="mo-air">
                  <summary>
                    {s.node ? <Who n={by.get(s.node)} id={s.node} gw={s.gw || !!by.get(s.node)?.g} link={false} /> : <strong>{titleOf(s)}</strong>}
                    <span>{say(s.reasons[0])}</span>
                    {s.also.length > 0 && <em>{t('mo.air.also')} {s.also.map((a) => t(`mo.air.g_${a}`).toLowerCase()).join(', ')}</em>}
                  </summary>
                  <div className="ms air">{s.reasons.map((r, i) => <div key={i}><h4>{t(`mo.air.src.${r.src}`)}{hasKey(`h.monitor-air.${r.src}`) && <HelpQ text={t(`h.monitor-air.${r.src}`)} />}</h4><Detail r={r} /></div>)}
                    {s.node && <div className="mo-btns"><Link to={`/${s.gw ? 'gateways' : 'nodes'}/${encodeURIComponent(s.node)}`} className="ui-btn">{t('mo.profile')} →</Link><Link to={`/map?node=${encodeURIComponent(s.node)}`} className="ui-btn">{t('nav.map')} →</Link></div>}</div>
                </details>))}
            </details>))}</>}
      </Panel>
      <Panel title={t('ms.hops.title')} sub={t('ms.hops.sub')}><HopsPanel /></Panel>
      <Panel title={t('ms.capture.title')} sub={t('ms.capture.sub')}><CapturePanel /></Panel>
    </>)
}
