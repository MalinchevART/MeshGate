import { FormEvent, useCallback, useEffect, useState } from 'react'
import {
  ago, api, ApiError, fmtDateTime, Job, Me, NmEvent, Overview, Product, Unauthorized,
} from './api'

// N&M Control Center — MVP (ADR-012). Функционален и ясен; визуалният „wow“ е
// в етапа по интерфейса. Едри шрифтове, цялата ширина, без нови зависимости.

const STATUS_WORD: Record<string, string> = {
  up: 'работи', degraded: 'частично', down: 'не работи', absent: 'няма го', planned: 'по-нататък',
}
const SEV_WORD: Record<string, string> = { info: 'инфо', warn: 'внимание', critical: 'критично' }
const JOB_WORD: Record<string, string> = {
  queued: 'в опашка', running: 'изпълнява се', succeeded: 'готово', failed: 'неуспех',
  manual: 'ръчно', canceled: 'отказано',
}
const ACTION_WORD: Record<string, string> = { up: 'разгръщане', stop: 'спиране', restart: 'рестарт', pull: 'обновяване' }
const REFRESH_MS = 10_000

export default function App() {
  const [me, setMe] = useState<Me | null>(null)
  const [authState, setAuthState] = useState<'checking' | 'out' | 'in'>('checking')
  const [ov, setOv] = useState<Overview | null>(null)
  const [jobs, setJobs] = useState<Job[]>([])
  const [err, setErr] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const [o, j] = await Promise.all([api<Overview>('/v1/center/overview'), api<Job[]>('/v1/center/jobs?limit=20')])
      setOv(o)
      setJobs(j)
      setErr(null)
    } catch (e) {
      if (e instanceof Unauthorized) setAuthState('out')
      else setErr(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    api<Me>('/v1/auth/me')
      .then((m) => { setMe(m); setAuthState('in') })
      .catch(() => setAuthState('out'))
  }, [])

  useEffect(() => {
    if (authState !== 'in') return
    load()
    const t = setInterval(load, REFRESH_MS)
    return () => clearInterval(t)
  }, [authState, load])

  if (authState === 'checking') return <div className="page"><p className="muted big">Зареждане…</p></div>
  if (authState === 'out') {
    return (
      <div className="page">
        <Header suite={null} me={null} />
        <section className="card center-msg">
          <h2>Не си влязъл</h2>
          <p>N&amp;M Control Center ползва входа на MeshGate.</p>
          <a className="btn primary" href="/">Влез в MeshGate →</a>
          <p className="muted">След входа се върни на <code>/center/</code> (или натисни „N&amp;M Control Center“ в менюто).</p>
        </section>
      </div>
    )
  }

  const isAdmin = me?.role === 'admin'
  return (
    <div className="page">
      <Header suite={ov?.suite.status ?? null} me={me} />
      {err && <div className="alert">Грешка: {err}</div>}
      {ov && !ov.bus.connected && (
        <div className="alert">Центърът не е свързан с шината (MQTT) — статусите и събитията може да закъсняват.</div>
      )}
      {ov && !ov.deployer.alive && isAdmin && (
        <div className="note">
          Авто-разгръщането е изключено (няма работещ <b>center-deployer</b>). Бутоните „Разгърни/Спри“ ще ти покажат точната команда за ръчно изпълнение.
          За да го включиш: <code>deploy\meshgate.cmd center-start</code>.
        </div>
      )}

      <h2 className="section-title">Продукти</h2>
      <div className="tiles">
        {ov ? ov.products.map((p) => (
          <Tile key={p.key} p={p} isAdmin={isAdmin} onChanged={load} />
        )) : <p className="muted big">Зареждане…</p>}
      </div>

      <div className="cols">
        <Timeline products={ov?.products.map((p) => p.key) ?? []} />
        <Jobs jobs={jobs} isAdmin={isAdmin} onChanged={load} />
      </div>
      <footer className="muted">
        {ov && <>Обновено {fmtDateTime(ov.generated_at)} · опреснява се на всеки {REFRESH_MS / 1000} с</>}
      </footer>
    </div>
  )
}

function Header({ suite, me }: { suite: string | null; me: Me | null }) {
  return (
    <header className="header">
      <div className="brand">
        <span className={`lamp lamp-${suite ?? 'none'}`} aria-hidden="true" />
        <h1>N&amp;M Control Center</h1>
        {suite && <span className={`pill st-${suite}`}>комплект: {STATUS_WORD[suite] ?? suite}</span>}
      </div>
      <div className="header-right">
        {me && <span className="muted">{me.username} · {me.role}</span>}
        <a className="btn" href="/">← MeshGate</a>
      </div>
    </header>
  )
}

