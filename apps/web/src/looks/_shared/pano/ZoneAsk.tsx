/* Е1ж — смяна на зоната на доверие от Панорамата (влачене на гейт върху лентата „Зони на доверие“).
 * Нарочно е ярко и с две стъпки (отметка „Разбирам“ + бутон), за да не се смени зона без нужда.
 * Записът е същият като в Точки → точка → „Ниво на доверие“: PATCH /v1/endpoints/{id} {trust_level}; право zones → configure. */
import { useEffect, useRef, useState } from 'react'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { t, useLang } from '../../../i18n'

export type Band = 'in' | 'dmz' | 'out'
export const BAND_LEVELS: Record<Band, number[]> = { in: [1, 2, 3], dmz: [4], out: [5, 6, 7] }
export const bandOf = (lv: number): Band => (lv <= 3 ? 'in' : lv === 4 ? 'dmz' : 'out')
const lvColor = (lv: number) => ['var(--text-primary)', 'var(--status-success)', 'var(--status-success)', 'var(--status-info)',
  'var(--status-warning)', 'var(--status-danger)', 'var(--status-danger)', 'var(--status-danger)'][lv] ?? 'var(--text-muted)'

type Ep = { id: string; kind: string; ref_id: string; trust_level: number; trust_default: number; account: string }

export function ZoneAsk({ gw, name, band, onClose }: { gw: string; name: string; band: Band; onClose: () => void }) {
  useLang()
  const toast = useToast()
  const [ep, setEp] = useState<Ep | null | undefined>(undefined)
  const [lv, setLv] = useState<number | null>(null)
  const [ok, setOk] = useState(false)
  const [busy, setBusy] = useState(false)
  const cancel = useRef<HTMLButtonElement | null>(null)
  useEffect(() => {
    let live = true
    api<{ endpoints: Ep[] }>('/v1/endpoints').then((d) => {
      if (!live) return
      const e = d.endpoints.find((x) => x.kind === 'gateway' && x.ref_id === gw) ?? null
      setEp(e)
      if (e) {
        const opts = BAND_LEVELS[band]
        // предложение: най-близкото ниво от новата зона до сегашното
        setLv(opts.reduce((a, b) => (Math.abs(b - e.trust_level) < Math.abs(a - e.trust_level) ? b : a), opts[0]))
      }
    }).catch(() => live && setEp(null))
    cancel.current?.focus()
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', esc)
    return () => { live = false; window.removeEventListener('keydown', esc) }
  }, [gw, band]) // eslint-disable-line react-hooks/exhaustive-deps
  const save = async () => {
    if (!ep || lv == null || !ok) return
    setBusy(true)
    try {
      await api(`/v1/endpoints/${encodeURIComponent(ep.id)}`, { method: 'PATCH', body: JSON.stringify({ trust_level: lv }) })
      toast.push('success', t('pano.za.saved', { n: name, l: `${lv} · ${t(`pt.lv.${lv}`)}` }))
      onClose()
    } catch (err: any) { toast.push('danger', err?.message ?? String(err)) } finally { setBusy(false) }
  }
  const same = ep && lv === ep.trust_level
  return (
    <div className="pn-za" role="dialog" aria-modal="true" aria-labelledby="pn-za-t" onPointerDown={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}>
      <div className="pn-za__box">
        <h3 id="pn-za-t">⚠ {t('pano.za.title')}</h3>
        {ep === undefined ? <p>{t('noc.loading')}</p> : ep === null ? <p>{t('pano.za.nopoint', { n: name })}</p> : (
          <>
            <p className="pn-za__big"><b>{name}</b>: <span style={{ color: lvColor(ep.trust_level) }}>{ep.trust_level} · {t(`pt.lv.${ep.trust_level}`)}</span> → <span style={{ color: lvColor(lv ?? 0) }}>{lv} · {lv != null ? t(`pt.lv.${lv}`) : ''}</span></p>
            {BAND_LEVELS[band].length > 1 && (
              <div className="pn-za__lv" role="radiogroup" aria-label={t('pano.za.pick')}>
                {BAND_LEVELS[band].map((x) => (
                  <button key={x} type="button" role="radio" aria-checked={lv === x} className={lv === x ? 'on' : ''} style={{ ['--lc' as any]: lvColor(x) }} onClick={() => { setLv(x); setOk(false) }}>
                    <b>{x}</b> {t(`pt.lv.${x}`)}{ep.trust_default === x ? ` · ${t('pt.trust.suggested')}` : ''}
                  </button>
                ))}
              </div>
            )}
            {same ? <p>{t('pano.za.same')}</p> : (
              <ul className="pn-za__why">
                <li>{t(lv != null && lv < ep.trust_level ? 'pt.prev.up' : 'pt.prev.down')}</li>
                <li>{t('pano.za.rules', { l: lv ?? '' })}</li>
                {lv != null && lv <= 3 && ep.account === 'common' && <li className="pn-za__warn">⚠ {t('pt.prev.no_account')}</li>}
              </ul>
            )}
            {!same && (
              <label className="pn-za__ok"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} /> {t('pano.za.confirm')}</label>
            )}
          </>
        )}
        <div className="pn-za__act">
          <button ref={cancel} type="button" className="pn-btn" onClick={onClose}>{t('dash.cancel')}</button>
          {ep && !same && <button type="button" className="pn-btn pn-za__go" onClick={save} disabled={!ok || busy}>{t('pano.za.save')}</button>}
        </div>
        {ep && !same && !ok && <p className="pn-za__hint">{t('pano.za.need_ok')}</p>}
      </div>
    </div>
  )
}
