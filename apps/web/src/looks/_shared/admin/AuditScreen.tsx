/* Одит (NOC и Метро). Търсене на три стъпки: група → човек → вид; ред с клик показва какво точно е било и какво е станало. */
import { useEffect, useState } from 'react'
import { api } from '../../../api'
import { Glyph } from '../../../components/kit'
import { actName } from '../../../core/actions'
import { useLive } from '../../../core/live'
import { fmtDateTime, hasKey, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../help'
import type { ItUi } from '../integrations/IntegrationsScreen'
import { useDo } from './common'
import { leaves, levelOf } from './rights'
import { useWhy } from './why'
import './screens.css'

type Item = { id: number; ts: string; username: string | null; role: string; action: string; entity: string | null; entity_id: string | null; details: Record<string, unknown>; ip: string | null; reason: string | null; tier: number; changes: number }
type Diff = { table: string; row: string | null; label: string | null; op: 'insert' | 'update' | 'delete'; before: Record<string, unknown>; after: Record<string, unknown> }
type Person = { username: string | null; n: number; last: string; kinds: Record<string, number> }
type People = { kinds: string[]; groups: { group: string; n: number; people: Person[] }[] }
const DAYS = [1, 7, 30, 90, 365] as const
const PAGE = 100

const val = (v: unknown): string => v === undefined || v === null ? '—' : typeof v === 'boolean' ? t(v ? 'adx.yes' : 'adx.no') : typeof v === 'string' ? v || '„“' : JSON.stringify(v)
const field = (p: string): string => { const last = p.split('.').pop()!; const k = `adx.f.${last}`; return hasKey(k) ? t(k) : p }

function Changes({ d, it }: { d: Diff; it: Item }) {
  const b = { ...d.before }, a = { ...d.after }
  // правата се четат като нива по екрани, не като списъци с думи
  const rights = it.action === 'user.rights' && d.table === 'users' && !!it.details.after     // акаунт без свои права следва ролята: сравняваме истинските нива
  if (rights) { b.perms = it.details.before; a.perms = it.details.after }
  const rows = leaves(b.value ?? b, a.value ?? a).flatMap((l) => {
    const m = /^perms(?:\.(\w+))?$/.exec(l.path)
    if (!m) return [l]
    if (rights) return [{ ...l, path: t(`admin.mod.${m[1]}`) }]
    if (!m[1]) return [{ ...l, path: 'perms', before: l.before ?? t('adx.a_role_rights'), after: l.after ?? t('adx.a_role_rights') }]
    return [{ path: t(`admin.mod.${m[1]}`), before: levelOf(l.before as string[]), after: levelOf(l.after as string[]) }]
  })
  const tk = `adx.t.${d.table}`
  return (
    <div className="adx-diff">
      <h4>{hasKey(tk) ? t(tk) : d.table}: {d.label ?? d.row} <span className={`adx-op adx-op--${d.op}`}>{t(`adx.op.${d.op}`)}</span></h4>
      <table className="adx-tbl"><thead><tr><th>{t('adx.a_field')}</th><th>{t('adx.a_before')}</th><th>{t('adx.a_after')}</th></tr></thead>
        <tbody>{rows.map((l) => <tr key={l.path}><td>{field(l.path)}</td><td className="was">{val(l.before)}</td><td className="now">{val(l.after)}</td></tr>)}</tbody></table>
    </div>)
}

function Detail({ it }: { it: Item }) {
  const [d, setD] = useState<Diff[] | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => { let off = false; api<{ diff: Diff[] }>(`/v1/admin/audit/${it.id}`).then((r) => { if (!off) setD(r.diff) }).catch((e) => { if (!off) setErr(String(e.message)) }); return () => { off = true } }, [it.id])
  const more = it.action === 'user.rights' ? [] : leaves({}, it.details)
  return (
    <div className="adx-detail">
      <dl>
        <div><dt>{t('adx.a_who')}</dt><dd>{it.username ?? t('adx.g.system')} · {t(`adx.g1.${it.role}`)}</dd></div>
        <div><dt>{t('adx.a_when')}</dt><dd>{fmtDateTime(it.ts)}</dd></div>
        <div><dt>{t('adx.a_ip')}</dt><dd className="adx-mono">{it.ip ?? '—'}</dd></div>
        <div><dt>{t('adx.a_keep')}</dt><dd>{t(`adx.tier.${it.tier}`)}</dd></div>
        {it.reason && <div className="wide"><dt>{t('adx.a_why')}</dt><dd>{it.reason}</dd></div>}
      </dl>
      {err && <p className="adx-warn">{err}</p>}
      {!d && !err && <p className="adx-dim">{t('ui.loading')}</p>}
      {d?.map((x, i) => <Changes key={i} d={x} it={it} />)}
      {d && !d.length && <p className="adx-dim">{t(it.ip || it.changes ? 'adx.a_nochange' : 'adx.a_old')}</p>}
      {!!more.length && <details><summary>{t('adx.a_more')}</summary><table className="adx-tbl"><tbody>{more.map((l) => <tr key={l.path}><td>{field(l.path)}</td><td>{val(l.after)}</td></tr>)}</tbody></table></details>}
    </div>)
}

