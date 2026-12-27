/* Филтри в NOC: общата страница (looks/_shared/filters), филтрите по пътя на пакета (FilterLane) и старите изгледи — строител гейт → мост → канал → тип → действие, вериги, таблица, по етап. */
import FiltersStudio from '../../_shared/filters/FiltersStudio'
import type { FlUi } from '../../_shared/filters/FiltersStudio'
import type { PageProps } from '../../types'
import FilterLane from '../FilterLane'
import { Card, PageTitle } from '../kit'

const ui: FlUi = { Panel: Card, Head: PageTitle }
export default function NocFilters(p: PageProps) { return <FiltersStudio {...p} ui={ui} variant="noc" draw={{ Line: FilterLane, label: 'flane.v' }} /> }
