/* „Карта“ — общият екран looks/_shared/mon/MapScreen в рамката на облика. */
import type { PageProps } from '../../types'
import MapScreen from '../../_shared/mon/MapScreen'
import { Card, PageTitle } from '../kit'

const ui = { Panel: Card, Head: PageTitle }
export default function NocMap(p: PageProps) { return <div className="mon"><MapScreen {...p} ui={ui} /></div> }