function Tile({ p, isAdmin, onChanged }: { p: Product; isAdmin: boolean; onChanged: () => void }) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [connectOpen, setConnectOpen] = useState(false)

  const act = async (action: string) => {
    setBusy(true)
    setMsg(null)
    try {
      const j = await api<Job>(`/v1/center/services/${p.key}/${action}`, { method: 'POST' })
      setMsg(j.state === 'manual' ? null : `Заявката е приета (${JOB_WORD[j.state] ?? j.state}).`)
      onChanged()
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }
  const forget = async () => {
    const inst = p.instances.find((s) => s.source === 'connect' || s.source === 'mqtt')
    if (!inst || !confirm(`Да забравя ли ${p.name} (${inst.instance})?`)) return
    try {
      await api(`/v1/center/services/${inst.id}`, { method: 'DELETE' })
      onChanged()
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : String(e))
    }
  }

  const job = p.last_job
  const showJob = job && (job.state !== 'succeeded' || (job.finished_at && Date.now() - new Date(job.finished_at).getTime() < 120_000))
  const empty = p.status === 'absent' || p.status === 'planned'

  return (
    <article className={`tile st-border-${p.status}`}>
      <div className="tile-head">
        <span className={`lamp lamp-${p.status}`} aria-hidden="true" />
        <h3>{p.name}</h3>
        <span className={`pill st-${p.status}`}>{STATUS_WORD[p.status] ?? p.status}</span>
      </div>
      <p className="role">{p.role}</p>

      {p.status === 'planned' && <p className="empty">{p.name} — по-нататък</p>}
      {p.status === 'absent' && (
        <p className="empty">
          {p.name} — {p.deployable ? 'не е разгърнат' : 'не е свързан'}
          {isAdmin && (p.actions.includes('connect') || p.actions.includes('deploy')) && ' · '}
          {isAdmin && p.actions.includes('connect') && (
            <button className="link" onClick={() => setConnectOpen(true)}>Свържи…</button>
          )}
          {isAdmin && p.actions.includes('deploy') && (
            <button className="link" disabled={busy} onClick={() => act('deploy')}>Разгърни…</button>
          )}
        </p>
      )}

      {!empty && (
        <dl className="facts">
          <dt>Версия</dt><dd>{p.version ?? '—'}</dd>
          <dt>Аларми (24 ч)</dt><dd className={p.open_alarms ? 'alarm' : ''}>{p.open_alarms}</dd>
          <dt>Инстанции</dt>
          <dd>{p.instances.map((s) => `${s.instance} (${s.deploy_mode === 'managed' ? 'в стека' : 'свързан'}, ${ago(s.last_seen)})`).join(' · ') || '—'}</dd>
          <dt>Последно събитие</dt>
          <dd>{p.last_event ? <>{fmtDateTime(p.last_event.ts)} · <span className={`sev sev-${p.last_event.severity}`}>{p.last_event.kind}</span>{p.last_event.title ? ` — ${p.last_event.title}` : ''}</> : 'няма'}</dd>
        </dl>
      )}
      {p.note && !empty && <p className="muted">{p.note}</p>}
      {p.reasons.length > 0 && !empty && (
        <ul className="reasons">{p.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
      )}

      <div className="buttons">
        {p.actions.includes('open') && p.links.ui && !empty && (
          <a className="btn primary" href={p.links.ui} target="_blank" rel="noopener noreferrer">Отвори</a>
        )}
        {isAdmin && p.actions.includes('deploy') && !empty && (
          <button className="btn" disabled={busy} onClick={() => act('deploy')}>Разгърни</button>
        )}
        {isAdmin && p.actions.includes('stop') && (
          <button className="btn" disabled={busy} onClick={() => act('stop')}>Спри</button>
        )}
        {isAdmin && p.actions.includes('restart') && (
          <button className="btn" disabled={busy} onClick={() => act('restart')}>Рестарт</button>
        )}
        {isAdmin && p.actions.includes('connect') && !empty && (
          <button className="btn" onClick={() => setConnectOpen((v) => !v)}>Свържи</button>
        )}
        {isAdmin && p.actions.includes('disconnect') && (
          <button className="btn ghost" onClick={forget}>Забрави</button>
        )}
      </div>

      {showJob && job && (
        <div className={`job job-${job.state}`}>
          <b>{ACTION_WORD[job.action] ?? job.action}: {JOB_WORD[job.state] ?? job.state}</b>
          {job.state === 'manual' && job.manual_cmd && (
            <><p>Deployer-ът не работи — направи го ръчно:</p><code className="cmd">{job.manual_cmd}</code></>
          )}
          {job.error && job.state !== 'manual' && <p>{job.error}</p>}
          {job.progress.length > 0 && <code className="cmd">{job.progress.slice(-4).map((l) => l.line).join('\n')}</code>}
        </div>
      )}
      {msg && <p className="msg">{msg}</p>}
      {connectOpen && <ConnectForm product={p} onDone={() => { setConnectOpen(false); onChanged() }} />}
    </article>
  )
}

