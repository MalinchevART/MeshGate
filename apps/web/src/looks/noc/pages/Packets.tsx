/* „Пакети“ — общият екран looks/_shared/mon/PacketsScreen в рамката на NOC; прозорецът на четката („Пулс“ горе) е филтър и тук. */
import type { PageProps } from '../../types'
import PacketsScreen from '../../_shared/mon/PacketsScreen'
import { Card, PageTitle } from '../kit'
import PacketRace from '../PacketRace'
import { nocSetWin, useNoc } from '../store'
import { typeLabel } from '../Tape'

const ui = { Panel: Card, Head: PageTitle }
export default function NocPackets(p: PageProps) { const s = useNoc(); return <div className="mon"><PacketsScreen {...p} ui={ui} typeLabel={typeLabel} win={s.win} clearWin={() => nocSetWin(null)} run={(x) => <PacketRace {...x} />} /></div> }
