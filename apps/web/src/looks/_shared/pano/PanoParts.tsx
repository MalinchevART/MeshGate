/* Части на панорамата: „Машина на времето“ (лента по часове + плъзгач + пускане) и досие на импулс
 * (път, коя защита го спира, „уши“ — кой още го е чул). Само токени; текст ≥15 px. */
import { useEffect } from 'react'
import { EntityChip, Glyph, Tip } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { GuardsData, MGateway } from './data'
import type { Dos } from './Panorama'

const guardName = (id: string) => t(`noc.g.${id}`)
import { clock, num, short, typeLabel } from './util'
import { dayHhmm } from '../fmt'

export function TimeMachine({ series, at, setAt, playing, setPlaying, liveN, hours }: { liveN?: number; hours: number; series: { t: number; packets: number; blocked: number }[]; at: number | null; setAt: (v: number | null) => void; playing: boolean; setPlaying: (v: boolean) => void }) {
  useLang()
  const n = series.length
  useEffect(() => {
    if (!playing || !n) return
    const id = setInterval(() => setAt(((at ?? -1) + 1) >= n - 1 ? null : (at ?? -1) + 1), 1100)
    return () => clearInterval(id)
  }, [playing, at, n, setAt])
  useEffect(() => { if (playing && at == null && n) setAt(0) }, [playing]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (playing && at == null && !(n === 0)) { /* стигнахме „сега“ */ } }, [at]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!n) return <div className="pn-tm pn-gl"><span className="pn-dim">{t('pano.loading')}</span></div>
  const cur = at ?? n - 1, mx = Math.max(1, ...series.map((s) => s.packets)), s = series[cur]
  const step = (d: number) => { setPlaying(false); const v = cur + d; setAt(v >= n - 1 ? null : Math.max(0, v)) }
  return (
    <div className={`pn-tm pn-gl${at == null ? '' : ' past'}`}>
      <div className="pn-tm__top">
        <Tip text={t('pano.tm.tip')}><strong tabIndex={0}>⏱ {t('pano.tm.title')}</strong></Tip>
        <button type="button" className="pn-btn pn-btn--sm" onClick={() => step(-1)} disabled={cur <= 0}>◀ {t('pano.tm.back')}</button>
        <button type="button" className={`pn-btn pn-btn--sm${playing ? ' pn-btn--accent' : ''}`} aria-pressed={playing} onClick={() => setPlaying(!playing)}>{playing ? `❚❚ ${t('pano.tm.pause')}` : `▶ ${t('pano.tm.play')}`}</button>
        <button type="button" className="pn-btn pn-btn--sm" onClick={() => step(1)} disabled={at == null}>{t('pano.tm.fwd')} ▶</button>
        <button type="button" className={`pn-btn pn-btn--sm${at == null ? ' pn-btn--accent' : ''}`} onClick={() => { setPlaying(false); setAt(null) }}>● {t('pano.tm.now')}</button>
        <Tip text={t('pano.h.tm_read')}><span className="pn-tm__read" tabIndex={0}><b>{at == null ? t('pano.tm.live') : dayHhmm(s.t)}</b> · {at == null && liveN != null ? t('pano.tm.live_n', { n: num(liveN), h: hours }) : <>{num(s.packets)} {t('pano.packets')}{s.blocked ? <> · <span className="danger">{num(s.blocked)} {t('pano.blocked')}</span></> : null}</>}</span></Tip>
      </div>
      <div className="pn-tm__bars" style={{ ['--n' as any]: n }}>
        {series.map((x, i) => (
          <Tip key={x.t} content={<><b>{dayHhmm(x.t)}</b><div>{num(x.packets)} {t('pano.packets')}</div><div>{num(x.blocked)} {t('pano.blocked')}</div></>}>
            <button type="button" className={`pn-tm__b${i === cur ? ' on' : ''}`} aria-label={`${clock(x.t)} ${num(x.packets)}`} onClick={() => { setPlaying(false); setAt(i >= n - 1 ? null : i) }}>
              <u style={{ height: `${Math.max(4, (x.packets / mx) * 100)}%` }}><i style={{ height: `${x.packets + x.blocked ? Math.min(100, (x.blocked / (x.packets + x.blocked)) * 100) : 0}%` }} /></u>
              <em>{i % 6 === 0 || i === n - 1 ? (i === n - 1 ? t('pano.tm.now_s') : String(new Date(x.t).getHours()).padStart(2, '0')) : ''}</em>
            </button>
          </Tip>))}
      </div>
      <input className="pn-tm__range" type="range" min={0} max={n - 1} step={1} value={cur} aria-label={t('pano.tm.title')} onChange={(e) => { const v = +e.target.value; setPlaying(false); setAt(v >= n - 1 ? null : v) }} />
    </div>
  )
}

