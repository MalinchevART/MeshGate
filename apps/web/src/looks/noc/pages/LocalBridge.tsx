/* Етап 4 — локален суб-мост като точка: личен акаунт за всяко копие на MeshControl, Окото
 * или Вигито. Правата (кои канали пише, кои чете) живеят в брокера (ACL); тук се избират,
 * виждат се преди „Запази“ („Ще смениш X → Y“) и после се вижда, че са стигнали до брокера. */
import { can } from '../../../core/perms'
import { copyText } from '../../../core/copy'
import { useEffect, useRef, useState } from 'react'
import { api } from '../../../api'
import { Tip } from '../../../components/kit'
import { useToast } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Card } from '../kit'
import { HelpQ } from '../../_shared/help'
import { useConfirm } from '../../_shared/admin/common'
import { ago } from '../viz'
import { ChannelPicker } from './PointFilters'

type Meta = { products: { id: string; name: string }[]; max_write: number; max_read: number; known_channels: string[]; port: number }
type Account = {
  product: string; product_name: string; instance: string; level: number
  write_channels: string[]; read_channels: string[] | null; unknown_write: string[]
  acl: string[]; acl_rules: number; acl_applied_at: string | null; acl_error: string | null; password_set_at: string | null
  connected: boolean | null; host: string; port: number; username: string; own_topic: string
  max_write: number; max_read: number
}
type Created = { endpoint_id: string; password: string; host: string; port: number; username: string; own_topic: string }
type Change = { write_open: string[]; write_close: string[]; read?: string; read_open?: string[]; read_close?: string[]; warnings: string[]; acl_rules: number }

const opts = (all: string[], extra: string[] = []) =>
  [...extra.filter((c) => !all.includes(c)), ...all].map((c) => ({ channel: c, packets_24h: 0, known: all.includes(c) }))

function Copy({ v }: { v: string }) {
  const [ok, setOk] = useState(false)
  return (
    <button type="button" className="noc-act lb-copy" onClick={() => { void copyText(v).then(setOk) }}>
      {ok ? t('lb.copied') : t('lb.copy')}
    </button>
  )
}

function Rights({ meta, write, setWrite, read, setRead, extra }: {
  meta: { known: string[]; maxW: number; maxR: number }; write: string[]; setWrite: (v: string[]) => void
  read: string[] | null; setRead: (v: string[] | null) => void; extra?: string[]
}) {
  return (
    <>
      <div className="pf-step">
        <b>{t('lb.f.write')}<HelpQ text={t('lb.f.write_h', { n: meta.maxW })} /></b>
        <div className="pf-row">
          <ChannelPicker options={opts(meta.known, extra)} value={write} onChange={(v) => setWrite(v.slice(0, meta.maxW))} noCounts />
          {meta.known.length > 0 && <button type="button" className="noc-act" onClick={() => setWrite(meta.known.slice(0, meta.maxW))}>{t('lb.f.write_all_known')}</button>}
        </div>
        {write.length === 0 && <div className="pt-note">{t('lb.f.write_none')}</div>}
      </div>
      <div className="pf-step">
        <b>{t('lb.f.read')}<HelpQ text={t('lb.f.read_h', { n: meta.maxR })} /></b>
        <div className="pf-dirs" role="radiogroup" aria-label={t('lb.f.read')}>
          {([null, 'list'] as const).map((m) => {
            const on = m === null ? read === null : read !== null
            return (
              <button key={m ?? 'all'} type="button" role="radio" aria-checked={on} className={`pf-dirbtn ${on ? 'on' : ''}`}
                onClick={() => setRead(m === null ? null : (read ?? write.slice(0, meta.maxR)))}>
                <span className="pf-dirbtn__arrow">{m === null ? '∀' : '☰'}</span>
                <span><strong>{t(m === null ? 'lb.read.all' : 'lb.read.list')}</strong><small>{t(m === null ? 'lb.read.all_s' : 'lb.read.list_s', { n: meta.maxR })}</small></span>
              </button>)
          })}
        </div>
        {read !== null && (
          <div className="pf-row"><ChannelPicker options={opts(meta.known, extra)} value={read} onChange={(v) => setRead(v.slice(0, meta.maxR))} noCounts /></div>
        )}
      </div>
    </>
  )
}

