import { can } from '../core/perms'
import type { Rights } from '../core/perms'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { t, useLang } from '../i18n'
import { useConfirm } from '../looks/_shared/admin/common'

type Cred = { id: string; username: string; kind: string }
type Strict = {
  hours: number; last_heard: string | null
  hop0: { n: number; snr: { stats: { n: number; min: number; max: number; mean: number; p50: number } | null; histogram: { lo: number; hi: number; n: number }[] }; rssi: { stats: { n: number; min: number; max: number; mean: number; p50: number } | null; histogram: { lo: number; hi: number; n: number }[] } }
  hops: { distribution: { hops: number; n: number }[]; unknown: number }
  telemetry: { n: number; channel_utilization: { n: number; avg: number; max: number; last: number } | null; air_util_tx: { n: number; avg: number; max: number; last: number } | null }
  availability: { rhythm_s: number | null; threshold_s: number | null; availability_pct: number | null; silence_count?: number; silences: { from: string; to: string; seconds: number }[]; note?: string }
  broker_view: { own_heard: number; also_via_bridges: number; pct: number | null; by_bridge: { bridge: string; n: number }[] }
}

const fmt = (n: number) => n.toLocaleString('bg-BG')
const dur = (s: number) => (s >= 3600 ? t('gwm.dur.h', { n: (s / 3600).toFixed(1) }) : s >= 60 ? t('gwm.dur.min', { n: Math.round(s / 60) }) : t('gwm.dur.s', { n: s }))

