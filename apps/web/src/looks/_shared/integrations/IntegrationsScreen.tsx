/* Интеграции — ЕДИН екран за NOC и Метро, с четири страници (маршрути int-*): Хъб · Съветници · Мостове и канали ·
 * Ключове (API). Home Assistant (int-ha) се рисува пак оттук, но стои в „Автоматизация“ до n8n и Grafana. Мястото, където администраторът вижда какво още не е свързано. Рамката (карта, заглавие) идва от облика през `ui`. */
import { useEffect, useState } from 'react'
import type { ComponentType, ReactNode } from 'react'
import { Glyph, Tip } from '../../../components/kit'
import BridgeCreate from '../../../components/BridgeCreate'
import ContractTable from '../../../components/ContractTable'
import ExtTokensPanel from '../../../components/ExtTokensPanel'
import { entityColor } from '../../../core/colors'
import { useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link, navigate, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { Bridge } from '../../noc/data'
import type { PageProps } from '../../types'
import { ROUTES } from '../../../core/routes'
import { num, short } from '../pano/util'
import type { Overview } from './catalog'
import HomeAssistant from './HomeAssistant'
import Hub from './Hub'
import Setup from './Setup'
import { HelpQ } from '../help'
import './integrations.css'
import './hub.css'

export interface ItUi {
  Panel: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode; className?: string; hint?: string; children?: ReactNode }>
  Head: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode }>
}

type Facets = { total: number; types: { type: string; count: number }[]; channels: { channel: string; count: number }[] }
type Chan = { id: string; name: string; kind: string; enabled: boolean }
const TABS = [['integrations', '/integrations', 'nav.integrations'], ['int-setup', '/integrations/setup', 'nav.int_setup'], ['int-bridges', '/integrations/bridges', 'nav.int_bridges'],
  ['int-keys', '/integrations/keys', 'nav.int_keys']] as const
// старите връзки /integrations?tab=… водят в новите страници
const OLD: Record<string, string> = { bridges: '/integrations/bridges', ha: '/automation/home-assistant', data: '/automation/home-assistant', wiz: '/integrations/setup', keys: '/integrations/keys' }

