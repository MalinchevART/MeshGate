/* №20: защита „sample“ на моста — плъзгач „1 от N“ за позиции и телеметрия на чужди нодове
 * (собствените минават цели) + жив брояч „спестени“. Ползва същия PATCH като останалите защити. */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import './panels.css'

type G = { guard: string; enabled: boolean; mode: 'enforce' | 'monitor'; params: { n?: number }
  counters: { m1: W; m15: W; h24: W } }
type W = { pass: number; block: number; would_block: number }
const saved = (w: W) => w.block + w.would_block

export default function SampleSlider({ bridgeId, canOperate }: { bridgeId: string; canOperate: boolean }) {
  useLang()
  const q = useLive<{ guards: G[] }>(`/v1/bridges/${encodeURIComponent(bridgeId)}/guards`, { interval: 3000 })
  const g = q.data?.guards.find((x) => x.guard === 'sample')
  const [n, setN] = useState(4)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { if (g?.params.n) setN(g.params.n) }, [g?.params.n])
  if (!g) return null
  const patch = async (body: object) => {
    setErr(null)
    try { await api(`/v1/bridges/${encodeURIComponent(bridgeId)}/guards/sample`, { method: 'PATCH', body: JSON.stringify(body) }); void q.refresh() } catch (e: any) { setErr(e.message) }
  }
  const on = g.enabled && g.mode === 'enforce'
  const c = g.counters
  const share = n <= 1 ? 0 : Math.round(((n - 1) / n) * 100)
  return (
    <div className="mgp" role="group" aria-label={t('sample.title')}>
      <h3>{t('sample.title')}</h3>
      <p className="mgp__hint">{t('sample.what')}</p>
      <div className="mgp__row">
        <label>{t('sample.one_of', { n })}
          <input type="range" min={1} max={20} value={n} disabled={!canOperate} aria-valuetext={t('sample.one_of', { n })}
            onChange={(e) => setN(Number(e.target.value))} onMouseUp={() => void patch({ params: { n } })} onTouchEnd={() => void patch({ params: { n } })}
            onKeyUp={() => void patch({ params: { n } })} style={{ width: 'min(420px, 60vw)', display: 'block' }} />
        </label>
        <b>{n <= 1 ? t('sample.all') : t('sample.share', { p: share })}</b>
      </div>
      <div className="mgp__row">
        <b>{!g.enabled ? t('sample.off') : on ? t('sample.enforce') : t('sample.monitor')}</b>
        {canOperate && <>
          <button type="button" className="mgp__btn" onClick={() => void patch({ enabled: true, mode: 'enforce' })} disabled={on}>{t('sample.do_enforce')}</button>
          <button type="button" className="mgp__btn" onClick={() => void patch({ enabled: true, mode: 'monitor' })} disabled={g.enabled && g.mode === 'monitor'}>{t('sample.do_monitor')}</button>
          <button type="button" className="mgp__btn" onClick={() => void patch({ enabled: false })} disabled={!g.enabled}>{t('sample.do_off')}</button></>}
      </div>
      <div className="mgp__stats" aria-live="polite">
        <div className="mgp__stat"><b>{saved(c.m1)}</b><span>{on ? t('sample.saved_1m') : t('sample.would_1m')}</span></div>
        <div className="mgp__stat"><b>{saved(c.m15)}</b><span>{on ? t('sample.saved_15m') : t('sample.would_15m')}</span></div>
        <div className="mgp__stat"><b>{saved(c.h24)}</b><span>{on ? t('sample.saved_24h') : t('sample.would_24h')}</span></div>
      </div>
      {err && <p className="mgp__bad">{err}</p>}
    </div>
  )
}
