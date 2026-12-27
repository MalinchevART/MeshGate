/* „Водеща новина“ (идея от swiss): най-тежкият сигнал → мост с проблем → „спокойно“. Огромно заглавие, обяснение, виновник и действие. */
import { FilterButton } from '../../components/FilterModal'
import { useLive } from '../../core/live'
import { navigate } from '../../core/router'
import type { Me } from '../../core/types'
import { t, useLang } from '../../i18n'
import { AttCard, Chip, useAttention } from './attention'
import type { Bridge } from './data'
import { sliceIdx, sum, usePulse } from './data'
import { span, useNoc } from './store'
import { ago, num, short } from './viz'

export default function Lead({ me }: { me: Me }) {
  useLang()
  const s = useNoc()
  const { cards, snooze } = useAttention()
  const p = usePulse()
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 8000 })
  const [ia, ib] = sliceIdx(p, span(s))
  const top = cards.find((c) => c.kind === 'anomaly' || c.kind === 'spike')
  const bad = (br.data ?? []).find((b) => b.enabled && b.health === 'down')
  const stopped = sum(p.blk, ia, ib)
  if (top) {
    const more = cards.length - 1
    return (
      <section className={`noc-lead noc-lead--${top.sev} mood-hit`} aria-live="polite">
        <div className="noc-lead__eye"><span className={`noc-att__sev ${top.sev}`}>▲</span> {t('noc.lead.eye')}{top.t0 != null && <> · {ago(top.t0)}</>}</div>
        <h2>{top.title}</h2>
        <p>{top.story}</p>
        <div className="noc-lead__act">
          {top.chip && <Chip c={top.chip} />}
          {top.filter && <FilterButton me={me} context={top.filter} label={`⛔ ${t('noc.filter')}`} />}
          {top.to && <button type="button" className="noc-act" onClick={() => navigate(top.to!)}>{top.toLabel} →</button>}
          <button type="button" className="noc-link" onClick={() => snooze(top.id)}>{t('noc.att.later')}</button>
          {more > 0 && <span className="noc-dim">{t('noc.lead.more', { n: more })}</span>}
        </div>
      </section>
    )
  }
  if (bad) {
    return (
      <section className="noc-lead noc-lead--danger"><div className="noc-lead__eye"><span className="danger">▲</span> {t('noc.lead.eye')}</div>
        <h2>{t('noc.lead.bridge_down', { b: bad.name })}</h2><p>{bad.last_error ?? t('noc.lead.bridge_down_story')}</p>
        <div className="noc-lead__act"><Chip c={{ kind: 'bridge', id: bad.id, name: bad.name }} /><button type="button" className="noc-act" onClick={() => navigate(`/bridges/${bad.id}`)}>{t('noc.open_bridge')} →</button></div></section>
    )
  }
  return (
    <section className="noc-lead noc-lead--ok" aria-live="polite">
      <div className="noc-lead__eye"><span className="ok">✓</span> {t('noc.lead.eye_ok')}</div>
      <h2>{t('noc.lead.calm')}</h2>
      <p>{t('noc.lead.calm_story', { n: short(stopped) })} <span className="noc-dim">({num(stopped)})</span></p>
    </section>
  )
}
export { AttCard }
