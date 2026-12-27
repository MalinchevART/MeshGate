/* Профил (NOC): кой съм, език и размер на текста, начална страница, известия, палитра (5 с мостра), облик, API токени, парола, сесии. */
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
import { Card, PageTitle } from '../kit'
import { NavStylePicker } from '../../_shared/navstyle'
import { HelpQ } from '../../_shared/help'

type Sess = { id: string; created_at: string; last_seen_at: string; expires_at: string; ip: string | null; user_agent: string | null; current: boolean }
type Tok = { id: string; name: string; scopes: string[]; created_at: string; last_used_at: string | null }

export default function NocProfile({ me }: PageProps) {
  const lang = useLang()
  const prefs = usePrefs()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const sess = useLive<Sess[]>('/v1/auth/sessions', { interval: 20000 })
  const toks = useLive<Tok[]>('/v1/auth/tokens')
  const [pw, setPw] = useState(false)
  const [name, setName] = useState('')
  const [shown, setShown] = useState<{ name: string; token: string } | null>(null)
  const pages = buildNav(me.perms).flatMap((s) => s.items)
  const canTok = (me.perms.integrations ?? []).includes('view')
  const sizes: TextSize[] = ['normal', 'large', 'xl']
  async function addTok(e: React.FormEvent) { e.preventDefault(); let out: any = null; if (await run(async () => { out = await api('/v1/auth/tokens', { method: 'POST', body: JSON.stringify({ name, scopes: ['read:*'] }) }) })) { setShown({ name: out.name, token: out.token }); setName(''); void toks.refresh() } }
  const initials = me.username.slice(0, 2).toUpperCase()
  return (
    <>
      <div className="noc-me__head">
        <div className="noc-me__av" aria-hidden>{initials}</div>
        <div><h1>{me.username}</h1><p>{t('me.identity', { role: me.role_name, kind: t(`admin.kind.${me.kind}`) })}{me.expires_at && <> · {t('me.expires', { time: fmtDateTime(me.expires_at) })}</>}</p></div>
        <div className="noc-card__act"><button type="button" className="noc-act" onClick={() => setPw(true)}>{t('pw.title')}</button></div>
      </div>
      <div className="noc-grid noc-g3">
        <Card title={t('me.language')}>
          {/* i18n-ignore: собствени имена на езиците */}
          <div className="noc-seg noc-seg--big">{LANGS.map((l) => <button key={l} type="button" className={l === prefs.language ? 'on' : ''} aria-pressed={l === prefs.language} onClick={() => setPref({ language: l })}>{l === 'bg' ? 'Български' : 'English'}</button>)}</div>
          <h3 className="noc-h3">{t('me.text_size')}</h3>
          <div className="noc-seg noc-seg--big">{sizes.map((s) => <button key={s} type="button" className={s === prefs.text_size ? 'on' : ''} aria-pressed={s === prefs.text_size} onClick={() => setPref({ text_size: s })}>{t(`me.size.${s}`)}</button>)}</div>
        </Card>
        <Card title={t('me.start_page')} sub={t('me.start_hint')} hint={t('h.me.start')}>
          <select value={prefs.start_page} onChange={(e) => setPref({ start_page: e.target.value })} aria-label={t('me.start_page')}>{pages.map((r) => <option key={r.id} value={r.path}>{t(r.titleKey)}</option>)}</select>
        </Card>
        <Card title={t('me.notifications')} sub={t('me.notify_hint')}>
          {(['critical', 'anomalies', 'digest', 'sound'] as const).map((k) => <label key={k} className="noc-check"><input type="checkbox" checked={prefs.notifications[k]} onChange={(e) => { if (k === 'sound' && e.target.checked) alarmTone(true); void setPref({ notifications: { ...prefs.notifications, [k]: e.target.checked } }) }} /> {t(`me.notify.${k}`)} <HelpQ text={t(`h.me.notify_${k}`)} /></label>)}
        </Card>
      </div>
      <Card title={t('me.palette')} sub={t('me.palette_hint')}>
        <VizSwitch id="noc-me-pal" views={[
          { id: 'sw', label: t('noc.me.v_swatch'), render: () => (
            <div className="noc-pal">{PALETTE_IDS.map((p) => { const tk = PALETTES[p].tokens; return (
              <button key={p} type="button" className={p === prefs.palette ? 'on' : ''} aria-pressed={p === prefs.palette} onClick={() => setPref({ palette: p })}>
                <span style={{ background: tk['--bg-canvas'], borderColor: tk['--border-default'] }}><i style={{ background: tk['--bg-panel'] }} /><b style={{ background: tk['--accent-primary'] }} /><b style={{ background: tk['--status-success'] }} /><b style={{ background: tk['--status-warning'] }} /><b style={{ background: tk['--status-danger'] }} /></span>
                <strong>{PALETTES[p].name[lang]}</strong></button>) })}</div>) },
          { id: 'list', label: t('noc.viz.table'), render: () => <table className="noc-table"><tbody>{PALETTE_IDS.map((p) => <tr key={p} onClick={() => setPref({ palette: p })} className={p === prefs.palette ? 'sel' : ''} style={{ cursor: 'pointer' }}><td><b>{PALETTES[p].name[lang]}</b></td><td className="noc-dim">{p}</td><td>{p === prefs.palette ? '✓' : ''}</td></tr>)}</tbody></table> },
        ]} />
      </Card>
      <Card title={t('nav2.title')} sub={t('nav2.hint')}><NavStylePicker /></Card>
      <Card title={t('me.look')} sub={t('me.look_hint')}>
        <div className="noc-pal noc-pal--look">{LOOKS.map((l) => <button key={l.id} type="button" className={l.id === prefs.look ? 'on' : ''} aria-pressed={l.id === prefs.look} onClick={() => setPref({ look: l.id })}><strong>{l.name[lang]}</strong><span className="noc-dim">{l.description?.[lang]}</span></button>)}</div>
      </Card>
      <div className="noc-grid noc-g2">
        {canTok && <Card title={t('me.tokens')} sub={t('me.tokens_hint')} flush>
          <table className="noc-table"><thead><tr><th>{t('admin.roles.name')}</th><th>{t('me.tokens.scopes')}<HelpQ text={t('h.me.scopes')} /></th><th>{t('me.tokens.created')}</th><th>{t('me.tokens.used')}<HelpQ text={t('h.me.used')} /></th><th /></tr></thead>
            <tbody>{(toks.data ?? []).map((tk) => <tr key={tk.id}><td>{tk.name}</td><td className="noc-mono">{tk.scopes.join(', ')}</td><td>{fmtDateTime(tk.created_at)}</td><td>{fmtDateTime(tk.last_used_at)}</td>
              <td className="r"><button type="button" className="noc-act noc-act--danger" onClick={async () => { if (await ask(t('me.tokens.confirm', { name: tk.name })) && await run(() => api(`/v1/auth/tokens/${tk.id}`, { method: 'DELETE' }), t('me.tokens.deleted'))) void toks.refresh() }}>{t('me.tokens.revoke')}</button></td></tr>)}
              {toks.data?.length === 0 && <tr><td colSpan={5} className="noc-dim">{t('ui.none')}</td></tr>}</tbody></table>
          <form className="noc-form" onSubmit={addTok}><label>{t('me.tokens.name')}<input value={name} onChange={(e) => setName(e.target.value)} /></label><button className="noc-act noc-act--primary" disabled={!name}>{t('me.tokens.create')}</button></form>
          {shown && <div className="noc-secret">{t('me.tokens.once', { name: shown.name })} <code>{shown.token}</code> <CopyButton text={shown.token} className="noc-act" /></div>}
        </Card>}
        <Card title={t('me.sessions')} sub={t('me.sessions_hint')} hint={t('h.me.sessions')} flush>
          <table className="noc-table"><tbody>{(sess.data ?? []).map((s) => <tr key={s.id}><td>{shortAgent(s.user_agent)} {s.current && <span className="noc-tag">{t('me.this_session')}</span>}<div className="noc-dim noc-mono">{s.ip ?? ''} · {fmtDateTime(s.last_seen_at)}</div></td>
            <td className="r">{!s.current && <button type="button" className="noc-act noc-act--danger" onClick={async () => { if (await run(() => api(`/v1/auth/sessions/${s.id}`, { method: 'DELETE' }), t('admin.sessions.revoked'))) void sess.refresh() }}>{t('admin.sessions.revoke')}</button>}</td></tr>)}</tbody></table>
        </Card>
      </div>
      {pw && <ChangePassword onClose={() => setPw(false)} onDone={() => {}} />}
      {dialog}
    </>
  )
}
