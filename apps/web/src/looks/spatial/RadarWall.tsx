/* Режим „стена“ за голям екран: радарът на цял екран, големи числа, времевата лента отдолу. Esc затваря. */
import { useEffect, useState } from 'react'
import { useAttention } from './attention'
import { hhmm } from './kit'
import { t, useLang } from '../../i18n'
import type { NetModel } from './data'
import { num, pct } from './kit'
import Radar from './Radar'
import TimeBar from './TimeBar'
import { setAt, setPlaying, toggleRadar, useSpatial } from './store'

export default function RadarWall({ net }: { net: NetModel }) {
  useLang()
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') toggleRadar(false) }
    window.addEventListener('keydown', k)
    document.body.style.overflow = 'hidden'
    return () => { window.removeEventListener('keydown', k); document.body.style.overflow = '' }
  }, [])
  const sp = useSpatial()
  const [auto, setAuto] = useState(true)
  const [clock, setClock] = useState(Date.now())
  const { cards } = useAttention(net)
  // витрина: денонощието се превърта само, после 6 с „сега“ и пак отначало
  useEffect(() => {
    if (!auto) return
    if (sp.playing) return
    const id = setTimeout(() => setPlaying(true), sp.at == null ? 6000 : 1500)
    return () => clearTimeout(id)
  }, [auto, sp.playing, sp.at])
  useEffect(() => () => { setPlaying(false); setAt(null) }, [])
  useEffect(() => { const id = setInterval(() => setClock(Date.now()), 1000); return () => clearInterval(id) }, [])
  const tt = net.totals
  const vh = typeof window !== 'undefined' ? window.innerHeight : 900
  return (
    <div className="sp-wall" role="dialog" aria-modal="true" aria-label={t('sp.wall.title')}>
      <header>
        <h2>{t('sp.wall.title')} <small>{net.live ? t('sp2.time.live_read') : net.hourLabel}</small></h2>
        <span className="sp-wall__clock">{hhmm(net.at ?? clock)}{net.at != null && <small> – {hhmm(net.at + 3600e3)}</small>}</span>
        <button type="button" className={`sp-btn${auto ? ' on' : ''}`} aria-pressed={auto} onClick={() => { setAuto(!auto); if (auto) { setPlaying(false); setAt(null) } }}>⟳ {t('sp2.wall.auto')}</button>
        <button type="button" className="sp-btn" onClick={() => toggleRadar(false)}>✕ {t('sp.wall.close')} <kbd>Esc</kbd></button>
      </header>
      {cards[0] && <div className={`sp-wall__news sp-wall__news--${cards[0].tone}`}><b>{cards[0].icon} {t('sp2.lead.kicker')}:</b> {cards[0].title}{cards.length > 1 && <em> · +{cards.length - 1} {t('sp2.wait_n')}</em>}</div>}
      <div className="sp-wall__main">
        <div className="sp-wall__stats">
          <div><span>{t('sp.kpi.gateways')}</span><b>{tt.active}<small>/{tt.gateways}</small></b></div>
          <div><span>{t('sp.kpi.ears')}</span><b>{num(tt.ears)}</b></div>
          <div><span>{t('sp.kpi.blocked')}</span><b className="danger">{num(tt.blocked)}</b><small>{pct(tt.received ? tt.blocked / tt.received : 0)}</small></div>
          <div><span>{t('sp.kpi.interchange')}</span><b>{tt.interchange}</b></div>
          <div><span>{t('sp.kpi.anoms')}</span><b className={tt.anomalies ? 'danger' : ''}>{tt.anomalies}</b></div>
        </div>
        <div className="sp-wall__radar"><Radar net={net} size={Math.min(vh - 250, 980)} big /></div>
      </div>
      <TimeBar net={net} compact />
    </div>
  )
}
