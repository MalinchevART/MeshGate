/* Профил: кой съм, език и размер на текста, начална спирка (страница), известия, палитра (5 мостри с метро линия), облик, токени, сесии, парола. */
import { CopyButton } from '../../../components/kit'
import { useState } from 'react'
import { api } from '../../../api'
import { VizSwitch } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { buildNav } from '../../../core/nav'
import { alarmTone } from '../../../core/motion/sound'
import { setPref, usePrefs } from '../../../core/prefs'
import type { TextSize } from '../../../core/prefs'
import { fmtDateTime, LANGS, t, useLang } from '../../../i18n'
import { PALETTE_IDS, PALETTES } from '../../../theme/palettes'
import ChangePassword from '../../../pages/ChangePassword'
import { shortAgent } from '../../_shared/admin/agent'
import { useConfirm, useDo } from '../../_shared/admin/common'
import { LOOKS } from '../../registry'
import type { PageProps } from '../../types'
import { NavStylePicker } from '../../_shared/navstyle'
import { HelpQ } from '../../_shared/help'
import { PageHead, SpPanel } from '../kit'

type Sess = { id: string; created_at: string; last_seen_at: string; expires_at: string; ip: string | null; user_agent: string | null; current: boolean }
type Tok = { id: string; name: string; scopes: string[]; created_at: string; last_used_at: string | null }

