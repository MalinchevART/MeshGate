import { ServerTag } from '../components/ServerTag'
import { useState } from 'react'
import { api } from '../api'
import { BrandMark } from '../components/Brand'
import { LangSwitch, PaletteSwitch } from '../components/kit'
import { t, useT } from '../i18n'

export default function Login({ onOk }: { onOk: () => void }) {
  useT()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api('/v1/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) })
      onOk()
    } catch (err: any) {
      const code = String(err?.message || '')
      setError(code === 'locked' ? t('login.locked') : code === 'rate_limited' ? t('login.rate_limited') : code === 'unauthorized' ? t('login.failed') : code || t('login.failed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="center">
      <form className="login card" onSubmit={submit}>
        <div className="login-switch"><PaletteSwitch /><LangSwitch /></div>
        <h1 className="h-page"><BrandMark size={30} /> Mesh<span className="brand-word-gate">Gate</span><ServerTag /></h1>
        <div className="brand-tagline">MONITOR / MANAGE / CONNECT</div>
        <input autoFocus placeholder={t('login.username')} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
        <input type="password" placeholder={t('login.password')} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        {error && <div className="error">{error}</div>}
        <button disabled={busy || !username || !password}>{busy ? '…' : t('login.submit')}</button>
      </form>
    </div>
  )
}