type Heard = { heard_by: { node: string; name?: string | null; copies: number; first_ts: string }[] }
export function Dossier({ d, bridges, guards, gateways, onClose }: { d: NonNullable<Dos>; bridges: { id: string; name: string; health: string }[]; guards: Record<string, GuardsData | undefined>; gateways: MGateway[]; onClose: () => void }) {
  useLang()
  const { seg, kill, pkt, real } = d
  const br = bridges.find((b) => b.id === seg.br)
  const gw = gateways.find((g) => g.gateway_id === seg.gw)
  const gd = guards[seg.br]
  const stopper = [...(gd?.guards ?? [])].sort((a, b) => b.counters.m15.block - a.counters.m15.block)[0]
  const nGuards = gd?.guards.filter((g) => g.enabled && g.mode === 'enforce').length ?? 0
  const det = useLive<{ mesh?: { packet_id?: number } }>(pkt?.id ? `/v1/packets/${pkt.id}` : null)
  const pid = det.data?.mesh?.packet_id ?? null
  const heard = useLive<Heard>(pid != null ? `/v1/packets/${pid}/heard` : null)
  const ears = heard.data?.heard_by ?? []
  const t0 = ears[0] ? new Date(ears[0].first_ts).getTime() : 0
  return (
    <div className="pn-dos">
      <div className="pn-pano__ph"><strong>{t('pano.dos.title')}</strong><button type="button" className="pn-x" onClick={onClose} aria-label={t('ui.close')}>×</button></div>
      <p className={`pn-dos__v ${kill ? 'danger' : 'ok'}`}>{kill ? <><Glyph id="guard_on" /> {t('pano.dos.stopped')}</> : <>✓ {t('pano.dos.passed', { n: nGuards })}</>}</p>
      <h4>{t('pano.dos.path')}</h4>
      <ol className="pn-dos__path">
        <li>{gw ? <EntityChip kind="gateway" id={gw.gateway_id} name={gw.name} /> : <span className="pn-dim">{t('pano.dos.agg')}</span>}</li>
        <li>{br ? <EntityChip kind="bridge" id={br.id} name={br.name} /> : <span className="pn-dim">{t('pano.direct')}</span>}{kill && <b className="danger"> ✕</b>}</li>
        <li className={kill ? 'dead' : ''}>MeshGate</li>
      </ol>
      {kill && stopper && <p><Glyph id="guard_on" /> <strong>{guardName(stopper.guard)}</strong> · {num(stopper.counters.m15.block)} / 15 {t('pano.min')}<br /><span className="pn-dim">{t('pano.without')}: {t(`noc.g.${stopper.guard}.without`)}</span></p>}
      <h4>{t('pano.dos.ears')}</h4>
      {pkt ? (
        <>
          <p className="pn-dim">{real ? t('pano.dos.real') : t('pano.dos.last')} · {typeLabel(pkt.packet_type ?? '')} · {pkt.topic ? String(pkt.topic).split('/').slice(-1)[0] : ''}</p>
          {!ears.length ? <p className="pn-dim">{pid == null ? t('pano.no_pid') : t('pano.no_ears')}</p> : (
            <ol className="pn-tl">{ears.slice(0, 6).map((h, i) => <li key={h.node}><span className="pn-dim">#{i + 1}</span><EntityChip kind="gateway" id={h.node} name={h.name ?? undefined} /><span className="pn-dim">{i === 0 ? t('pano.dos.first') : `+${Math.max(0, new Date(h.first_ts).getTime() - t0)} ms`} ×{h.copies}</span></li>)}</ol>)}
        </>
      ) : <p className="pn-dim">{t('pano.dos.nopkt')}</p>}
      <div className="pn-btns">
        {br && <button type="button" className="pn-btn pn-btn--accent" onClick={() => navigate(`/bridges/${br.id}`)}>{t('pano.open_bridge')} →</button>}
        {pkt?.id && <button type="button" className="pn-btn" onClick={() => navigate(`/packets?${new URLSearchParams({ ...(gw ? { node: gw.gateway_id } : {}), ...(pkt.packet_type ? { type: String(pkt.packet_type) } : {}) })}`)}>{t('nav.packets')} →</button>}
      </div>
      <p className="pn-dim pn-dos__note">{t('pano.dos.note')}</p>
    </div>
  )
}
void short
