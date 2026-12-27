/* Интеграции (общият екран looks/_shared/integrations) и Брокер като „възли на мрежата“: брокерът (клиенти, абонаменти, MQTT потребители). */
import { can } from '../../../core/perms'
import { ServicesBar } from '../../_shared/mon/Services'
import { AccountsTable } from '../../_shared/net/Accounts'
import { Glyph } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { t, useLang } from '../../../i18n'
import IntegrationsScreen from '../../_shared/integrations/IntegrationsScreen'
import type { ItUi } from '../../_shared/integrations/IntegrationsScreen'
import { useShell } from '../../shellContext'
import { HelpQ } from '../../_shared/help'
import type { PageProps } from '../../types'
import { Empty, Kpi, PageHead, Pill, SpPanel, ago, num } from '../kit'

export function SpIntegrations(p: PageProps) { return <IntegrationsScreen {...p} ui={ui} variant="sp" /> }
const ui: ItUi = { Panel: SpPanel, Head: PageHead }

type BStatus = { node_up: boolean; connections: number; topics: number; subscriptions: number; received_msg_rate: number; sent_msg_rate: number; retained_msg_count: number; listeners: { id: string; running: boolean; bind: string; current_connections: number }[] }
export function SpBroker() {
  useLang()
  const { me } = useShell()
  const st = useLive<BStatus>('/v1/broker/status', { interval: 5000 })
  const cl = useLive<{ client_id: string; username?: string; ip?: string; connected?: boolean }[]>('/v1/broker/clients', { interval: 8000 })
  const subs = useLive<{ client_id: string; topic: string; qos?: number }[]>('/v1/broker/subscriptions', { interval: 10_000 })
  const s = st.data
  return (
    <div className="sp-page"><PageHead kicker={t('sp.bro.kicker')} title={t('nav.broker')} sub={t('sp.bro.sub')} />
      <ServicesBar me={me} />
      <SpPanel title={t('nt.acc.title')} sub={t('nt.acc.sub')} hint={t('h.broker.creds')}><AccountsTable me={me} /></SpPanel>
      <div className="sp-kpis sp-kpis--5"><Kpi label={t('sp.bro.state')} value={s ? (s.node_up ? t('sp.health.up') : t('sp.health.down')) : '…'} color={s?.node_up ? 'var(--status-success)' : 'var(--status-danger)'} hint={t('sp.bro.state_h')} /><Kpi label={t('sp.bro.clients')} value={s?.connections ?? '…'} hint={t('sp.bro.clients_h')} /><Kpi label={t('sp.bro.subs')} value={s?.subscriptions ?? '…'} color="var(--cat-3)" hint={t('sp.bro.subs_h')} /><Kpi label={t('sp.bro.rate_in')} value={num(s?.received_msg_rate ?? 0)} unit="/s" color="var(--cat-4)" hint={t('sp.bro.in_h')} to="/packets" /><Kpi label={t('sp.bro.rate_out')} value={num(s?.sent_msg_rate ?? 0)} unit="/s" color="var(--cat-2)" hint={t('sp.bro.out_h')} /></div>
      <SpPanel title={<>{t('sp.bro.listeners')}<HelpQ text={t('h.broker.listeners_sp')} /></>}><div className="sp-chips">{(s?.listeners ?? []).filter((l) => l.running).map((l) => <Pill key={l.id} tone={l.running ? 'ok' : 'bad'}><Glyph id={l.running ? 'online' : 'offline'} /> {l.id} :{l.bind} · {l.current_connections}</Pill>)}</div></SpPanel>
      <div className="sp-cols">
        <SpPanel title={<>{t('sp.bro.clients')}<HelpQ text={t('h.broker.clients_sp')} /></>} className="sp-c6">{(cl.data ?? []).length === 0 ? <Empty>{t('sp.none')}</Empty> : <ul className="sp-evs">{cl.data!.slice(0, 15).map((c) => <li key={c.client_id}><b>{c.client_id}</b><span className="sp-dim">{c.username} {c.ip}</span></li>)}</ul>}</SpPanel>
        <SpPanel title={<>{t('sp.bro.subs')}<HelpQ text={t('h.broker.subs_sp')} /></>} className="sp-c6">{(subs.data ?? []).length === 0 ? <Empty>{t('sp.none')}</Empty> : <ul className="sp-evs">{subs.data!.slice(0, 15).map((c, i) => <li key={i}><b className="mono">{c.topic}</b><span className="sp-dim">{c.client_id}</span></li>)}</ul>}</SpPanel>
      </div>
    </div>
  )
}