export default function IntegrationsScreen({ me, ui, variant, route }: PageProps & { ui: ItUi; variant: 'noc' | 'sp' }) {
  useLang()
  const { Panel, Head } = ui
  const id = route.id
  const want = useRoute().query.get('tab')
  useEffect(() => { if (want && OLD[want]) navigate(OLD[want], { replace: true }) }, [want])
  const [add, setAdd] = useState(false)
  const o = useLive<Overview>('/v1/integrations/overview', { interval: 10_000 })
  const fac = useLive<Facets>(id === 'integrations' ? '/v1/packets/facets?hours=24' : null, { interval: 20_000 })
  const br = useLive<Bridge[]>(id === 'int-bridges' ? '/v1/bridges' : null, { interval: 10_000 })
  const seesNotify = can(me.perms, 'automation')
  const ch = useLive<Chan[]>(id === 'int-bridges' && seesNotify ? '/v1/notifications' : null, { interval: 20_000 })
  const bridges = br.data ?? [], chans = ch.data ?? []
  const channels = fac.data?.channels ?? []
  const maxCh = Math.max(1, ...channels.map((c) => c.count))
  const canBr = can(me.perms, 'bridges', 'configure')

  const live = (
    <Panel title={t('noc.int.live')} sub={t('noc.int.live_sub')} hint={t('noc.int.live_hint')} className="itg-live">
      {!channels.length ? <div className="itg-empty">{t('noc.int.no_traffic')}</div> : (
        <div className="itg-bars">{channels.slice(0, 12).map((c) => (
          <Tip key={c.channel} text={t('itg.ch_hint', { c: c.channel, n: num(c.count) })}>
            <div className="itg-bars__r"><span>#{c.channel}</span><div><i style={{ width: `${Math.max(2, (c.count / maxCh) * 100)}%`, background: entityColor('channel', c.channel) }} /></div><b>{short(c.count)}</b></div>
          </Tip>))}</div>)}
    </Panel>
  )
  const bridgeTbl = (
    <Panel title={t('noc.int.bridges_title')} sub={t('noc.int.bridges_sub')}>
      {!bridges.length ? <div className="itg-empty">{t('itg.no_bridges')}</div> : (
        <div className="itg-scroll"><table className="itg-table"><thead><tr><th>{t('noc.bridge')}</th><th>{t('noc.state')}</th><th>{t('noc.role')}<HelpQ text={t('h.integrations.role')} /></th><th>{t('noc.direction')}<HelpQ text={t('h.integrations.direction')} /></th><th>{t('noc.bridge.remote')}</th><th>{t('noc.int.err')}</th></tr></thead>
          <tbody>{bridges.map((b) => <tr className="sp-go" key={b.id} onClick={() => navigate(`/bridges/${b.id}`)}>
            <td><span className="itg-bn" style={{ ['--c' as any]: entityColor('bridge', b.id) }}><i />{b.name}</span></td>
            <td><Glyph id={b.health === 'up' ? 'online' : b.health === 'down' ? 'offline' : 'unknown'} /> {t(`noc.health.${b.health}`)}{!b.enabled && <span className="itg-dim"> · {t('noc.off')}</span>}</td>
            <td>{b.role ? t(`noc.role.${b.role}`) : '—'}</td><td>{t(`noc.dir.${b.direction}`)}</td><td className="itg-mono">{b.remote_host}</td><td className="itg-dim">{b.last_error ?? '—'}</td></tr>)}</tbody></table></div>)}
    </Panel>
  )
  const chanTbl = (
    <Panel title={<>{t('noc.int.chans')}<HelpQ text={t('h.integrations.chans')} /></>} sub={t('noc.int.chans_sub')}>
      {!chans.length ? <div className="itg-empty">{t('itg.no_chans')}</div> : (
        <div className="itg-scroll"><table className="itg-table"><thead><tr><th>{t('noc.int.name')}</th><th>{t('noc.int.kind')}</th><th>{t('noc.state')}</th></tr></thead>
          <tbody>{chans.map((c) => <tr className="sp-go" key={c.id} onClick={() => navigate('/automation#notify')}><td>{c.name}</td><td>{c.kind}</td><td>{c.enabled ? <span className="itg-ok">● {t('noc.int.on')}</span> : <span className="itg-dim">○ {t('noc.int.off')}</span>}</td></tr>)}</tbody></table></div>)}
    </Panel>
  )

  return (
    <div className={`itg itg--${variant}`}>
      {id === 'int-ha' ? <Head title={t('nav.int_ha')} sub={t('ihx.sub')} actions={<Link to="/automation" className="ui-btn">← {t('nav.automation')}</Link>} /> : <Head title={t('nav.group.integrations')} sub={t('itg.sub')} />}
      {id !== 'int-ha' && <nav className={variant === 'noc' ? 'noc-tabs' : 'sp-tabs'} aria-label={t('nav.group.integrations')}>
        {TABS.filter(([rid]) => can(me.perms, ROUTES.find((r) => r.id === rid)?.module)).map(([rid, path, key]) => <Link key={rid} to={path} className={rid === id ? 'on' : ''} aria-current={rid === id ? 'page' : undefined}>{t(key)}</Link>)}
      </nav>}
      {(id === 'integrations' || id === 'int-setup') && !o.data && <Panel title={t('nav.group.integrations')}><p>{o.error ? o.error.message : t('ui.loading')}</p></Panel>}
      {id === 'integrations' && o.data && <><Panel title={t('nx2.int.map')} sub={t('itx.h.sub')}><Hub o={o.data} me={me} /></Panel>{can(me.perms, 'packets') && live}</>}
      {id === 'int-setup' && o.data && <Setup o={o.data} me={me} Panel={Panel} />}
      {id === 'int-bridges' && <>
        {canBr && <div className="its-add"><button type="button" className={`ui-btn${add ? '' : ' ui-btn--go'}`} aria-expanded={add} onClick={() => setAdd(!add)}>{add ? t('br.add_close') : `+ ${t('itx.add_bridge')}`}</button></div>}
        {add && canBr && <Panel title={t('br.add')} sub={t('brc.sub')} hint={t('brc.hint')}><BridgeCreate onCreated={() => void br.refresh()} /></Panel>}
        <div className="itg-two">{bridgeTbl}{seesNotify && chanTbl}</div></>}
      {id === 'int-ha' && <HomeAssistant perms={me.perms} Panel={Panel} />}
      {id === 'int-keys' && <>
        <Panel title={<>{t('noc.int.tokens')}<HelpQ text={t('h.integrations.tokens')} /></>} sub={t('noc.int.tokens_sub')}><ExtTokensPanel /></Panel>
        <Panel title={t('contract.title')} sub={t('contract.sub')}><ContractTable /></Panel></>}
    </div>
  )
}
