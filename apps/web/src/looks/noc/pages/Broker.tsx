/* Брокер (NOC): жива скорост на съобщенията, слушатели, клиенти и абонаменти в 3 изгледа (таблица · групи по потребител · дърво на темите), тестова публикация. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../../api'
import { VizSwitch } from '../../../components/kit'
import { useToast } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Card, PageTitle } from '../kit'
import { Spark, num } from '../viz'
import { ServicesBar } from '../../_shared/mon/Services'
import { AccountsTable } from '../../_shared/net/Accounts'
import { useConfirm } from '../../_shared/admin/common'
import { HelpQ } from '../../_shared/help'

type Status = { node_up?: boolean; connections: number; topics: number; subscriptions: number; received_msg_rate: number; sent_msg_rate: number; retained_msg_count: number
  listeners: { id: string; running: boolean; bind: string; current_connections: number }[] }
type Client = { client_id: string; username: string | null; ip: string; connected: boolean; connected_at: string; subscriptions_count: number }
type Sub = { client_id: string; topic: string; qos: number }

export default function NocBroker({ me }: PageProps) {
  useLang()
  const toast = useToast()
  const { ask, dialog } = useConfirm()
  const st = useLive<Status>('/v1/broker/status', { interval: 4000 })
  const cl = useLive<Client[]>('/v1/broker/clients', { interval: 6000 })
  const sb = useLive<Sub[]>('/v1/broker/subscriptions', { interval: 8000 })
  const hist = useRef<{ r: number[]; s: number[] }>({ r: [], s: [] })
  const [, bump] = useState(0)
  useEffect(() => { if (st.data) { hist.current.r = [...hist.current.r, st.data.received_msg_rate].slice(-60); hist.current.s = [...hist.current.s, st.data.sent_msg_rate].slice(-60); bump((x) => x + 1) } }, [st.data])
  const [tech, setTech] = useState(false)
  const ok = can(me.perms, 'broker', 'operate')
  const clients = cl.data ?? [], subs = sb.data ?? []
  const byUser = useMemo(() => { const m = new Map<string, Client[]>(); clients.forEach((c) => { const k = c.username ?? '—'; m.set(k, [...(m.get(k) ?? []), c]) }); return [...m.entries()].sort((a, b) => b[1].length - a[1].length) }, [clients])
  const tree = useMemo(() => { const m = new Map<string, number>(); subs.forEach((s) => { const k = s.topic.split('/').slice(0, 3).join('/') + (s.topic.split('/').length > 3 ? '/…' : ''); m.set(k, (m.get(k) ?? 0) + 1) }); return [...m.entries()].sort((a, b) => b[1] - a[1]) }, [subs])
  const kick = async (c: Client) => { if (!(await ask(t('noc.brk.kick_confirm', { c: c.client_id })))) return; try { await api(`/v1/broker/clients/${encodeURIComponent(c.client_id)}`, { method: 'DELETE' }); await cl.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  const s = st.data
  const treeMax = Math.max(1, ...tree.map((x) => x[1]))
  return (
    <div className="noc-col">
      <PageTitle title={t('nav.broker')} sub={t('noc.brk.sub')} />
      <ServicesBar me={me} />
      <Card title={t('nt.acc.title')} sub={t('nt.acc.sub')} hint={t('h.broker.creds')}><AccountsTable me={me} /></Card>
      <Card title={t('nt.brk.flow')} sub={s ? t('nt.brk.flow_sub', { c: s.connections, r: num(s.retained_msg_count) }) : ''}>
        <div className="noc-grid noc-g2">
          <div><b className="noc-dim">{t('noc.brk.in')} · {num(s?.received_msg_rate, 1)}/{t('noc.sec')}</b><Spark values={hist.current.r.length ? hist.current.r : [0]} w={820} h={110} /></div>
          <div><b className="noc-dim">{t('noc.brk.out')} · {num(s?.sent_msg_rate, 1)}/{t('noc.sec')}</b><Spark values={hist.current.s.length ? hist.current.s : [0]} w={820} h={110} color="var(--status-warning)" /></div>
        </div>
      </Card>
      <Card title={t('nt.brk.tech')} sub={t('nt.brk.tech_sub')} actions={<button type="button" className="noc-act" aria-expanded={tech} onClick={() => setTech(!tech)}>{t(tech ? 'nt.hide' : 'nt.show')}</button>}>{tech && <>
        <div className="nt-strip"><span><b>{s?.topics ?? '—'}</b> {t('noc.brk.topics')}<HelpQ text={t('nt.brk.topics_h')} /></span><span><b>{s?.subscriptions ?? '—'}</b> {t('noc.brk.subs')}<HelpQ text={t('noc.brk.subs_hint')} /></span><span><b>{num(s?.retained_msg_count)}</b> {t('noc.brk.retained')}</span></div>
        <Card title={t('noc.brk.clients')} sub={t('noc.brk.clients_sub')} hint={t('noc.brk.clients_hint')}>
          <VizSwitch id="noc-broker" views={[
            { id: 'table', label: t('noc.viz.table'), render: () => !clients.length ? <div className="noc-empty">{t('noc.brk.no_clients')}</div> : (
              <div className="noc-scroll"><table className="noc-table"><thead><tr><th>Client ID<HelpQ text={t('h.broker.client_id')} /></th><th>{t('noc.brk.user')}<HelpQ text={t('h.broker.user')} /></th><th>IP</th><th>{t('noc.brk.since')}</th><th className="r">{t('noc.brk.subs')}<HelpQ text={t('h.broker.client_subs')} /></th><th /></tr></thead>
                <tbody>{clients.map((c) => <tr key={c.client_id}><td className="noc-mono">{c.client_id}</td><td>{c.username ?? '—'}</td><td className="noc-mono">{c.ip}</td><td>{c.connected_at ? fmtDateTime(c.connected_at) : '—'}</td><td className="r">{c.subscriptions_count}</td>
                  <td className="r">{ok && <button type="button" className="noc-act noc-act--danger" onClick={() => kick(c)}>{t('noc.brk.kick')}</button>}</td></tr>)}</tbody></table></div>) },
            { id: 'users', label: t('noc.brk.v_users'), render: () => !byUser.length ? <div className="noc-empty">{t('noc.brk.no_clients')}</div> : (
              <div className="noc-tiles">{byUser.map(([u, L]) => <div key={u} className="noc-tile" style={{ ['--c' as any]: 'var(--accent-primary)' }}><div className="noc-tile__top"><strong>{u}</strong></div><div className="noc-tile__big"><b>{L.length}</b><span>{t('noc.brk.conn').toLowerCase()}</span></div><div className="noc-dim">{L.reduce((a, c) => a + c.subscriptions_count, 0)} {t('noc.brk.subs').toLowerCase()}</div></div>)}</div>) },
            { id: 'tree', label: t('noc.brk.v_tree'), render: () => !tree.length ? <div className="noc-empty">{t('noc.brk.no_subs')}</div> : (
              <div className="noc-bars">{tree.map(([k, n]) => <div key={k} className="noc-bars__row"><span className="noc-mono">{k}</span><div><i style={{ width: `${(n / treeMax) * 100}%` }} /></div><b>{n}</b></div>)}</div>) },
          ]} />
        </Card>
          <Card title={t('noc.brk.listeners')} sub={t('noc.brk.listeners_sub')} hint={t('h.broker.listeners')}>
            <table className="noc-table"><thead><tr><th>ID</th><th>{t('noc.brk.addr')}<HelpQ text={t('h.broker.addr')} /></th><th className="r">{t('noc.brk.conn')}<HelpQ text={t('h.broker.l_conn')} /></th><th>{t('noc.state')}</th></tr></thead>
              <tbody>{(s?.listeners ?? []).filter((l) => l.running).map((l) => <tr key={l.id}><td className="noc-mono">{l.id}</td><td className="noc-mono">{l.bind}</td><td className="r">{l.current_connections}</td><td>{l.running ? <span className="ok">● {t('noc.brk.running')}</span> : <span className="danger">● {t('noc.brk.stopped')}</span>}</td></tr>)}</tbody></table>
          </Card>
      </>}</Card>
      {dialog}
    </div>
  )
}
