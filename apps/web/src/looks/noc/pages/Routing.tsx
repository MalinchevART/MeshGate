/* Правила за рутиране: каналите от двете страни се свързват с дърпане; рисунката е на облика. Старият редактор по теми е в „За напреднали“. */
import { RoutingPage } from '../../_shared/net/RoutingPage'
import type { PageProps } from '../../types'
import { Card, PageTitle } from '../kit'
import '../net.css'

export default function NocRouting({ me }: PageProps) { return <RoutingPage me={me} Panel={Card} Head={PageTitle} variant="noc" /> }
