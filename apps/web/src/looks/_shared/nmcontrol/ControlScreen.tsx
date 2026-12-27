/* N&M Control — ЕДИН екран за NOC и Метро: свързва този MeshGate със сървъра на комплекта (IP или DNS име + порт).
 * Горе е картината „MeshGate ⟷ N&M Control“ със състоянието, долу вляво — адресът или свързаният сървър, вдясно — какво
 * дава връзката. Търсенето е на сървъра (/v1/center/control): браузърът може да е на друг компютър. Само токени. */
import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../../../api'
import { BrandMark } from '../../../components/Brand'
import { NavIcon } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { errMsg, useConfirm } from '../admin/common'
import { HelpQ } from '../help'
import type { ItUi } from '../integrations/IntegrationsScreen'
import { ago } from '../pano/util'
import { headKey, portOf, shownAddress } from './model'
import type { Control, Found, LinkState, Reply } from './model'
import './control.css'

const EP = '/v1/center/control'

export default function ControlScreen({ me, ui, variant }: PageProps & { ui: ItUi; variant: 'noc' | 'sp' }) {
  useLang()
  const { Panel, Head } = ui
  const live = useLive<{ control: Control | null }>(EP, { interval: 10_000 })
  const control = live.data?.control ?? null
  const loading = !live.data && !live.error
  const canSet = can(me.perms, 'integrations', 'configure')
  const { ask, dialog } = useConfirm()
  const [editing, setEditing] = useState(false)
  const [host, setHost] = useState('')
  const [port, setPort] = useState('')
  const [tls, setTls] = useState(false)
  const [anyCert, setAnyCert] = useState(false)
  const [busy, setBusy] = useState<'' | 'connect' | 'check' | 'refresh' | 'off'>('')
  const [found, setFound] = useState<Found | null>(null)
  const [fail, setFail] = useState('')
  const hostRef = useRef<HTMLInputElement>(null)
  const showForm = !control || editing
  const portNo = portOf(port)
  const portBad = portNo === false

  const state: LinkState = busy === 'connect' || busy === 'check' ? 'search'
    : found && !found.ok ? 'fail'
      : found?.ok && showForm ? 'found'
        : control ? (control.online ? 'on' : 'lost') : 'none'

  function edited() { setFound(null); setFail('') }
  function edit() {
    if (control) { setHost(control.host); setPort(String(control.port)); setTls(control.tls); setAnyCert(control.any_cert) }
    edited(); setEditing(true); setTimeout(() => hostRef.current?.focus(), 0)
  }

  async function run(what: 'connect' | 'check') {
    if (busy || portBad) return
    if (!host.trim()) { setFound({ ok: false, code: 'empty', ui_url: null, title: null, ms: null }); hostRef.current?.focus(); return }
    setBusy(what); edited()
    try {
      const r = await api<Reply>(what === 'connect' ? EP : `${EP}/check`, {
        method: 'POST', body: JSON.stringify({ host: host.trim(), port: portNo, tls, any_cert: tls && anyCert }),
      })
      // цял адрес от браузъра се разглобява в полетата: човекът вижда какво точно е търсено
      if (r.address) { setHost(r.address.host); setPort(String(r.address.port)); setTls(r.address.tls) }
      setFound(r.found)
      if (what === 'connect' && r.found.ok) { await live.refresh(); setEditing(false); setFound(null) }
    } catch (e) { setFail(errMsg(e)) } finally { setBusy('') }
  }
  async function refresh() {
    setBusy('refresh'); setFail('')
    try { await api(`${EP}/refresh`, { method: 'POST' }); await live.refresh() } catch (e) { setFail(errMsg(e)) } finally { setBusy('') }
  }
  async function off() {
    if (!control || !(await ask(t('nmc.off_ask', { a: shownAddress(control) })))) return
    setBusy('off'); setFail('')
    try { await api(EP, { method: 'DELETE' }); await live.refresh(); setEditing(false); edited(); setHost(''); setPort(''); setTls(false); setAnyCert(false) }
    catch (e) { setFail(errMsg(e)) } finally { setBusy('') }
  }

  const code = found && !found.ok ? found.code : control && !control.online && !showForm ? control.code : null
  const problem = code && (
    <div className="nmc-msg nmc-msg--bad" role="alert">
      <b>{t(headKey(code))}</b>
      <p>{code === 'not_control' && found?.title ? t('nmc.e.not_control_title', { x: found.title }) : t(`nmc.e.${code}`)}</p>
    </div>
  )
  const right = showForm ? (host.trim() ? shownAddress({ host: host.trim(), port: portNo || (tls ? 443 : 80), tls }) : t('nmc.no_address')) : shownAddress(control!)

  return (
    <div className={`nmc nmc--${variant}`}>
      <Head title="N&M Control" sub={t('nmc.sub')} />

      <Panel title={t('nmc.link')} className="nmc-stagep">
        <div className={`nmc-stage nmc-stage--${state}`}>
          <div className="nmc-end nmc-end--me"><span className="nmc-ic"><BrandMark size={44} /></span><b>MeshGate</b><small>{t('nmc.this')}</small></div>
          <div className="nmc-wire" role="status" aria-live="polite">
            <i aria-hidden="true" /><strong>{loading ? t('ui.loading') : t(`nmc.s.${state}`)}</strong><i aria-hidden="true" />
          </div>
          <div className="nmc-end"><span className="nmc-ic nmc-ic--c"><NavIcon id="center" /></span><b>N&amp;M Control</b><small className="nmc-addr">{right}</small></div>
        </div>
      </Panel>

      <div className="nmc-two">
        {showForm ? (
          <Panel title={editing ? t('nmc.change') : t('nmc.where')}>
            <form className="nmc-form" onSubmit={(e: FormEvent) => { e.preventDefault(); void run('connect') }}>
              <label className="nmc-f nmc-f--host"><span>{t('nmc.host')}<HelpQ text={t('nmc.host_h')} /></span>
                <input ref={hostRef} value={host} disabled={!canSet || !!busy} onChange={(e) => { setHost(e.target.value); edited() }}
                  placeholder={t('nmc.host_ph')} autoComplete="off" spellCheck={false} maxLength={300} /></label>
              <label className="nmc-f nmc-f--port"><span>{t('nmc.port')}<HelpQ text={t('nmc.port_h')} /></span>
                <input value={port} disabled={!canSet || !!busy} onChange={(e) => { setPort(e.target.value); edited() }} aria-invalid={portBad}
                  placeholder={tls ? '443' : '80'} inputMode="numeric" autoComplete="off" maxLength={5} /></label>
              <div className="nmc-f nmc-f--sec"><span>{t('nmc.sec')}<HelpQ text={t('nmc.sec_h')} /></span>
                <div className="nmc-seg" role="group" aria-label={t('nmc.sec')}>
                  {[false, true].map((v) => <button key={String(v)} type="button" className={tls === v ? 'on' : ''} aria-pressed={tls === v} disabled={!canSet || !!busy} onClick={() => { setTls(v); edited() }}>{v ? 'https' : 'http'}</button>)}
                </div></div>
              {tls && <label className="nmc-check"><input type="checkbox" checked={anyCert} disabled={!canSet || !!busy} onChange={(e) => { setAnyCert(e.target.checked); edited() }} />{t('nmc.cert')}<HelpQ text={t('nmc.cert_h')} /></label>}
              {portBad && <p className="nmc-bad" role="alert">{t('nmc.e.bad_port')}</p>}
              {problem}
              {found?.ok && <div className="nmc-msg nmc-msg--ok" role="status"><b>{t('nmc.found')}</b><p>{t('nmc.found_t', { x: found.title ?? 'N&M Control', ms: found.ms ?? 0 })}</p></div>}
              {fail && <p className="nmc-bad" role="alert">{fail}</p>}
              {!canSet && <p className="nmc-note">{t('nmc.no_right')}</p>}
              <div className="nmc-btns">
                <button type="submit" className="nmc-btn nmc-btn--main" disabled={!canSet || !!busy || portBad}>{t(busy === 'connect' ? 'nmc.b.searching' : 'nmc.b.connect')}</button>
                <button type="button" className="nmc-btn" disabled={!canSet || !!busy || portBad} onClick={() => void run('check')}>{t(busy === 'check' ? 'nmc.b.searching' : 'nmc.b.check')}</button>
                {editing && <button type="button" className="nmc-btn" disabled={!!busy} onClick={() => { setEditing(false); edited() }}>{t('ui.cancel')}</button>}
              </div>
            </form>
          </Panel>
        ) : (
          <Panel title={t('nmc.server')}>
            <dl className="nmc-dl">
              <div><dt>{t('nmc.d.addr')}</dt><dd className="nmc-addr">{shownAddress(control!)}</dd></div>
              <div><dt>{t('nmc.d.state')}</dt><dd className={control!.online ? 'nmc-ok' : 'nmc-badt'}>● {t(control!.online ? 'nmc.answers' : 'nmc.silent')}</dd></div>
              <div><dt>{t('nmc.d.seen')}</dt><dd title={fmtDateTime(control!.last_seen)}>{control!.last_seen ? t('nmc.ago', { x: ago(control!.last_seen) }) : '—'}</dd></div>
              <div><dt>{t('nmc.d.since')}</dt><dd>{fmtDateTime(control!.since)}</dd></div>
            </dl>
            {problem}
            {fail && <p className="nmc-bad" role="alert">{fail}</p>}
            <div className="nmc-btns">
              <a className="nmc-btn nmc-btn--main" href={control!.ui_url} target="_blank" rel="noopener noreferrer">{t('nmc.b.open')} ↗</a>
              <button type="button" className="nmc-btn" disabled={!!busy} onClick={() => void refresh()}>{t(busy === 'refresh' ? 'nmc.b.searching' : 'nmc.b.refresh')}</button>
              {canSet && <button type="button" className="nmc-btn" disabled={!!busy} onClick={edit}>{t('nmc.b.edit')}</button>}
              {canSet && <button type="button" className="nmc-btn nmc-btn--off" disabled={!!busy} onClick={() => void off()}>{t('nmc.b.off')}</button>}
            </div>
          </Panel>
        )}

        <Panel title={t('nmc.gives')}>
          <ul className="nmc-gives">
            <li><NavIcon id="monitor" /><div><b>{t('nmc.g1')}</b><p>{t('nmc.g1_t')}</p></div></li>
            <li><NavIcon id="system" /><div><b>{t('nmc.g2')}</b><p>{t('nmc.g2_t')}</p>{can(me.perms, 'accounts', 'configure') && <Link className="nmc-lnk" to="/integrations/keys">{t('nmc.g2_b')} →</Link>}</div></li>
            <li><NavIcon id="broker" /><div><b>{t('nmc.g3')}</b><p>{t('nmc.g3_t')}</p>{can(me.perms, 'broker') && <Link className="nmc-lnk" to="/broker">{t('nmc.g3_b')} →</Link>}</div></li>
          </ul>
        </Panel>
      </div>
      {dialog}
    </div>
  )
}
