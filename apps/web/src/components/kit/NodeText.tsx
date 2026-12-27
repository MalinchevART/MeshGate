/* NodeText — произволен текст (MQTT тема, съобщение, журнал), в който всяко !xxxxxxxx е заменено
 * с името на възела. Оригиналът е в подсказката (title=), за да не се губи за диагностика. */
import { useNodeText } from '../../names'

export default function NodeText({ text, className }: { text: string | null | undefined; className?: string }) {
  const f = useNodeText()
  const raw = text ?? ''
  const shown = f(raw)
  return <span className={className} title={shown !== raw ? raw : undefined}>{shown}</span>
}
