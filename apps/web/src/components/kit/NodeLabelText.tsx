/* NodeLabelText — име на възел/гейт като обикновен текст (без чип): готовият етикет от
 * резолвера + знак за произхода (✎ ≈ 🕓 🌐). ID-то е САМО в подсказката (title=).
 * Ползвай го там, където EntityChip е твърде тежък (клетка на таблица, ред в списък, ос на графика). */
import { useNodeLabel } from '../../names'
import { pickName } from '../../core/names'
import { useLang } from '../../i18n'
import { t } from '../../i18n'

export default function NodeLabelText({ id, name, className }: { id: string | null | undefined; name?: string | null; className?: string }) {
  useLang()
  const labelOf = useNodeLabel()
  if (!id) return <span className={className}>—</span>
  const L = labelOf(id)
  const P = pickName(L, name, id)
  const tip = `${id} · ${t(`name.origin.${L.origin}`)}${L.note ? ` · ${L.note}` : ''}`
  return (
    <span className={`kit-nlabel${P.temp ? ' kit-nlabel--temp' : ''}${className ? ` ${className}` : ''}`} title={tip}>
      {P.mark && <span className="kit-chip__mark" aria-hidden="true">{P.mark} </span>}{P.text}
    </span>
  )
}

/** Само пояснението „откъде е името“ (без ID) — за подзаглавия на карти/панели. */
export function NodeOrigin({ id }: { id: string }) {
  useLang()
  const L = useNodeLabel()(id)
  return <span className="kit-nlabel-why">{L.mark ? `${L.mark} ` : ''}{t(`name.origin.${L.origin}`)}{L.note ? ` · ${L.note}` : ''}</span>
}
