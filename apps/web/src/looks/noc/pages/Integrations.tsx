/* Интеграции в NOC: общият екран (looks/_shared/integrations) — подтабове Хъб · Мостове и канали · Home Assistant · Чист поток · Съветници · Ключове. */
import IntegrationsScreen from '../../_shared/integrations/IntegrationsScreen'
import type { ItUi } from '../../_shared/integrations/IntegrationsScreen'
import type { PageProps } from '../../types'
import { Card, PageTitle } from '../kit'

const ui: ItUi = { Panel: Card, Head: PageTitle }
export default function NocIntegrations(p: PageProps) { return <IntegrationsScreen {...p} ui={ui} variant="noc" /> }