/** Ф5: „Режим: собствен / външен“ на гейта + връзка към строгите анализи. */
export default function GatewayMode({ gw, trust, credentialId, notes, hours, me, onChanged }: {
  gw: string; trust: string; credentialId: string | null; notes: string | null; hours: number
  me: Rights; onChanged: () => void
}) {
  useLang()
  const { ask, dialog } = useConfirm()
  const own = trust === 'trusted'
  const admin = can(me.perms, 'gateways', 'configure')
  const [creds, setCreds] = useState<Cred[]>([])
  const [cred, setCred] = useState<string>(credentialId ?? '')
  const [note, setNote] = useState(notes ?? '')
  const [err, setErr] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [strict, setStrict] = useState<Strict | null>(null)
  const [showStrict, setShowStrict] = useState(false)

  useEffect(() => { setCred(credentialId ?? ''); setNote(notes ?? ''); setMsg(null); setErr(null); setStrict(null); setShowStrict(false) }, [gw, credentialId, notes])
  useEffect(() => {
    if (admin) api<Cred[]>('/v1/broker/credentials').then(setCreds).catch(() => setCreds([]))
  }, [admin])
  useEffect(() => {
    if (!showStrict || !own) return
    api<Strict>(`/v1/gateways/${encodeURIComponent(gw)}/strict?hours=${hours}`).then((d) => { setStrict(d); setErr(null) }).catch((e) => setErr(e.message))
  }, [showStrict, own, gw, hours])

  async function save(mode: 'own' | 'external') {
    setErr(null); setMsg(null)
    if (mode === 'own' && !(await ask(cred ? t('gwm.confirm_own_cred') : t('gwm.confirm_own_nocred')))) return
    try {
      const r = await api<{ acl: string[] }>(`/v1/gateways/${encodeURIComponent(gw)}/trust`, {
        method: 'POST', body: JSON.stringify({ mode, credential_id: mode === 'own' && cred ? cred : null, notes: note || null }),
      })
      setMsg(mode === 'own' ? (r.acl.length ? t('gwm.saved_own_acl', { n: r.acl.length }) : t('gwm.saved_own')) : t('gwm.saved_ext'))
      onChanged()
    } catch (e: any) { setErr(e.message) }
  }

  return (
    <div style={{ margin: '8px 0', padding: '8px 0', borderTop: '1px solid var(--border, #444)' }}>
      <p style={{ margin: '0 0 6px' }}>
        {t('gwm.mode')} <b className={own ? 'tag good' : 'tag'}>{own ? t('gwm.own') : t('gwm.ext')}</b>{' '}
        <span className="muted">— {own ? t('gwm.zone_own') : t('gwm.zone_ext')}</span>
      </p>
      {admin ? (
        <p style={{ margin: '0 0 6px' }}>
          <button className={own ? 'nav-btn' : 'nav-btn selected'} onClick={() => save('external')} title={t('gwm.btn_ext_tip')}>{t('gwm.btn_ext')}</button>{' '}
          <button className={own ? 'nav-btn selected' : 'nav-btn'} onClick={() => save('own')} title={t('gwm.btn_own_tip')}>{t('gwm.btn_own')}</button>{' '}
          {t('gwm.cred')}{' '}
          <select value={cred} onChange={(e) => setCred(e.target.value)} style={{ fontSize: 'var(--fs-16)' }}>
            <option value="">{t('gwm.no_cred')}</option>
            {creds.filter((c) => c.kind !== 'suite').map((c) => <option key={c.id} value={c.id}>{c.username}</option>)}
          </select>{' '}
          {t('gwm.notes')} <input value={note} onChange={(e) => setNote(e.target.value)} style={{ width: 260, fontSize: 'var(--fs-16)' }} placeholder={t('gwm.notes_ph')} />
        </p>
      ) : notes ? <p className="muted">{t('gwm.notes')} {notes}</p> : null}
      {msg && <div className="muted">{msg}</div>}
      {err && <div className="error">{err}</div>}
      {own && (
        <p style={{ margin: '0 0 6px' }}>
          <button className="nav-btn" onClick={() => setShowStrict(!showStrict)}>{showStrict ? t('gwm.strict_hide') : t('gwm.strict_show')}</button>
          <span className="muted small">{t('gwm.strict_note')}</span>
        </p>
      )}
      {own && showStrict && strict && (
        <table style={{ fontSize: 'var(--fs-16)' }}>
          <tbody>
            <tr><td><b>{t('gwm.hop0')}</b></td>
              <td className="mono">{t('gwm.hop0_val', { n: fmt(strict.hop0.n), snr: strict.hop0.snr.stats ? t('gwm.range', strict.hop0.snr.stats) : '—', rssi: strict.hop0.rssi.stats ? t('gwm.range', strict.hop0.rssi.stats) : '—' })}</td></tr>
            <tr><td><b>{t('gwm.hops')}</b></td>
              <td className="mono">{strict.hops.distribution.map((h) => `${h.hops}: ${fmt(h.n)}`).join(' · ') || '—'}{strict.hops.unknown ? t('gwm.hops_unknown', { n: fmt(strict.hops.unknown) }) : ''}</td></tr>
            <tr><td><b>{t('gwm.telemetry')}</b></td>
              <td className="mono">{strict.telemetry.n === 0 ? t('gwm.telemetry_none') : <>
                {t('gwm.chan_util', { v: strict.telemetry.channel_utilization ? t('gwm.chan_util_val', strict.telemetry.channel_utilization) : '—' })}
                {' · '}{t('gwm.air_tx', { v: strict.telemetry.air_util_tx ? t('gwm.air_tx_val', strict.telemetry.air_util_tx) : '—' })}</>}</td></tr>
            <tr><td><b>{t('gwm.avail')}</b></td>
              <td className="mono">{strict.availability.availability_pct != null ? t('gwm.avail_val', { pct: strict.availability.availability_pct, rhythm: dur(strict.availability.rhythm_s ?? 0), n: strict.availability.silence_count ?? 0 }) + (strict.availability.silences[0] ? t('gwm.avail_longest', { d: dur(strict.availability.silences[0].seconds) }) : '') : (strict.availability.note ?? '—')}</td></tr>
            <tr><td><b>{t('gwm.broker')}</b></td>
              <td className="mono">{t('gwm.broker_val', { own: fmt(strict.broker_view.own_heard), also: fmt(strict.broker_view.also_via_bridges) })}{strict.broker_view.pct != null ? ` (${strict.broker_view.pct}%)` : ''}{strict.broker_view.by_bridge.length ? ' · ' + strict.broker_view.by_bridge.map((b) => `${b.bridge}: ${fmt(b.n)}`).join(' · ') : ''}</td></tr>
          </tbody>
        </table>
      )}
      {dialog}
    </div>
  )
}
