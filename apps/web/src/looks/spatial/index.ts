import { lazy } from 'react'
import type { Look } from '../types'
import SpatialShell from './SpatialShell'
import SpDashboard from './pages/Dashboard'
import { SpBridge, SpBridges } from './pages/Bridges'
import { SpGateway, SpGateways } from './pages/Gateways'
import { SpNode, SpNodes } from './pages/Nodes'
import { SpZones } from './pages/Zones'
import SpPackets from './pages/Packets'
import SpAdmin from './pages/Admin'
import { SpBroker, SpIntegrations } from './pages/Hubs'
import SpMap from './pages/Map'
import { SpPoint, SpPoints } from './pages/Points'
import SpFilters from './pages/Filters'
import SpAutomation from './pages/Automation'
import SpProfile from './pages/Profile'
import SpNmControl from './pages/NmControl'
import { SpHelp, SpWizard } from './pages/Start'
import SpMonitor from './pages/Monitor'
import { SpAnomaly, SpGrafana, SpIncident, SpN8n } from './pages/Ops'
import SpRouting from './pages/Routing'
const StagePage = lazy(() => import('../_shared/LiveStage'))
import './spatial.css'
import './spatial2.css'
import './spatial3.css'

/** „Пространствен“ — метро + радар + машина на времето: мостовете са метро линии с 18 защити, гейтовете — спирки,
 *  припокриването — прекачвания, зоните — райони; радар за голям екран; и плъзгач на времето, който връща цялата мрежа час назад. */
const spatial: Look = {
  id: 'spatial',
  name: { bg: 'Метро', en: 'Metro' },
  description: {
    bg: 'Мостовете са метро линии с 15 контролни пункта, гейтовете — спирки, припокриването — прекачвания; радар за голям екран и „Машина на времето“, която връща цялата мрежа час назад.',
    en: 'Bridges are metro lines with 18 guards, gateways are stations, overlap is an interchange; a radar for big screens and a “Time machine” that rewinds the whole network hour by hour.',
  },
  Shell: SpatialShell,
  pages: {
    dashboard: SpDashboard, bridges: SpBridges, bridge: SpBridge, gateways: SpGateways, gateway: SpGateway, zones: SpZones, nodes: SpNodes, node: SpNode,
    packets: SpPackets, integrations: SpIntegrations, 'int-setup': SpIntegrations, 'int-bridges': SpIntegrations, 'int-ha': SpIntegrations, 'int-keys': SpIntegrations, broker: SpBroker,
    points: SpPoints, point: SpPoint,
    map: SpMap, filters: SpFilters, automation: SpAutomation, me: SpProfile, wizard: SpWizard, help: SpHelp, 'nm-control': SpNmControl,
    stage: StagePage,
    monitor: SpMonitor, 'monitor-time': SpMonitor, 'monitor-air': SpMonitor,
    routing: SpRouting, n8n: SpN8n, grafana: SpGrafana, incident: SpIncident, anomaly: SpAnomaly,
    'admin-users': SpAdmin, 'admin-roles': SpAdmin, 'admin-sessions': SpAdmin, 'admin-audit': SpAdmin, 'admin-security': SpAdmin, 'admin-system': SpAdmin,
  },
}
export default spatial
