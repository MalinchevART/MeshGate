import { Fragment, useEffect, useState } from 'react'
import { api } from '../api'
import { hasKey, t, useLang, fmtDateTime } from '../i18n'
import { useConfirm } from '../looks/_shared/admin/common'
import { Panel } from './ui'
import { CanButton, EMPTY_LIMITS, LimitsFields, limitsBody, limitsSummary } from './TokenLimits'
import type { Limits, TokLimits } from './TokenLimits'

type Tok = TokLimits & { id: string; name: string; scopes: string[]; created_at: string; last_used_at: string | null; last_used_ip: string | null }
type Scope = { scope: string; help: string }

export default function ExtTokensPanel() {
  useLang()
  const { ask, dialog } = useConfirm()
  const [toks, setToks] = useState<Tok[]>([])
  const [scopes, setScopes] = useState<Scope[]>([])
  const [name, setName] = useState('')
  const [sel, setSel] = useState<Record<string, boolean>>({ 'read:*': true })
  const [shown, setShown] = useState<{ name: string; token: string } | null>(null)
  const [cors, setCors] = useState('')
  const [lim, setLim] = useState<Limits>(EMPTY_LIMITS)
  const [err, setErr] = useState<string | null>(null)

  const load = () => {
    api('/v1/integration/tokens').then(setToks).catch((e) => setErr(e.message))
    api('/v1/integration/ext-settings').then((r: any) => setCors((r.cors_origins ?? []).join('\n'))).catch(() => {})
  }
  useEffect(() => {
    load()
    api('/v1/integration/scopes').then(setScopes).catch(() => {})
  }, [])

  async function create() {
    setErr(null)
    try {
      const r = await api('/v1/integration/tokens', {
        method: 'POST',
        body: JSON.stringify({ name, scopes: Object.keys(sel).filter((k) => sel[k]), ...limitsBody(lim, Object.keys(sel).filter((k) => sel[k])) }),
      })
      setShown({ name: r.name, token: r.token })
      setName('')
      setLim(EMPTY_LIMITS)
      load()
    } catch (e: any) { setErr(e.message) }
  }
  async function revoke(tok: Tok) {
    if (!(await ask(t('ext2.confirm_revoke', { name: tok.name })))) return
    await api(`/v1/integration/tokens/${tok.id}`, { method: 'DELETE' }).catch((e) => setErr(e.message))
    load()
  }
  async function saveCors() {
    setErr(null)
    try {
      await api('/v1/integration/ext-settings', {
        method: 'PUT',
        body: JSON.stringify({ cors_origins: cors.split('\n').map((s) => s.trim()).filter(Boolean) }),
      })
      load()
    } catch (e: any) { setErr(e.message) }
  }

  return (
    <Panel title={t('ext2.title')} subtitle={t('ext2.subtitle')}>
      {err && <div className="error">{err}</div>}
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', fontSize: 16 }}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder={t('ext2.name_ph')} style={{ fontSize: 16, minWidth: 260 }} />
      </div>
      {/* „всичко за четене“ или поотделно: с read:* отделните права са включени и не се пипат */}
      {(['read', 'write'] as const).map((g) => (
        <fieldset key={g} className="xt-scopes"><legend>{t(`ext2.g_${g}`)}</legend>
          {[...(g === 'read' ? [{ scope: 'read:*', help: t('ext2.all_read') }] : []), ...scopes.filter((s) => (s.scope !== 'read:*') && s.scope.startsWith('read:') === (g === 'read'))].map((s) => {
            const covered = g === 'read' && s.scope !== 'read:*' && !!sel['read:*']
            return <label key={s.scope}><input type="checkbox" checked={covered || !!sel[s.scope]} disabled={covered} onChange={(e) => setSel({ ...sel, [s.scope]: e.target.checked })} /><span><b>{s.scope}</b> {hasKey(`ext2.s.${s.scope}`) ? t(`ext2.s.${s.scope}`) : s.help}</span></label>
          })}
        </fieldset>))}
      <LimitsFields v={lim} onChange={setLim} />
      <div><button className="ghost-btn" disabled={name.trim().length < 2 || !Object.keys(sel).some((k) => sel[k])} onClick={create}>{t('ext2.new_token')}</button></div>
      {shown && (
        <div className="ok-box" style={{ marginTop: 12 }}>
          <strong>{t('ext2.shown', { name: shown.name })}</strong>
          <div className="mono" style={{ fontSize: 16, wordBreak: 'break-all' }}>{shown.token}</div>
          <button className="ghost-btn" onClick={() => setShown(null)}>{t('ext2.saved_it')}</button>
        </div>
      )}
      <table style={{ marginTop: 12, fontSize: 15 }}>
        <thead><tr><th>{t('ext2.col.name')}</th><th>{t('ext2.col.scopes')}</th><th>{t('ext2.col.last_used')}</th><th /></tr></thead>
        <tbody>
          {toks.map((tok) => (
            <Fragment key={tok.id}><tr>
              <td><b>{tok.name}</b></td>
              <td className="mono">{tok.scopes.join(' ')}</td>
              <td>{tok.last_used_at ? `${fmtDateTime(tok.last_used_at)} · ${tok.last_used_ip ?? ''}` : t('ext2.never')}</td>
              <td><button className="nav-btn danger" onClick={() => revoke(tok)}>{t('ext2.revoke')}</button></td>
            </tr>
            <tr><td colSpan={4}><small>{limitsSummary(tok)}</small> <CanButton id={tok.id} /></td></tr></Fragment>
          ))}
        </tbody>
      </table>
      <h4 style={{ marginTop: 16 }}>{t('ext2.cors')}</h4>
      <textarea value={cors} onChange={(e) => setCors(e.target.value)} rows={3} style={{ width: '100%', fontSize: 16 }} placeholder="https://meshcontrol.example" />
      <button className="ghost-btn" onClick={saveCors}>{t('ext2.save')}</button>
      {dialog}
    </Panel>
  )
}
