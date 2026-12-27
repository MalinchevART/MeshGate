import { useEffect, useState } from 'react'
import { api } from '../api'
import { getLang, t, useLang } from '../i18n'
import './notify.css'

type Field = {
  key: string; required: boolean; secret: boolean; example: string
  label: { bg: string; en: string }; help: { bg: string; en: string }
}
type Kind = { kind: string; title: string; about: { bg: string; en: string }; fields: Field[]; example: Record<string, string> }

/** най-ползваните стоят отпред, другите — под „Още видове“ */
const MAIN = ['telegram', 'email', 'ntfy', 'viber', 'whatsapp', 'discord', 'webhook', 'homeassistant']
const LONG_FIELDS = new Set(['body', 'url'])

const TEMPLATE_VARS = '{topic} {channel} {severity} {node} {name} {long_name} {short_name} {text} {battery} {snr} {rssi} {lat} {lng} {origin}'

/** Нов канал в три стъпки: къде → данните му → проба. Всичко друго е под „Още настройки“. taken — имената, които вече ги има. */
export default function ChannelForm({ taken, onDone, onCancel }: { taken: string[]; onDone: () => void; onCancel: () => void }) {
  useLang()
  const freeName = (k: string) => { if (!taken.includes(k)) return k; let n = 2; while (taken.includes(`${k}-${n}`)) n++; return `${k}-${n}` }
  const [name, setName] = useState(() => freeName('telegram'))
  const [own, setOwn] = useState(false)          // човекът е написал свое име → не се сменя с вида
  const [kinds, setKinds] = useState<Kind[] | null>(null)
  const [kind, setKind] = useState<string>('telegram')
  const [vals, setVals] = useState<Record<string, string>>({})
  const [internal, setInternal] = useState(false)
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null)
  const [topic, setTopic] = useState('alerts/#')
  const [minInterval, setMinInterval] = useState(30)
  const [template, setTemplate] = useState('')
  const [severity, setSeverity] = useState('info')
  const [quietFrom, setQuietFrom] = useState('')
  const [quietTo, setQuietTo] = useState('')
  const [digestHour, setDigestHour] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => { api<Kind[]>('/v1/notifications/kinds').then(setKinds).catch((e) => setError(e.message)) }, [])
  const cur = kinds?.find((k) => k.kind === kind)
  const usesUrl = !!cur?.fields.some((f) => /^https?:/i.test(f.example))
  const setVal = (k: string, v: string) => setVals((o) => ({ ...o, [k]: v }))
  function pick(k: string) { setKind(k); if (!own) setName(freeName(k)); setVals({}); setResult(null); setError(null) }

  async function submit(e: React.FormEvent, thenTest = false) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setResult(null)
    const config: any = {}
    for (const f of cur?.fields ?? []) {
      const v = (vals[f.key] ?? '').trim()
      if (f.required && !v) {
        setError(t('chf.fill1', { f: f.label[getLang()] || f.label.bg }))
        setBusy(false)
        return
      }
      if (v) config[f.key] = v
    }
    if (quietFrom && quietTo) {
      config.quiet_hours = { start: quietFrom, end: quietTo }
    }
    if (digestHour !== '') {
      const h = Number(digestHour)
      if (!Number.isInteger(h) || h < 0 || h > 23) {
        setError(t('chf.digest_int'))
        setBusy(false)
        return
      }
      config.digest_hour = h
    }
    try {
      const created: any = await api('/v1/notifications', {
        method: 'POST',
        body: JSON.stringify({
          name, kind, topic_pattern: topic, config,
          template: template.trim() || null,
          severity, min_interval_s: minInterval, enabled: true, allow_internal: internal,
        }),
      })
      if (!thenTest) { onDone(); return }
      try {
        const r: any = await api(`/v1/notifications/${created.id}/test`, { method: 'POST' })
        setResult({ ok: true, text: t('chf.created_ok', { ms: r.ms, to: r.recipient ?? name }) })
      } catch (te: any) {
        setResult({ ok: false, text: t('chf.created_test_fail', { msg: te.message }) })
      }
    } catch (err: any) {
      setError(err.message || t('chf.create_err'))
    } finally {
      setBusy(false)
    }
  }

  const lang = getLang(), L = (x: { bg: string; en: string }) => x[lang] || x.bg
  const all = kinds ?? [], first = MAIN.map((k) => all.find((x) => x.kind === k)).filter((x): x is Kind => !!x), rest = all.filter((k) => !MAIN.includes(k.kind))
  const kindBtn = (k: Kind) => <button type="button" key={k.kind} role="radio" aria-checked={k.kind === kind} className={`chn-k${k.kind === kind ? ' on' : ''}`} onClick={() => pick(k.kind)}>{k.title}</button>
  const ready = !!cur && !!name && !!topic && cur.fields.every((f) => !f.required || (vals[f.key] ?? '').trim())
  const step = (n: number, title: string, body: React.ReactNode) => <section className="chn-s"><span className="chn-n">{n}</span><div><h3>{title}</h3>{body}</div></section>
  return (
    <form onSubmit={submit} className="chn" aria-label={t('chf.title')}>
      {step(1, t('chf.s1'), <>
        <div role="radiogroup" aria-label={t('chf.kind_aria')} className="chn-ks">{first.map(kindBtn)}{!kinds && !error && <span>{t('chf.loading')}</span>}</div>
        {rest.length > 0 && <details className="mo" open={rest.some((k) => k.kind === kind)}><summary>{t('chf.more_kinds', { n: rest.length })}</summary><div role="radiogroup" aria-label={t('chf.kind_aria')} className="chn-ks">{rest.map(kindBtn)}</div></details>}
      </>)}
      {cur && step(2, t('chf.s2', { n: cur.title }), <>
        <p>{L(cur.about)}</p>
        <div className="chn-f">
          {cur.fields.map((f) => (
            <label key={f.key}><b>{L(f.label)}{f.required ? ' *' : ` (${t('chf.optional')})`}</b>
              {LONG_FIELDS.has(f.key) && f.example.length > 30 && cur.kind === 'sms'
                ? <textarea rows={2} value={vals[f.key] ?? ''} placeholder={t('chf.example_prefix', { v: f.example })} onChange={(e) => setVal(f.key, e.target.value)} />
                : <input type={f.secret ? 'password' : 'text'} autoComplete="off" value={vals[f.key] ?? ''} placeholder={f.example ? t('chf.example_prefix', { v: f.example }) : (f.secret ? t('chf.secret_ph') : '')} onChange={(e) => setVal(f.key, e.target.value)} />}
              {L(f.help) && <small>{L(f.help)}</small>}
            </label>))}
          <label><b>{t('chf.name2')} *</b><input value={name} onChange={(e) => { setOwn(true); setName(e.target.value) }} required pattern="[a-zA-Z0-9_.\-]{2,64}" /><small>{t('chf.name2_h')}</small></label>
        </div>
        {usesUrl && <label className="chn-c"><input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} />{t('chf.internal')}</label>}
      </>)}
      {cur && step(3, t('chf.s3'), <>
        <p>{t('chf.s3_d')}</p>
        <details className="mo"><summary>{t('chf.more')}</summary>
          <div className="chn-f">
            <label><b>{t('chf.severity')}</b><select value={severity} onChange={(e) => setSeverity(e.target.value)}><option value="info">{t('chf.sev_info')}</option><option value="important">{t('chf.sev_important')}</option><option value="critical">{t('chf.sev_critical')}</option></select></label>
            <div className="chn-l"><b>{t('chf.quiet')}</b><span className="chn-t"><input type="time" aria-label={t('nc.sr.quiet_from')} value={quietFrom} onChange={(e) => setQuietFrom(e.target.value)} /> – <input type="time" aria-label={t('nc.sr.quiet_to')} value={quietTo} onChange={(e) => setQuietTo(e.target.value)} /></span></div>
            <label><b>{t('chf.digest')}</b><input type="number" min={0} max={23} value={digestHour} placeholder="8" onChange={(e) => setDigestHour(e.target.value)} /><small>{t('chf.digest_note')}</small></label>
            <label><b>{t('chf.min_interval')}</b><input type="number" min={0} max={86400} value={minInterval} onChange={(e) => setMinInterval(Number(e.target.value))} /></label>
            <label><b>{t('chf.topic')}</b><input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="alerts/#" required /><small>{t('chf.sev_note')}</small></label>
            <label><b>{t('chf.template')}</b><textarea rows={3} value={template} placeholder={t('chf.template_ph')} onChange={(e) => setTemplate(e.target.value)} /><small>{t('chf.vars', { vars: TEMPLATE_VARS })}</small></label>
          </div>
        </details>
        {error && <p className="chn-m bad" role="alert">{error}</p>}
        {result && <p className={`chn-m ${result.ok ? 'ok' : 'bad'}`} role="status">{result.ok ? '✔ ' : ''}{result.text}</p>}
        <div className="chn-b">
          {result ? <button type="button" className="ui-btn ui-btn--go" onClick={onDone}>{t('chf.done')}</button> : <>
            <button type="button" className="ui-btn ui-btn--go" disabled={busy || !ready} onClick={(e) => void submit(e as any, true)}>{busy ? '…' : t('chf.create_test')}</button>
            <button className="ui-btn" disabled={busy || !ready}>{t('chf.create_only')}</button>
            <button type="button" className="ui-btn" onClick={onCancel}>{t('chf.cancel')}</button></>}
          {!ready && !result && <span>{t('chf.need')}</span>}
        </div>
      </>)}
    </form>
  )
}