export default function AuditScreen({ me, ui }: PageProps & { ui: Pick<ItUi, 'Panel'> }) {
  const lang = useLang()
  const { Panel } = ui
  const run = useDo()
  const { askWhy, whyDialog } = useWhy()
  const [days, setDays] = useState<number>(30)
  const [group, setGroup] = useState('')
  const [who, setWho] = useState<string | null>(null)      // null = всички; '' = без име
  const [kind, setKind] = useState('')
  const [q, setQ] = useState('')
  const [open, setOpen] = useState<number | null>(null)
  const [n, setN] = useState(PAGE)
  const [from, setFrom] = useState(() => Date.now())       // прозорецът се брои от отварянето: иначе заявката се сменя всяка секунда
  useEffect(() => { setN(PAGE); setOpen(null); setFrom(Date.now()) }, [days, group, who, kind, q])
  const ppl = useLive<People>(`/v1/admin/audit/people?days=${days}`, { interval: 30_000 })
  const ok = useLive<{ ok: boolean; total: number; broken_at: number | null }>('/v1/admin/audit/verify', { interval: 120_000 }).data
  const qs = new URLSearchParams({ since: new Date(from - days * 864e5).toISOString() })
  if (group) qs.set('group', group)
  if (who) qs.set('username', who)
  if (kind) qs.set('kind', kind)
  if (q.trim()) qs.set('q', q.trim())
  const au = useLive<{ total: number; items: Item[] }>(`/v1/admin/audit?${qs}&limit=${n}`, { interval: 15_000 })
  const groups = (ppl.data?.groups ?? []).filter((g) => g.n > 0)
  const people = groups.filter((g) => !group || g.group === group).flatMap((g) => g.people)
  const merged = [...people.reduce((m, p) => { const o = m.get(p.username ?? ''); m.set(p.username ?? '', o ? { ...o, n: o.n + p.n, kinds: Object.fromEntries([...Object.keys(o.kinds), ...Object.keys(p.kinds)].map((k) => [k, (o.kinds[k] ?? 0) + (p.kinds[k] ?? 0)])) } : p); return m }, new Map<string, Person>()).values()]
  const kinds = merged.filter((p) => who === null || (p.username ?? '') === who).reduce<Record<string, number>>((m, p) => { Object.entries(p.kinds).forEach(([k, v]) => { m[k] = (m[k] ?? 0) + v }); return m }, {})
  const items = au.data?.items ?? [], total = au.data?.total ?? 0

  async function purge() {
    const reason = await askWhy(t('adx.a_purge'), <p>{t('adx.a_purge_x')}</p>)
    if (reason && await run(() => api('/v1/admin/audit/purge', { method: 'POST', body: JSON.stringify({ days: 90, reason }) }), t('adx.a_purged'))) { void au.refresh(); void ppl.refresh() }
  }
  const Pick = ({ on, go, children }: { on: boolean; go: () => void; children: React.ReactNode }) => <button type="button" className={on ? 'on' : ''} aria-pressed={on} onClick={go}>{children}</button>

  return (
    <div className="adx">
      {ok && <div className={`adx-chain${ok.ok ? '' : ' bad'}`} role="status"><Glyph id={ok.ok ? 'online' : 'offline'} /> {t(ok.ok ? 'adx.a_chain_ok' : 'adx.a_chain_bad', { n: ok.ok ? ok.total : ok.broken_at ?? 0 })}<HelpQ text={t('adx.a_chain_h')} /></div>}
      <Panel title={t('adx.a_find')} sub={t('adx.a_find_sub')}>
        <div className="adx-step"><b>1</b><span>{t('adx.a_group')}</span><div className="ui-tabs">
          <Pick on={!group} go={() => { setGroup(''); setWho(null) }}>{t('adx.a_all')}</Pick>
          {groups.map((g) => <Pick key={g.group} on={group === g.group} go={() => { setGroup(g.group); setWho(null) }}>{t(`adx.g.${g.group}`)} · {g.n}</Pick>)}</div></div>
        <div className="adx-step"><b>2</b><span>{t('adx.a_person')}</span><div className="ui-tabs">
          <Pick on={who === null} go={() => setWho(null)}>{t('adx.a_everyone')}</Pick>
          {merged.filter((p) => p.username).slice(0, 40).map((p) => <Pick key={p.username} on={who === p.username} go={() => setWho(p.username)}>{p.username} · {p.n}</Pick>)}</div></div>
        <div className="adx-step"><b>3</b><span>{t('adx.a_kind')}</span><div className="ui-tabs">
          <Pick on={!kind} go={() => setKind('')}>{t('adx.a_everything')}</Pick>
          {(ppl.data?.kinds ?? []).filter((k) => kinds[k] || k === kind).map((k) => <Pick key={k} on={kind === k} go={() => setKind(k)}>{t(`adx.k.${k}`)} · {kinds[k] ?? 0}</Pick>)}</div></div>
        <div className="adx-step"><b>4</b><span>{t('adx.a_time')}</span><div className="ui-tabs">
          {DAYS.map((x) => <Pick key={x} on={days === x} go={() => setDays(x)}>{t(`adx.d${x}`)}</Pick>)}
          <input type="search" className="adx-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('adx.a_text')} aria-label={t('adx.a_text')} /></div></div>
      </Panel>
      <Panel title={t('adx.a_found', { n: total })} sub={t('adx.a_click')} actions={<div className="adx-acts">
        <a className="ui-btn" href={`/api/v1/admin/audit/export?${qs}`}>{t('admin.audit.export')}</a>
        {me.role === 'admin' && <button type="button" className="ui-btn" onClick={() => void purge()}>{t('adx.a_purge')}</button>}</div>}>
        {!items.length ? <p className="adx-dim">{au.data ? t('adx.a_none') : t('ui.loading')}</p> : (
          <ul className="adx-log">{items.map((x) => (
            <li key={x.id} className={open === x.id ? 'on' : ''}>
              <button type="button" className="adx-row" aria-expanded={open === x.id} onClick={() => setOpen(open === x.id ? null : x.id)}>
                <time>{fmtDateTime(x.ts)}</time><b>{x.username ?? t('adx.g.system')}</b><span>{actName(x.action, lang)}</span><em>{x.entity_id}</em>
                <small>{x.changes ? t('adx.a_changes', { n: x.changes }) : ''}</small><i>{x.tier === 1 && <Glyph id="locked" />} {open === x.id ? '▴' : '▾'}</i>
              </button>
              {open === x.id && <Detail it={x} />}
            </li>))}</ul>)}
        {items.length < total && n < 500 && <button type="button" className="ui-btn" onClick={() => setN(n + PAGE)}>{t('adx.a_next')}</button>}
      </Panel>
      {whyDialog}
    </div>)
}