export default function SpProfile({ me }: PageProps) {
  const lang = useLang()
  const prefs = usePrefs()
  const run = useDo(); const { ask, dialog } = useConfirm()
  const sess = useLive<Sess[]>('/v1/auth/sessions', { interval: 20_000 })
  const toks = useLive<Tok[]>('/v1/auth/tokens')
  const [pw, setPw] = useState(false)
  const [name, setName] = useState('')
  const [shown, setShown] = useState<{ name: string; token: string } | null>(null)
  const pages = buildNav(me.perms).flatMap((s) => s.items)
  const canTok = (me.perms.integrations ?? []).includes('view')
  const sizes: TextSize[] = ['normal', 'large', 'xl']
  const addTok = async (e: React.FormEvent) => { e.preventDefault(); let out: any = null; if (await run(async () => { out = await api('/v1/auth/tokens', { method: 'POST', body: JSON.stringify({ name, scopes: ['read:*'] }) }) })) { setShown({ name: out.name, token: out.token }); setName(''); void toks.refresh() } }
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp2.me.kicker')} title={<span className="sp-me"><span className="sp-me__av" aria-hidden="true">{me.username.slice(0, 2).toUpperCase()}</span>{me.username}</span>}
        sub={<>{t('me.identity', { role: me.role_name, kind: t(`admin.kind.${me.kind}`) })}{me.expires_at && <> · {t('me.expires', { time: fmtDateTime(me.expires_at) })}</>}</>}
        actions={<button type="button" className="sp-btn" onClick={() => setPw(true)}>🔑 {t('pw.title')}</button>} />
      <div className="sp-cols">
        <SpPanel title={t('me.language')} className="sp-c4">
          {/* i18n-ignore: собствени имена на езиците */}
          <div className="sp-seg">{LANGS.map((l) => <button key={l} type="button" className={l === prefs.language ? 'on' : ''} aria-pressed={l === prefs.language} onClick={() => setPref({ language: l })}>{l === 'bg' ? 'Български' : 'English'}</button>)}</div>
          <h3 className="sp-h3">{t('me.text_size')}</h3>
          <div className="sp-seg">{sizes.map((s) => <button key={s} type="button" className={s === prefs.text_size ? 'on' : ''} aria-pressed={s === prefs.text_size} onClick={() => setPref({ text_size: s })}>{t(`me.size.${s}`)}</button>)}</div>
        </SpPanel>
        <SpPanel title={<>{t('me.start_page')}<HelpQ text={t('h.me.start')} /></>} sub={t('me.start_hint')} className="sp-c4">
          <select className="sp-input" value={prefs.start_page} onChange={(e) => setPref({ start_page: e.target.value })} aria-label={t('me.start_page')}>{pages.map((r) => <option key={r.id} value={r.path}>{t(r.titleKey)}</option>)}</select>
        </SpPanel>
        <SpPanel title={t('me.notifications')} sub={t('me.notify_hint')} className="sp-c4">
          {(['critical', 'anomalies', 'digest', 'sound'] as const).map((k) => <label key={k} className="sp-chk"><input type="checkbox" checked={prefs.notifications[k]} onChange={(e) => { if (k === 'sound' && e.target.checked) alarmTone(true); void setPref({ notifications: { ...prefs.notifications, [k]: e.target.checked } }) }} /> {t(`me.notify.${k}`)} <HelpQ text={t(`h.me.notify_${k}`)} /></label>)}
        </SpPanel>
      </div>
      <SpPanel title={t('me.palette')} sub={t('me.palette_hint')}>
        <VizSwitch id="sp-me-pal" defaultView="sw" views={[
          { id: 'sw', label: t('sp2.me.v_swatch'), render: () => (
            <div className="sp-pal">{PALETTE_IDS.map((p) => { const tk = PALETTES[p].tokens; return (
              <button key={p} type="button" className={p === prefs.palette ? 'on' : ''} aria-pressed={p === prefs.palette} onClick={() => setPref({ palette: p })}>
                <span className="sp-pal__sw" style={{ background: tk['--bg-canvas'], borderColor: tk['--border-default'] }}><i style={{ background: tk['--bg-panel'] }} /><b style={{ background: tk['--accent-primary'] }} /><b style={{ background: tk['--status-success'] }} /><b style={{ background: tk['--status-warning'] }} /><b style={{ background: tk['--status-danger'] }} /><b style={{ background: tk['--cat-3'] }} /></span>
                {PALETTES[p].name[lang]}</button>) })}</div>) },
          { id: 'list', label: t('sp.viz.table'), render: () => <table className="sp-table"><tbody>{PALETTE_IDS.map((p) => <tr key={p} onClick={() => setPref({ palette: p })} className={`sp-go ${p === prefs.palette ? 'on' : ''}`} style={{ cursor: 'pointer' }}><td><b>{PALETTES[p].name[lang]}</b></td><td className="sp-dim">{p}</td><td>{p === prefs.palette ? '✔' : ''}</td></tr>)}</tbody></table> },
        ]} />
      </SpPanel>
      <SpPanel title={t('nav2.title')} sub={t('nav2.hint')}><NavStylePicker /></SpPanel>
      <SpPanel title={t('me.look')} sub={t('me.look_hint')}>
        <div className="sp-help">{LOOKS.map((l) => <button key={l.id} type="button" className="sp-hcard" style={l.id === prefs.look ? { ['--c' as any]: 'var(--status-success)' } : undefined} aria-pressed={l.id === prefs.look} onClick={() => setPref({ look: l.id })}><b>{l.id === prefs.look ? '✔ ' : ''}{l.name[lang]}</b><span>{l.description?.[lang]}</span></button>)}</div>
      </SpPanel>
      <div className="sp-cols">
        {canTok && <SpPanel title={t('me.tokens')} sub={t('me.tokens_hint')} className="sp-c6">
          <div className="sp-scroll"><table className="sp-table"><thead><tr><th>{t('admin.roles.name')}</th><th>{t('me.tokens.scopes')}<HelpQ text={t('h.me.scopes')} /></th><th>{t('me.tokens.used')}<HelpQ text={t('h.me.used')} /></th><th /></tr></thead>
            <tbody>{(toks.data ?? []).map((tk) => <tr key={tk.id}><td><b>{tk.name}</b></td><td className="mono">{tk.scopes.join(', ')}</td><td>{fmtDateTime(tk.last_used_at)}</td>
              <td><button type="button" className="sp-btn sp-btn--sm sp-btn--danger" onClick={async () => { if (await ask(t('me.tokens.confirm', { name: tk.name })) && await run(() => api(`/v1/auth/tokens/${tk.id}`, { method: 'DELETE' }), t('me.tokens.deleted'))) void toks.refresh() }}>{t('me.tokens.revoke')}</button></td></tr>)}</tbody></table></div>
          <form className="sp-form" onSubmit={(e) => void addTok(e)}><label>{t('me.tokens.name')}<input value={name} onChange={(e) => setName(e.target.value)} /></label><button className="sp-btn sp-btn--go" disabled={!name}>{t('me.tokens.create')}</button></form>
          {shown && <div className="sp-verdict sp-verdict--ok">{t('me.tokens.once', { name: shown.name })} <code className="mono">{shown.token}</code> <CopyButton text={shown.token} className="sp-btn sp-btn--sm" /></div>}
        </SpPanel>}
        <SpPanel title={<>{t('me.sessions')}<HelpQ text={t('h.me.sessions')} /></>} sub={t('me.sessions_hint')} className="sp-c6">
          <ul className="sp-evs">{(sess.data ?? []).map((s) => <li key={s.id}><b>{shortAgent(s.user_agent)}</b>{s.current && <span className="sp-pill sp-pill--ok">{t('me.this_session')}</span>}<span className="sp-dim mono">{s.ip ?? ''} · {fmtDateTime(s.last_seen_at)}</span>
            {!s.current && <button type="button" className="sp-btn sp-btn--sm sp-btn--danger" onClick={async () => { if (await run(() => api(`/v1/auth/sessions/${s.id}`, { method: 'DELETE' }), t('admin.sessions.revoked'))) void sess.refresh() }}>{t('admin.sessions.revoke')}</button>}</li>)}</ul>
        </SpPanel>
      </div>
      {pw && <ChangePassword onClose={() => setPw(false)} onDone={() => {}} />}
      {dialog}
    </div>
  )
}
