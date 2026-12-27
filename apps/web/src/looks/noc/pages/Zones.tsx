/* Зони: Sankey на потоците · матрица на политиките (клик сменя действието) · таблица; плочки на зоните с вход/изход. */
import { useEffect, useState } from 'react'
import { useRoute } from '../../../core/router'
import { VizSwitch } from '../../../components/kit'
import { can } from '../../../core/perms'
import { entityColor } from '../../../core/colors'
import { useLive } from '../../../core/live'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Card, HoursBadge, PageTitle } from '../kit'
import Sankey from '../Sankey'
import { useFlows } from '../data'
import { hoursFor, nocSetFocus, nocToggleFocus, useNoc } from '../store'
import { num, short } from '../viz'
import { ModelView } from '../../_shared/model/ModelView'
import { HelpQ } from '../../_shared/help'
import { DST, RuleEditor, SRC, actColor, cellOf } from '../../_shared/net/Zones'
import type { ZPolicy } from '../../_shared/net/Zones'
import { whenText } from '../../../components/WhenSelect'
import '../net.css'

type W = { allow: number; deny: number; monitor: number }
type Zone = { zone: string; label: string; kind: string; out: { m1: W; m15: W; h24: W }; in: { m1: W; m15: W; h24: W }; members: number }
const sum = (w: W) => w.allow + w.deny + w.monitor
let bridgeNames: Record<string, string> = {}
const zl = (z: string) => { if (z === 'bridge:*') return t('sp.zones.any_bridge'); if (z.startsWith('bridge:')) return bridgeNames[z.slice(7)] ? `${t('noc.bridge')} ${bridgeNames[z.slice(7)]}` : t('spm.gone'); const k = `noc.zone.${z}`; const v = t(k); return v === k ? z : v }

/** Матрицата с думи: какво става между две области; празната клетка също се натиска. */
function WordMatrix({ p, pick, onPick }: { p: ZPolicy; pick: [string, string] | null; onPick: (x: [string, string]) => void }) {
  return (
    <div className="zw"><table><thead><tr><th>{t('noc.zones.from_to')}</th>{DST.map((d) => <th key={d}>{zl(d)}</th>)}</tr></thead>
      <tbody>{SRC.map((s) => <tr key={s}><th scope="row">{zl(s)}</th>{DST.map((d) => { if (s === d) return <td key={d}><span className="none" /></td>; const c = cellOf(p, s, d), ch = c?.params?.allow_channels ?? []; return (
        <td key={d}><button type="button" className={pick && pick[0] === s && pick[1] === d ? 'on' : ''} style={{ ['--c' as any]: actColor(c?.action) }} onClick={() => onPick([s, d])}><b>{c ? t(`nt.zn.a.${c.action}`) : t('nt.zn.a.none')}</b><small>{c ? [ch.length && c.action !== 'allow' ? t('nt.zn.but_n', { n: ch.length }) : '', c.active ? `🕒 ${whenText(c.active)}` : '', c.is_default ? t('noc.zones.default') : t('nt.zn.mine')].filter(Boolean).join(' · ') : t('nt.zn.norule')}</small></button></td>) })}</tr>)}</tbody></table></div>)
}

export default function NocZones({ me }: PageProps) {
  useLang()
  const s = useNoc()
  const zs = useLive<{ zones: Zone[] }>('/v1/zones', { interval: 8000 })
  const pol = useLive<ZPolicy>('/v1/zones/policy', { interval: 15_000 })
  const fl = useFlows(hoursFor(s))
  const ok = can(me.perms, 'zones', 'configure')
  const [pick, setPick] = useState<[string, string] | null>(null)
  const zq = useRoute().query.get('zone')   // /zones?zone=<зона> (чип на зона) → фокус на нея във всички панели
  useEffect(() => { if (zq) nocSetFocus({ zone: zq }) }, [zq])
  const brs = useLive<{ id: string; name: string }[]>('/v1/bridges', { interval: 15_000 })
  bridgeNames = Object.fromEntries((brs.data ?? []).map((b) => [b.id, b.name]))
  const zones = zs.data?.zones ?? []
  const P = pol.data
  return (
    <div className="noc-col">
      <PageTitle title={t('noc.zones.title')} sub={t('noc.zones.page_sub')} actions={<HoursBadge />} />
      <div className="nt-row">{zones.filter((z) => z.members > 0 || sum(z.out.h24) + sum(z.in.h24) > 0).map((z) => <button key={z.zone} type="button" className={`nt-btn${s.focus.zone === z.zone ? ' on' : ''}`} style={{ borderLeft: `6px solid ${entityColor('zone', z.zone)}` }} onClick={() => nocToggleFocus('zone', z.zone)}>{zl(z.zone)} · <b>{z.members}</b> <span className="nt-dim">↗ {short(sum(z.out.h24))} ↙ {short(sum(z.in.h24))}{z.out.h24.deny + z.in.h24.deny > 0 ? ` ✕${short(z.out.h24.deny + z.in.h24.deny)}` : ''}</span></button>)}</div>
      <Card id="model" title={t('mv.title')} sub={t('mv.sub')} hint={t('mv.hint')}><ModelView /></Card>
      <Card title={t('nt.zn.title')} sub={t('nt.zn.sub')} hint={t('nt.zn.h')}>{P ? <><WordMatrix p={P} pick={pick} onPick={setPick} />{pick && <RuleEditor p={P} src={pick[0]} dst={pick[1]} name={zl} canEdit={ok} refresh={() => void pol.refresh()} onClose={() => setPick(null)} />}</> : <div className="noc-empty">{t('noc.loading')}</div>}</Card>
      <Card title={t('noc.zones.flows')} sub={t('noc.zones.sub')} hint={t('noc.zones.hint')}>
        <p className="nt-dim">{t('nt.zn.core')}</p>
        <VizSwitch id="noc-zones" views={[
          { id: 'sankey', label: t('noc.viz.sankey'), render: () => <Sankey height={440} limit={18} /> },
          { id: 'table', label: t('noc.viz.table'), render: () => (
            <div className="noc-scroll"><table className="noc-table"><thead><tr><th>{t('noc.zones.src')}</th><th>{t('noc.zones.dst')}</th><th className="r">{t('noc.zone.allow')}<HelpQ text={t('h.zones.allow')} /></th><th className="r">{t('noc.zone.deny')}<HelpQ text={t('h.zones.deny')} /></th><th className="r">{t('noc.zone.monitor')}<HelpQ text={t('h.zones.monitor')} /></th></tr></thead>
              <tbody>{(fl.data?.flows ?? []).sort((a, b) => b.total - a.total).map((f, i) => <tr key={i}><td>{f.src_label}</td><td>{f.dst_label}</td><td className="r ok">{num(f.allow)}</td><td className="r danger">{num(f.deny)}</td><td className="r warn">{num(f.monitor)}</td></tr>)}</tbody></table></div>) },
        ]} />
      </Card>
    </div>
  )
}
