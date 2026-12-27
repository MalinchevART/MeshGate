import { lazy } from 'react'
import type { Look } from '../types'
import NocShell from './NocShell'
import NocDashboard from './pages/Dashboard'
import { NocBridge, NocBridges } from './pages/Bridges'
import { NocGateway, NocGateways } from './pages/Gateways'
import { NocPoint, NocPoints } from './pages/Points'
import { NocNode, NocNodes } from './pages/Nodes'
import NocZonesPage from './pages/Zones'
import NocPackets from './pages/Packets'
import NocAdmin from './pages/Admin'
import NocFilters from './pages/Filters'
import NocAutomation from './pages/Automation'
import NocMap from './pages/Map'
import NocIntegrations from './pages/Integrations'
import NocBroker from './pages/Broker'
import NocProfile from './pages/Profile'
import NocNmControl from './pages/NmControl'
import NocHelp from './pages/Help'
import NocWizard from './pages/Wizard'
import NocRouting from './pages/Routing'
import NocMonitor from './pages/Monitor'
import { NocAnomaly, NocGrafana, NocIncident, NocN8n } from './pages/Ops'
const StagePage = lazy(() => import('../_shared/LiveStage'))
import './noc.css'
import './monitor.css'

/** „NOC / Графики“ — център за операции + данни по Тъфти: пулс на мрежата с карфици, който филтрира всичко,
 *  топлинна карта ⇄ Sankey, хоризонтни графики, малки множества, стенен режим за телевизор. */
const noc: Look = {
  id: 'noc',
  name: { bg: 'NOC', en: 'NOC' },
  description: {
    bg: 'Център за операции: „Пулс на мрежата“ с карфици за събития филтрира всички панели; топлинна карта ⇄ Sankey, хоризонтни графики, малки множества; стенен режим за телевизор.',
    en: 'Operations centre: the “Network pulse” timeline with event pins filters every panel; heat map ⇄ Sankey, horizon charts, small multiples; a wall mode for a TV.',
  },
  Shell: NocShell,
  pages: {
    dashboard: NocDashboard, bridges: NocBridges, bridge: NocBridge, gateways: NocGateways, gateway: NocGateway, zones: NocZonesPage, points: NocPoints, point: NocPoint, nodes: NocNodes, node: NocNode, packets: NocPackets,
    filters: NocFilters, automation: NocAutomation, map: NocMap, integrations: NocIntegrations, 'int-setup': NocIntegrations, 'int-bridges': NocIntegrations, 'int-ha': NocIntegrations, 'int-keys': NocIntegrations, broker: NocBroker, me: NocProfile, help: NocHelp, 'nm-control': NocNmControl, wizard: NocWizard, routing: NocRouting,
    incident: NocIncident, anomaly: NocAnomaly, n8n: NocN8n, grafana: NocGrafana,
    stage: StagePage,
    monitor: NocMonitor, 'monitor-time': NocMonitor, 'monitor-air': NocMonitor,
    'admin-users': NocAdmin, 'admin-roles': NocAdmin, 'admin-sessions': NocAdmin, 'admin-audit': NocAdmin, 'admin-security': NocAdmin, 'admin-system': NocAdmin,
  },
}
export default noc
