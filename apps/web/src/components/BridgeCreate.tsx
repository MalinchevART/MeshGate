/* Нов мост от екрана (№13): вид брокер → посока → адрес и вход → тема → ПРОБА с истинска връзка → създаване (изключен)
 * → включване → живата проверка на съветника за точно този мост. Общ за NOC и Метро.
 */
import { useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api'
import { bridgeBody, bridgeNameOk } from '../core/bridgeForm'
import type { BridgeForm, Direction, Preset } from '../core/bridgeForm'
import { liveStore } from '../core/live'
import { navigate, useRoute } from '../core/router'
import { t, useLang } from '../i18n'
import { errMsg, useConfirm } from '../looks/_shared/admin/common'
import { HelpQ } from '../looks/_shared/help'
import { OwnerPick } from '../looks/_shared/net/parts'
import type { Owner } from '../core/net'
import WizardPanel from './WizardPanel'
import './panels.css'

type Probe = { ok: boolean; stage: string; reason: string | null; detail: string | null; connect_ms: number | null; messages: number; samples: string[]; listened_s: number }
type Made = { id: string; name: string; direction: Direction; outbound_enabled?: boolean }

const PRESETS: Preset[] = ['public_feed_safe', 'peer', 'lab']
const DIRS: Direction[] = ['inbound', 'outbound', 'bidirectional']
const EMPTY: BridgeForm = { name: '', preset: 'public_feed_safe', direction: 'inbound', host: '', port: 1883, user: '', password: '', topic: 'msh/EU_868', internal: false, rate: 600 }

export default function BridgeCreate({ onCreated }: { onCreated?: () => void }) {
  useLang()
  const kind = useRoute().query.get('kind')            // ?kind=peer: „друг MeshGate“ идва от „Интеграции“ с готов избор
  const [f, setF] = useState<BridgeForm>(kind === 'peer' ? { ...EMPTY, preset: 'peer' } : EMPTY)
  const [probe, setProbe] = useState<Probe | null>(null)
  const [busy, setBusy] = useState<'' | 'probe' | 'create' | 'enable'>('')
  const [err, setErr] = useState<string | null>(null)
  const [made, setMade] = useState<Made | null>(null)
  const [on, setOn] = useState(false)
  const { ask, dialog } = useConfirm()
  const set = (p: Partial<BridgeForm>) => { setF((x) => ({ ...x, ...p })); setProbe(null); setErr(null) }
  const nameBad = f.name !== '' && !bridgeNameOk(f.name)
  const addr = f.host.trim() !== '' && f.port >= 1 && f.port <= 65535
  const ready = !!f.owner && bridgeNameOk(f.name) && addr && f.topic.trim() !== ''

  async function runProbe() {
    setBusy('probe'); setErr(null); setProbe(null)
    const b = bridgeBody(f)
    try {
      setProbe(await api<Probe>('/v1/bridges/probe', { method: 'POST', body: JSON.stringify({
        remote_host: b.remote_host, remote_port: b.remote_port, remote_username: b.remote_username, remote_password: b.remote_password,
        allow_internal: b.allow_internal, tls_mode: b.tls_mode, topic: f.direction === 'outbound' ? null : `${b.topic_map[0].from_prefix}/#` }) }))
    } catch (e) { setErr(errMsg(e)) } finally { setBusy('') }
  }
  async function create(e: FormEvent) {
    e.preventDefault()
    if (!ready || busy) return
    setBusy('create'); setErr(null)
    try {
      const r = await api<Made>('/v1/bridges', { method: 'POST', body: JSON.stringify(bridgeBody(f)) })
      setMade(r); setF(EMPTY); setProbe(null)
      void liveStore.refresh('/v1/bridges'); onCreated?.()
    } catch (x) { setErr(errMsg(x)) } finally { setBusy('') }
  }
  async function enable() {
    if (!made || (made.direction !== 'outbound' && !(await ask(t('bridge.risky_ask'))))) return
    setBusy('enable'); setErr(null)
    try {
      await api(`/v1/bridges/${made.id}/enable`, { method: 'POST', body: JSON.stringify({ confirm_risky: true }) })
      setOn(true); void liveStore.refresh('/v1/bridges')
    } catch (x) { setErr(errMsg(x)) } finally { setBusy('') }
  }

  if (made) return (
    <div className="mgp">
      <div className="mgp__res mgp__res--ok" role="status"><b>✔ {t('brc.made', { n: made.name })}</b><span>{on ? t('brc.made_on') : t('brc.made_off')}</span></div>
      {made.direction !== 'inbound' && made.outbound_enabled === false && <div className="mgp__res mgp__res--warn">{t('brc.out_off')}</div>}
      {err && <p className="mgp__bad" role="alert">{err}</p>}
      <div className="mgp__row">
        {!on && <button type="button" className="mgp__btn mgp__btn--go" disabled={busy !== ''} onClick={() => void enable()}>{t('brc.enable')}</button>}
        <button type="button" className="mgp__btn" onClick={() => navigate(`/bridges/${made.id}`)}>{t('brc.open')}</button>
        <button type="button" className="mgp__btn" onClick={() => { setMade(null); setOn(false) }}>{t('brc.another')}</button>
      </div>
      <WizardPanel key={made.id} kind="bridge" title={false} bridge={made.id} />
      {dialog}
    </div>
  )

  return (
    <form className="mgp" onSubmit={create} autoComplete="off">
      <div className="mgp__f"><span>1. {t('brc.kind')}<HelpQ text={t('brc.kind_h')} /></span>
        <div className="mgp__opts" role="radiogroup" aria-label={t('brc.kind')}>{PRESETS.map((p) => (
          <button key={p} type="button" role="radio" aria-checked={f.preset === p} className={`mgp__opt${f.preset === p ? ' on' : ''}`} onClick={() => set({ preset: p })}><b>{t(`brc.p.${p}`)}</b><span>{t(`brc.p.${p}.d`)}</span></button>))}</div>
      </div>
      <div className="mgp__f"><span>2. {t('brc.dir')}<HelpQ text={t('brc.dir_h')} /></span>
        <div className="mgp__opts" role="radiogroup" aria-label={t('brc.dir')}>{DIRS.map((d) => (
          <button key={d} type="button" role="radio" aria-checked={f.direction === d} className={`mgp__opt${f.direction === d ? ' on' : ''}`} onClick={() => set({ direction: d })}><b>{t(`brc.d.${d}`)}</b><span>{t(`brc.d.${d}.d`)}</span></button>))}</div>
      </div>
      <div className="mgp__f"><span>3. {t('nt.own.q')}<HelpQ text={t('nt.own.h')} /></span><OwnerPick value={(f.owner as Owner | undefined) ?? null} onChange={(owner) => set({ owner })} /></div>
      <h3>4. {t('brc.where')}</h3>
      <div className="mgp__form">
        <label className="mgp__f">{t('brc.name')}<input name="bridge-name" value={f.name} maxLength={64} placeholder="friend-sofia" aria-invalid={nameBad} onChange={(e) => set({ name: e.target.value })} />
          <small className={nameBad ? 'mgp__bad' : ''}>{t('brc.name_h')}</small></label>
        <label className="mgp__f">{t('brc.host')}<input name="bridge-host" value={f.host} placeholder="mqtt.example.org" onChange={(e) => set({ host: e.target.value })} /><small>{t('brc.host_h')}</small></label>
        <label className="mgp__f">{t('brc.port')}<input name="bridge-port" type="number" min={1} max={65535} value={f.port || ''} onChange={(e) => set({ port: Number(e.target.value) })} /><small>{t('brc.port_h')}</small></label>
        <label className="mgp__f">{t('nt.br.tls')}<select value={f.tls ?? 'plain'} onChange={(e) => set({ tls: e.target.value, ...(e.target.value !== 'plain' && f.port === 1883 ? { port: 8883 } : {}) })}>{['plain', 'verify', 'insecure'].map((x) => <option key={x} value={x}>{t(`nt.br.tls.${x}`)}</option>)}</select></label>
        <label className="mgp__f">{t('brc.user')}<input name="bridge-user" autoComplete="off" value={f.user} maxLength={128} onChange={(e) => set({ user: e.target.value })} /><small>{t('brc.user_h')}</small></label>
        <label className="mgp__f">{t('brc.pass')}<input name="bridge-pass" type="password" autoComplete="new-password" value={f.password} maxLength={128} onChange={(e) => set({ password: e.target.value })} /><small>{t('brc.pass_h')}</small></label>
        <label className="mgp__f">{t('brc.topic')}<input name="bridge-topic" value={f.topic} maxLength={200} onChange={(e) => set({ topic: e.target.value })} /><small>{t('brc.topic_h')}</small></label>
        <label className="mgp__f">{t('brc.rate')}<input name="bridge-rate" type="number" min={1} max={100000} value={f.rate || ''} onChange={(e) => set({ rate: Number(e.target.value) })} /><small>{t('brc.rate_h')}</small></label>
        <label className="mgp__check"><input type="checkbox" checked={f.internal} onChange={(e) => set({ internal: e.target.checked })} /><span>{t('brc.internal')}</span></label>
      </div>
      {probe && (
        <div className={`mgp__res mgp__res--${!probe.ok ? 'bad' : probe.messages || f.direction === 'outbound' ? 'ok' : 'warn'}`} role="status">
          {probe.ok ? <><b>✔ {t('brc.pr_ok', { ms: probe.connect_ms ?? 0 })}</b>
            {f.direction !== 'outbound' && <span>{probe.messages ? t('brc.pr_msgs', { n: probe.messages, s: probe.listened_s }) : t('brc.pr_quiet', { s: probe.listened_s })}</span>}
            {probe.samples.map((s) => <code key={s}>{s}</code>)}</>
            : <><b>✘ {t(`brc.pr.${probe.reason ?? 'unreachable'}`)}</b>{probe.detail && <code>{probe.detail}</code>}</>}
        </div>)}
      {err && <p className="mgp__bad" role="alert">{err}</p>}
      <div className="mgp__row">
        <button type="button" className="mgp__btn" disabled={!addr || busy !== ''} onClick={() => void runProbe()}>{busy === 'probe' ? t('brc.probing') : t('brc.probe')}</button>
        <button type="submit" className="mgp__btn mgp__btn--go" disabled={!ready || busy !== ''}>{t('brc.create')}</button>
        <span className="mgp__hint">{ready ? t('brc.create_h') : t('brc.need')}</span>
      </div>
    </form>
  )
}
