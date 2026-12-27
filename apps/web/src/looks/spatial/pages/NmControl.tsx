/* N&M Control: общият екран (looks/_shared/nmcontrol) в рамката на облика. */
import ControlScreen from '../../_shared/nmcontrol/ControlScreen'
import type { ItUi } from '../../_shared/integrations/IntegrationsScreen'
import type { PageProps } from '../../types'
import { SpPanel, PageHead } from '../kit'

const ui: ItUi = { Panel: SpPanel, Head: PageHead }
export default function SpNmControl(p: PageProps) { return <ControlScreen {...p} ui={ui} variant="sp" /> }
