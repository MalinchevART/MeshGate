/* „Правила за рутиране“: редакторът по MQTT теми (извън темите на Meshtastic). */
import type { ComponentType, ReactNode } from 'react'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import RoutingStudio from '../routing/RoutingStudio'
import type { RtUi } from '../routing/RoutingStudio'

export function RoutingPage({ me, Panel, Head, variant }: { me: PageProps['me']; Panel: RtUi['Panel']; Head: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode }>; variant: 'noc' | 'sp' }) {
  useLang()
  return <div className={variant === 'sp' ? 'sp-page' : 'noc-col'}><RoutingStudio me={me} ui={{ Panel, Head }} variant={variant} /></div>
}
