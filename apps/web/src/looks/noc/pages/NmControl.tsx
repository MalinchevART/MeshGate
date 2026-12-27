/* N&M Control: общият екран (looks/_shared/nmcontrol) в рамката на облика. */
import ControlScreen from '../../_shared/nmcontrol/ControlScreen'
import type { ItUi } from '../../_shared/integrations/IntegrationsScreen'
import type { PageProps } from '../../types'
import { Card, PageTitle } from '../kit'

const ui: ItUi = { Panel: Card, Head: PageTitle }
export default function NocNmControl(p: PageProps) { return <ControlScreen {...p} ui={ui} variant="noc" /> }