function ConnectForm({ product, onDone }: { product: Product; onDone: () => void }) {
  const [url, setUrl] = useState('')
  const [token, setToken] = useState('')
  const [instance, setInstance] = useState('main')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try {
      await api('/v1/center/services', {
        method: 'POST',
        body: JSON.stringify({ product: product.key, url, token: token || null, instance }),
      })
      onDone()
    } catch (e2) {
      setErr(e2 instanceof ApiError ? e2.message : String(e2))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form className="connect" onSubmit={submit}>
      <h4>Свържи {product.name}, инсталиран отделно</h4>
      <label>Адрес (URL)
        <input required placeholder="http://192.168.1.20:8080" value={url} onChange={(e) => setUrl(e.target.value)} />
      </label>
      <label>API токен (по желание)
        <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
      </label>
      <label>Инстанция
        <input value={instance} onChange={(e) => setInstance(e.target.value)} />
      </label>
      <p className="muted">Центърът веднага проверява <code>{'<URL>'}/api/health</code> с токена. Токенът се пази шифрован.</p>
      {err && <p className="alert">{err}</p>}
      <div className="buttons">
        <button className="btn primary" disabled={busy}>{busy ? 'Проверка…' : 'Провери и свържи'}</button>
        <button type="button" className="btn ghost" onClick={onDone}>Откажи</button>
      </div>
    </form>
  )
}

function Timeline({ products }: { products: string[] }) {
  const [product, setProduct] = useState('')
  const [severity, setSeverity] = useState('')
  const [hours, setHours] = useState(24)
  const [events, setEvents] = useState<NmEvent[] | null>(null)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    const load = () => {
      const q = new URLSearchParams({ hours: String(hours), limit: '200' })
      if (product) q.set('product', product)
      if (severity) q.set('severity', severity)
      api<NmEvent[]>(`/v1/center/events?${q}`)
        .then((d) => { if (alive) { setEvents(d); setErr(null) } })
        .catch((e) => { if (alive) setErr(String(e?.message ?? e)) })
    }
    load()
    const t = setInterval(load, REFRESH_MS)
    return () => { alive = false; clearInterval(t) }
  }, [product, severity, hours])

  const opts = Array.from(new Set([...products, 'center']))
  return (
    <section className="card">
      <h2 className="section-title">Времева линия</h2>
      <div className="filters">
        <label>Продукт
          <select value={product} onChange={(e) => setProduct(e.target.value)}>
            <option value="">всички</option>
            {opts.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label>Тежест (поне)
          <select value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="">всички</option>
            <option value="warn">внимание</option>
            <option value="critical">критично</option>
          </select>
        </label>
        <label>Период
          <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            <option value={1}>1 час</option>
            <option value={24}>24 часа</option>
            <option value={168}>7 дни</option>
            <option value={720}>30 дни</option>
          </select>
        </label>
      </div>
      {err && <p className="alert">{err}</p>}
      {events === null ? <p className="muted">Зареждане…</p> : events.length === 0 ? (
        <p className="empty">Няма събития за избрания период. Продуктите публикуват в <code>nm/&lt;продукт&gt;/&lt;инстанция&gt;/events/…</code></p>
      ) : (
        <ul className="timeline">
          {events.map((e) => (
            <li key={e.id}>
              <span className="t">{fmtDateTime(e.ts)}</span>
              <span className="prod">{e.product}/{e.instance}</span>
              <span className={`sev sev-${e.severity}`}>{SEV_WORD[e.severity] ?? e.severity}</span>
              <span className="kind">{e.kind}</span>
              <span className="title">{e.title ?? ''}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Jobs({ jobs, isAdmin, onChanged }: { jobs: Job[]; isAdmin: boolean; onChanged: () => void }) {
  const cancel = async (id: string) => {
    try {
      await api(`/v1/center/jobs/${id}/cancel`, { method: 'POST' })
      onChanged()
    } catch { /* показва се при следващото опресняване */ }
  }
  return (
    <section className="card">
      <h2 className="section-title">Заявки за разгръщане</h2>
      {jobs.length === 0 ? <p className="empty">Още няма заявки.</p> : (
        <table className="jobs">
          <thead><tr><th>Кога</th><th>Продукт</th><th>Действие</th><th>Състояние</th><th>Кой</th><th /></tr></thead>
          <tbody>
            {jobs.map((j) => (
              <tr key={j.id}>
                <td>{fmtDateTime(j.created_at)}</td>
                <td>{j.product}</td>
                <td>{ACTION_WORD[j.action] ?? j.action}</td>
                <td>
                  <span className={`pill job-pill-${j.state}`}>{JOB_WORD[j.state] ?? j.state}</span>
                  {j.state === 'manual' && j.manual_cmd && <code className="cmd small">{j.manual_cmd}</code>}
                  {j.error && j.state === 'failed' && <div className="muted">{j.error}</div>}
                </td>
                <td>{j.requested_by ?? '—'}</td>
                <td>{isAdmin && (j.state === 'queued' || j.state === 'manual') && (
                  <button className="btn ghost small" onClick={() => cancel(j.id)}>Откажи</button>
                )}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
