/* Филтри в Метро: функциите са общи (looks/_shared/filters), рисунката е своя — филтрите са бариери по пътя на пакета, шумните са линии с „обичайното“ като спирка. */
import FiltersStudio from '../../_shared/filters/FiltersStudio'
import type { FlUi } from '../../_shared/filters/FiltersStudio'
import type { PageProps } from '../../types'
import FilterLine, { NoiseLines } from '../FilterLine'
import { PageHead, SpPanel } from '../kit'

const ui: FlUi = { Panel: SpPanel, Head: PageHead }
export default function SpFilters(p: PageProps) { return <FiltersStudio {...p} ui={ui} variant="sp" draw={{ Line: FilterLine, Noise: NoiseLines, label: 'fln.v_line' }} /> }
