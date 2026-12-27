/* EntityChip — обект (гейт / мост / канал / зона / възел / филтър) като чип:
 * стабилен цвят (entityColor) + икона за статус + име + моно ID; при посочване — обяснение;
 * клик → профилът на обекта (по-детайлен изглед). Ползвай го ВСЯКЪДЕ, където се споменава обект. */
import type { ReactNode } from 'react'
import { entityColor } from '../../core/colors'
import type { EntityKind } from '../../core/colors'
import { navigate } from '../../core/router'
import { pathFor } from '../../core/routes'
import { useLang, t } from '../../i18n'
import { useNodeLabel } from '../../names'
import { NODE_ID_RE, pickName } from '../../core/names'
import Glyph from './Glyph'
import Tip from './Tip'

export type EntityStatus = 'online' | 'idle' | 'offline' | 'unknown'
export type EntityTrust = 'trusted' | 'watched' | 'unknown'

/** Къде води клик върху обект от даден вид. */
export function profilePath(kind: EntityKind, id: string): string | null {
  switch (kind) {
    case 'gateway': return pathFor('gateway', { gw: id })
    case 'bridge': return pathFor('bridge', { id })
    case 'node': return pathFor('node', { id })
    // зона/филтър водят към ТОЧНО този обект (преди — към общия списък)
    case 'zone': return `${pathFor('zones')}?zone=${encodeURIComponent(id)}`
    case 'filter': return `${pathFor('filters')}?id=${encodeURIComponent(id)}`
    case 'channel': return `${pathFor('packets')}?channel=${encodeURIComponent(id)}`
    default: return null
  }
}

export interface EntityChipProps {
  kind: EntityKind
  id: string
  name?: string | null
  status?: EntityStatus
  trust?: EntityTrust
  /** собствен ли е (твой) */
  own?: boolean
  /** пояснение, добавено към общото */
  detail?: ReactNode
  /** изключи навигацията по клик */
  noLink?: boolean
  onClick?: () => void
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-/i
const STATUS_GLYPH: Record<EntityStatus, string> = { online: 'online', idle: 'idle', offline: 'offline', unknown: 'unknown' }

export default function EntityChip({ kind, id, name, status, trust, own, detail, noLink, onClick }: EntityChipProps) {
  useLang()
  const labelOf = useNodeLabel()
  const color = entityColor(kind, id)
  const target = noLink ? null : profilePath(kind, id)
  // възел/гейт с ID на радио → име от резолвера (никога голо ID; ID-то е само в подсказката).
  // Подадено от викащия истинско име печели над измислен етикет.
  const nodeLike = (kind === 'node' || kind === 'gateway') && NODE_ID_RE.test((id ?? '').toLowerCase())
  const L = nodeLike ? labelOf(id) : null
  const given = name && name !== id ? name : null
  const P = L ? pickName(L, name, id) : null
  const label = P ? P.text : (given ?? id)
  const temp = !!P && P.temp
  const mark = P ? P.mark : ''
  const go = () => { if (onClick) onClick(); else if (target) navigate(target) }
  const clickable = !!(onClick || target)
  const chip = (
    <span className={`kit-chip${clickable ? ' kit-chip--click' : ''}`} style={{ ['--chip-color' as any]: color }}
          role={clickable ? 'link' : undefined} tabIndex={clickable ? 0 : undefined}
          onClick={clickable ? go : undefined}
          onKeyDown={clickable ? (e) => { if (e.key === 'Enter') go() } : undefined}>
      {status ? <Glyph id={STATUS_GLYPH[status]} /> : <span className="kit-chip__dot" aria-hidden="true" />}
      {mark && <span className="kit-chip__mark" aria-hidden="true">{mark}</span>}
      <span className={`kit-chip__name${temp ? ' kit-chip__name--temp' : ''}`}>{label}</span>
      {!L && given && !UUID_RE.test(id) && <span className="kit-chip__id mono">{id}</span>}
      {trust && <Glyph id={trust} />}
      {own != null && <Glyph id={own ? 'own' : 'external'} />}
    </span>
  )
  return (
    <Tip content={<>
      <strong>{t(`kit.kind.${kind}`)}</strong> · <span className="mono">{id}</span>
      {L ? <div>{L.title}{L.note ? ` · ${L.note}` : ''}</div> : (given && <div>{given}</div>)}
      {L && <div className="kit-tip__detail">{t(`name.origin.${L.origin}`)}</div>}
      {detail && <div className="kit-tip__detail">{detail}</div>}
      {clickable && <div className="kit-tip__detail">{t('kit.chip_click')}</div>}
    </>}>
      {chip}
    </Tip>
  )
}
