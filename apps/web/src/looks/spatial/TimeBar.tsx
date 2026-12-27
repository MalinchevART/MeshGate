/* „Машина на времето“: час по час назад — лентата показва пакетите (стълбчета), спряното (вътрешен цвят) и аномалиите (⚡).
 * Избраният час превключва Таблото, метро картата, радара, зоните и гейтовете към състоянието от packet_obs / gw_bridge_1h. */
import { useEffect, useRef } from 'react'
import { motionFull } from '../../core/motion/ticker'
import { Glyph, Tip } from '../../components/kit'
import { t, useLang } from '../../i18n'
import { hhmm, num } from './kit'
import { setAt, setPlaying, stepAt, useSpatial } from './store'
import { useNetCtx } from './net'
import type { NetModel } from './data'
import { dayHhmm } from '../_shared/fmt'
import { markText, useOverlays } from '../../core/marks'

export default function TimeBar({ net, compact }: { net: NetModel; compact?: boolean }) {
  useLang()
  const sp = useSpatial()
  const ov = useOverlays()
  const ref = useRef<HTMLDivElement>(null)
  // Е1ж: Машина на времето — при смяна на часа графиките преливат (кратко избледняване и изостряне), не прескачат
  const prevH = useRef(net.hourIdx)
  useEffect(() => {
    if (prevH.current === net.hourIdx) return
    prevH.current = net.hourIdx
    if (motionFull()) document.querySelector('.sp-main')?.animate?.([{ opacity: 0.55, filter: 'blur(1.5px)' }, { opacity: 1, filter: 'none' }], { duration: 450, easing: 'ease-out' })
  }, [net.hourIdx])
  const n = net.hours.length
  if (!n) return <div className="sp-time sp-time--empty">{t('sp.time.loading')}</div>
  const mx = Math.max(1, ...net.series.map((s) => s.ears))
  const cur = net.live ? n - 1 : net.hourIdx
  // „сега“: спрените са от защитите на API-то (същото число като на таблото и в мостовете), а не сбор от часовите кофи
  const sel = net.live ? net.series.reduce((a, s) => ({ ...a, ears: a.ears + s.ears, blocked: net.totals.blocked, anomalies: Math.max(a.anomalies, s.anomalies) }), { t: 0, ears: 0, blocked: 0, anomalies: 0, received: 0 }) : net.series[cur]
  return (
    <div className={`sp-time${net.live ? ' sp-time--live' : ' sp-time--past'}${compact ? ' sp-time--compact' : ''}`} ref={ref}>
      <div className="sp-time__top">
        <Tip content={<>{t('sp.time.tip')}</>}><span className="sp-time__title" tabIndex={0}><i className="sp-time__ico" aria-hidden="true" />{t('sp.time.title')}</span></Tip>
        <button type="button" className="sp-btn" onClick={() => stepAt(-1)} disabled={cur <= 0} aria-label={t('sp.time.prev')} title={t('sp.time.prev')}>◀ {t('sp.time.hour_back')}</button>
        <button type="button" className={`sp-btn sp-btn--play${sp.playing ? ' on' : ''}`} onClick={() => setPlaying(!sp.playing)} aria-pressed={sp.playing}>{sp.playing ? `❚❚ ${t('sp.time.pause')}` : `▶ ${t('sp.time.replay')}`}</button>
        <button type="button" className="sp-btn" onClick={() => stepAt(1)} disabled={net.live} aria-label={t('sp.time.next')} title={t('sp.time.next')}>{t('sp.time.hour_fwd')} ▶</button>
        <button type="button" className={`sp-btn sp-btn--now${net.live ? ' on' : ''}`} onClick={() => { setPlaying(false); setAt(null) }} aria-pressed={net.live}>● {t('sp.time.now')}</button>
        <span className="sp-time__read">
          {net.live ? <b>{t('sp2.time.live_read')}</b> : <><b>{net.hourLabel}</b> – {hhmm(net.at! + 3600e3)}</>}
          {sel && <span className="sp-dim"> · {num(sel.ears)} {t('sp.time.ears')}{sel.blocked ? ` · ${num(sel.blocked)} ${t('sp.time.blocked')}` : ''}{sel.anomalies ? ` · ${sel.anomalies} ⚡` : ''}</span>}
        </span>
      </div>
      <div className="sp-time__bars" role="group" aria-label={t('sp.time.title')} style={{ ['--n' as any]: n }}>
        {net.series.map((s, i) => {
          const on = !net.live && i === cur
          const h = Math.max(3, (s.ears / mx) * 100)
          const bh = s.ears ? Math.min(100, (s.blocked / Math.max(1, s.ears + s.blocked)) * 100) : 0
          const last = i === n - 1
          const chg = ov.marks.filter((m) => { const x = Date.parse(m.ts); return x >= s.t && x < s.t + 3600e3 })
          const gap = ov.gaps.some((g) => Date.parse(g.from) < s.t + 3600e3 && (g.to ? Date.parse(g.to) : Date.now()) > s.t)
          return (
            <Tip key={s.t} content={<><b>{dayHhmm(s.t)}</b><div>{num(s.ears)} {t('sp.time.ears')}</div><div>{num(s.blocked)} {t('sp.time.blocked')}</div>{chg.map((m) => <div key={m.id}>⚑ {markText(m)}</div>)}{gap && <div>▒ {t('gap.title')}</div>}{s.anomalies > 0 && <div>⚡ {s.anomalies} {t('sp.time.anoms')}</div>}<div className="kit-tip__detail">{t('sp.time.click')}</div></>}>
              <button type="button" className={`sp-time__bar${on ? ' on' : ''}${s.ears === 0 ? ' empty' : ''}${gap ? ' gap' : ''}`} onClick={() => { setPlaying(false); setAt(last ? null : s.t) }}
                aria-label={`${hhmm(s.t)} ${num(s.ears)}`} aria-pressed={on}>
                {s.anomalies > 0 && <span className="sp-time__pin" aria-hidden="true">⚡</span>}
                {chg.length > 0 && <span className="sp-time__pin sp-time__pin--chg" aria-hidden="true">⚑</span>}
                <span className="sp-time__col" style={{ height: `${h}%` }}><span className="sp-time__blk" style={{ height: `${bh}%` }} /></span>
                <span className="sp-time__tick">{i % (compact ? 4 : 3) === 0 || last ? (last ? t('sp.time.now_s') : new Date(s.t).getHours().toString().padStart(2, '0')) : ''}</span>
              </button>
            </Tip>
          )
        })}
      </div>
      <input className="sp-time__range" type="range" min={0} max={n - 1} step={1} value={cur} aria-label={t('sp.time.title')}
        onChange={(e) => { const v = +e.target.value; setPlaying(false); setAt(v >= n - 1 ? null : net.hours[v]) }} />
      {!net.live && <p className="sp-time__note"><Glyph id="info" /> {t('sp.time.past_note')}</p>}
    </div>
  )
}

/** Лентата в страниците: под главната картина, не над нея. */
export function TimeSlot() {
  const net = useNetCtx(), { radar } = useSpatial()
  return radar ? null : <TimeBar net={net} compact />
}