function ChangeBox({ c }: { c: Change | null }) {
  if (!c) return null
  const lines: string[] = []
  if (c.write_open.length) lines.push(t('lb.chg.open', { c: c.write_open.join(', ') }))
  if (c.write_close.length) lines.push(t('lb.chg.close', { c: c.write_close.join(', ') }))
  if (c.read === 'all→list') lines.push(t('lb.chg.read_all_list'))
  if (c.read === 'list→all') lines.push(t('lb.chg.read_list_all'))
  if (c.read_open?.length) lines.push(t('lb.chg.read_open', { c: c.read_open.join(', ') }))
  if (c.read_close?.length) lines.push(t('lb.chg.read_close', { c: c.read_close.join(', ') }))
  return (
    <div className="pt-preview">
      <b>{t('lb.chg.title')}</b>
      {lines.length === 0 ? <span>{t('lb.chg.none')}</span> : lines.map((l) => <span key={l}>{l}</span>)}
      {c.warnings.includes('no_write') && <span className="pt-warn">{t('lb.chg.no_write')}</span>}
      <span>{t('lb.chg.rules', { n: c.acl_rules })}</span>
    </div>
  )
}

/** „＋ Локален мост“ — нов личен акаунт (администратор). Паролата се показва ВЕДНЪЖ. */
export function LocalBridgeNew({ onClose, product0 }: { onClose: () => void; product0?: string }) {
  useLang()
  const toast = useToast()
  const mq = useLive<Meta>('/v1/local-bridges/meta', { interval: 0 })
  const [product, setProduct] = useState(product0 && ['meshcontrol', 'mesheye', 'vigito'].includes(product0) ? product0 : 'meshcontrol')
  const [instance, setInstance] = useState('')
  const [write, setWrite] = useState<string[]>([])
  const [read, setRead] = useState<string[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<Created | null>(null)
  const m = mq.data
  const top = useRef<HTMLDivElement>(null)                 // дошъл от „Интеграции“: формата е под сгъвката, показва се сама
  const ready = !!m
  useEffect(() => { if (product0 && ready) top.current?.closest('section, .noc-card, .sp-panel')?.scrollIntoView({ block: 'start' }) }, [product0, ready])
  const inst = instance.trim().toLowerCase()
  const instOk = /^[a-z0-9][a-z0-9-]{0,23}$/.test(inst)
  const pname = m?.products.find((p) => p.id === product)?.name ?? product
  async function create() {
    setBusy(true)
    try {
      const r = await api<{ data: Created }>('/v1/local-bridges', { method: 'POST', body: JSON.stringify({ product, instance: inst, write_channels: write, read_channels: read }) })
      setDone(r.data)
    } catch (err: any) { toast.push('danger', err.message) } finally { setBusy(false) }
  }
  if (done) {
    return (
      <Card title={t('lb.done.title')} hint={t('lb.done.hint')}>
        <div className="lb-done">
          <p>{t('lb.done.steps', { p: pname })}</p>
          <div className="pt-fields">
            {([['lb.f.host', done.host], ['lb.f.port', String(done.port)], ['lb.f.username', done.username], ['lb.f.password', done.password]] as const).map(([k, v]) => (
              <div key={k} className="pt-f"><span>{t(k)}<HelpQ text={t(`${k}_h`)} /></span><b><code>{v}</code> <Copy v={v} /></b></div>
            ))}
          </div>
          <div className="pt-warn">{t('lb.done.once')}</div>
          <div className="pt-actions">
            <button type="button" className="noc-act noc-act--primary" onClick={() => navigate(`/points/${done.endpoint_id}`)}>{t('lb.open_point')}</button>
            <button type="button" className="noc-act" onClick={onClose}>{t('lb.close')}</button>
          </div>
        </div>
      </Card>
    )
  }
  return (
    <Card title={t('lb.new.title')} sub={t('lb.new.sub')} hint={t('lb.new.hint')}>
      {!m ? <div className="noc-empty">…</div> : (
        <div className="pf-build" ref={top}>
          <div className="pf-step">
            <b>{t('lb.f.product')}<HelpQ text={t('lb.f.product_h')} /></b>
            <div className="pf-row">{m.products.map((p) => (
              <button key={p.id} type="button" className={`pf-chip ${product === p.id ? 'on' : ''}`} onClick={() => setProduct(p.id)}>
                {p.name}<small>{t('lb.lv_default', { n: p.id === 'meshcontrol' ? 2 : 3 })}</small>
              </button>))}</div>
          </div>
          <div className="pf-step">
            <b>{t('lb.f.instance')}<HelpQ text={t('lb.f.instance_h')} /></b>
            <div className="pf-row">
              <input className="pf-in" value={instance} maxLength={24} placeholder={t('lb.f.instance_ph')} onChange={(e) => setInstance(e.target.value)} aria-label={t('lb.f.instance')} />
              {inst && <span className="pf-muted">{t('lb.f.username')}: <code>nm-{product}-{inst}</code></span>}
            </div>
            {inst && !instOk && <div className="pt-warn">{t('lb.f.instance_bad')}</div>}
          </div>
          <Rights meta={{ known: m.known_channels, maxW: m.max_write, maxR: m.max_read }} write={write} setWrite={setWrite} read={read} setRead={setRead} />
          <div className="pt-preview">
            <b>{t('lb.prev.title')}</b>
            <span>{t('lb.prev.create', { u: `nm-${product}-${inst || '…'}`, w: write.length ? write.join(', ') : t('lb.prev.none'), r: read === null ? t('lb.prev.all') : read.join(', ') || '—' })}</span>
            <span>{t('lb.prev.level', { n: product === 'meshcontrol' ? 2 : 3 })}</span>
          </div>
          <div className="pt-actions">
            <button type="button" className="noc-act noc-act--primary" disabled={busy || !instOk || (read !== null && read.length === 0)} onClick={() => void create()}>{t('lb.create')}</button>
            <button type="button" className="noc-act" onClick={onClose}>{t('lb.cancel')}</button>
          </div>
        </div>
      )}
    </Card>
  )
}

/** Картата „Акаунт и права“ на локален мост. */
export function LocalBridgeAccount({ id, me, personal, credential }: { id: string; me: PageProps['me']; personal: boolean; credential: string | null }) {
  useLang()
  const toast = useToast()
  const { ask, dialog } = useConfirm()
  const isAdmin = can(me.perms, 'accounts', 'configure')
  const q = useLive<Account>(personal ? `/v1/local-bridges/${encodeURIComponent(id)}/account` : null, { interval: 20_000 })
  const a = q.data
  const [write, setWrite] = useState<string[] | null>(null)
  const [read, setRead] = useState<string[] | null | undefined>(undefined)
  const [chg, setChg] = useState<Change | null>(null)
  const [busy, setBusy] = useState(false)
  const [pw, setPw] = useState<string | null>(null)
  const [showAcl, setShowAcl] = useState(false)
  const kq = useLive<Meta>(personal ? '/v1/local-bridges/meta' : null, { interval: 0 })
  const w = write ?? a?.write_channels ?? []
  const r = read === undefined ? (a?.read_channels ?? null) : read
  const dirty = !!a && (JSON.stringify(w) !== JSON.stringify(a.write_channels) || JSON.stringify(r) !== JSON.stringify(a.read_channels))
  useEffect(() => {
    if (!dirty) { setChg(null); return }
    let live = true
    api<{ data: Change }>(`/v1/local-bridges/${encodeURIComponent(id)}/account/preview`, { method: 'POST', body: JSON.stringify({ write_channels: w, read_channels: r }) })
      .then((x) => { if (live) setChg(x.data) }).catch(() => { if (live) setChg(null) })
    return () => { live = false }
  }, [dirty, JSON.stringify(w), JSON.stringify(r), id])  // eslint-disable-line react-hooks/exhaustive-deps
  if (!personal) {
    return <Card id="lb-account" title={t('lb.acc.title')} hint={t('lb.acc.hint')}><div className="pt-note">{t('lb.acc.common', { u: credential ?? '?' })}</div></Card>
  }
  async function call(path: string, method: string, body?: object, ok?: string) {
    setBusy(true)
    try {
      const x = await api<{ data: any }>(`/v1/local-bridges/${encodeURIComponent(id)}/account${path}`, { method, body: body ? JSON.stringify(body) : undefined })
      if (ok) toast.push('success', ok)
      await q.refresh()
      return x.data
    } catch (err: any) { toast.push('danger', err.message); return null } finally { setBusy(false) }
  }
  if (!a) return <Card id="lb-account" title={t('lb.acc.title')} hint={t('lb.acc.hint')}><div className="noc-empty">{q.error ? q.error.message : '…'}</div></Card>
  const conn = a.connected == null ? 'unknown' : a.connected ? 'live' : 'silent'
  return (
    <Card id="lb-account" title={t('lb.acc.title')} sub={t('lb.acc.sub')} hint={t('lb.acc.hint')}>
      <div className="pt-fields">
        <div className="pt-f"><span>{t('lb.f.username')}<HelpQ text={t('lb.f.username_h')} /></span><b><code>{a.username}</code></b></div>
        <div className="pt-f"><span>{t('lb.acc.conn')}<HelpQ text={t('lb.acc.conn_h')} /></span><b><span className={`pt-st pt-st--${conn}`}>{t(`lb.acc.${conn}`)}</span></b></div>
        <div className="pt-f"><span>{t('lb.acc.broker')}<HelpQ text={t('lb.acc.broker_h')} /></span><b>
          {a.acl_error ? <span className="pt-warn">{t('lb.acc.error', { e: a.acl_error })}</span>
            : a.acl_applied_at ? t('lb.acc.applied', { a: ago(a.acl_applied_at) }) : t('pt.na')}
        </b></div>
        <div className="pt-f"><span>{t('lb.acc.pw_label')}<HelpQ text={t('lb.acc.pw_h')} /></span><b>{a.password_set_at ? ago(a.password_set_at) : t('pt.na')}</b></div>
      </div>
      {a.unknown_write.length > 0 && <div className="pt-warn">{t('lb.acc.unknown_w', { c: a.unknown_write.join(', ') })}</div>}
      {isAdmin ? (
        <div className="pf-build">
          <Rights meta={{ known: kq.data?.known_channels ?? [], maxW: a.max_write, maxR: a.max_read }} write={w} setWrite={setWrite}
            read={r} setRead={setRead} extra={[...a.write_channels, ...(a.read_channels ?? [])]} />
          <ChangeBox c={chg} />
          <div className="pt-actions">
            <button type="button" className="noc-act noc-act--primary" disabled={busy || !dirty || (r !== null && r.length === 0)}
              onClick={async () => { if (await call('', 'PUT', { write_channels: w, read_channels: r }, t('lb.acc.saved'))) { setWrite(null); setRead(undefined) } }}>{t('lb.acc.save')}</button>
            {dirty && <button type="button" className="noc-act" disabled={busy} onClick={() => { setWrite(null); setRead(undefined) }}>{t('lb.cancel')}</button>}
            <span className="noc-sp" />
            <Tip text={t('lb.acc.reapply_h')}><button type="button" className="noc-act" disabled={busy} onClick={() => void call('/apply', 'POST', undefined, t('lb.acc.saved'))}>{t('lb.acc.reapply')}</button></Tip>
            <Tip text={t('lb.acc.pw_h')}><button type="button" className="noc-act" disabled={busy}
              onClick={async () => { if (await ask(t('lb.acc.pw_confirm'))) { const d = await call('/password', 'POST'); if (d) setPw(d.password) } }}>{t('lb.acc.pw')}</button></Tip>
          </div>
          {pw && (
            <div className="pt-preview">
              <b>{t('lb.acc.pw_new')}</b>
              <span><code>{pw}</code> <Copy v={pw} /></span>
              <span className="pt-warn">{t('lb.done.once')}</span>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="pt-fields">
            <div className="pt-f"><span>{t('lb.f.write')}<HelpQ text={t('lb.f.write_h', { n: a.max_write })} /></span><b>{a.write_channels.join(', ') || t('lb.prev.none')}</b></div>
            <div className="pt-f"><span>{t('lb.f.read')}<HelpQ text={t('lb.f.read_h', { n: a.max_read })} /></span><b>{a.read_channels === null ? t('lb.prev.all') : a.read_channels.join(', ')}</b></div>
          </div>
          <div className="pt-note">{t('lb.acc.ro')}</div>
        </>
      )}
      <button type="button" className="noc-link lb-acl-btn" onClick={() => setShowAcl(!showAcl)} aria-expanded={showAcl}>
        {t('lb.acc.acl', { n: a.acl_rules })} {showAcl ? '▴' : '▾'}
      </button><HelpQ text={t('lb.acc.acl_h')} />
      {showAcl && <pre className="lb-acl">{a.acl.join('\n')}</pre>}
      {dialog}
    </Card>
  )
}
