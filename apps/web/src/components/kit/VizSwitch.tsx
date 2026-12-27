/* VizSwitch — един и същ набор данни в няколко изгледа (линия / плочки / таблица …).
 * Изборът се помни ЗА ПОТРЕБИТЕЛЯ (профил → prefs.viz[id]), затова id е стабилен низ:
 *
 *   <VizSwitch id="bridge-guards" views={[
 *     { id: 'line',  label: t('viz.line'),  render: () => <LineChart …/> },
 *     { id: 'tiles', label: t('viz.tiles'), render: () => <Tiles …/> },
 *     { id: 'table', label: t('viz.table'), render: () => <Table …/> },
 *   ]} />
 * render се вика само за активния изглед. defaultView = първия, ако не е зададен. */
import type { ReactNode } from 'react'
import { setPref, usePrefs } from '../../core/prefs'
import { t } from '../../i18n'

export interface VizView {
  id: string
  label: string
  icon?: string
  render: () => ReactNode
}

export default function VizSwitch({ id, views, defaultView, title }: {
  id: string
  views: VizView[]
  defaultView?: string
  title?: string
}) {
  const prefs = usePrefs()
  const saved = prefs.viz?.[id]
  const active = views.find((v) => v.id === saved) ?? views.find((v) => v.id === defaultView) ?? views[0]
  if (!active) return null
  return (
    <div className="kit-viz">
      <div className="kit-viz__bar" role="tablist" aria-label={title ?? t('kit.viz_switch')}>
        {views.map((v) => (
          <button key={v.id} type="button" role="tab" aria-selected={v.id === active.id}
                  className={v.id === active.id ? 'kit-viz__tab active' : 'kit-viz__tab'}
                  onClick={() => setPref({ viz: { ...prefs.viz, [id]: v.id } })}>
            {v.icon && <span aria-hidden="true">{v.icon} </span>}{v.label}
          </button>
        ))}
      </div>
      <div className="kit-viz__body" role="tabpanel">{active.render()}</div>
    </div>
  )
}
