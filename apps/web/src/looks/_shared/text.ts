/* Чистене на текст от сървъра: без суров UUID на екрана. */
const UUID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
/** Преводач към човешки език: техническите следи (z-оценка, „.0“, имена на полета) се махат; числата остават за „Защо?“. */
const FIELDS: [RegExp, string][] = [
  [/name,\s*hw_model,\s*role/gi, 'име, модел и роля'], [/\bhw_model\b/g, 'модел'], [/\brate_limited\b/g, 'ограничен по честота'], // i18n-ignore: преводач на български текст от сървъра
  [/\bunknown\s*(?:→|->)\s*up\b/gi, 'непознат → работи'], [/\bunknown\b/g, 'непознат'], [/\bgateway_silent\b/g, 'мълчащ гейт'], // i18n-ignore: преводач на български текст от сървъра
]
export function humanize(s: string): string {
  let o = s.replace(/[,;]?\s*\(?\bz\s*[=≈]\s*-?[\d.,]+\)?/gi, '')
  o = o.replace(/≈?\s*(\d{4,})(?:[.,]\d+)?\s*\/\s*ч/g, (_m, n: string) => `≈${Number(n) >= 10000 ? `${Math.round(Number(n) / 1000)} хил.` : Number(n)}/ч`) // i18n-ignore: преводач на български текст от сървъра
  o = o.replace(/(\d)\.0(?![\d])/g, '$1')
  for (const [re, to] of FIELDS) o = o.replace(re, to)
  return o.replace(/\s{2,}/g, ' ').replace(/\s+([,.;])/g, '$1').trim()
}
/** маха „(uuid)“ и голи UUID от обяснения на аномалии */
export const cleanWhy = (s: string): string =>
  humanize(s).replace(new RegExp(`\\s*\\(${UUID}\\)`, 'gi'), '').replace(new RegExp(UUID, 'gi'), '…').replace(/\s{2,}/g, ' ').trim()
export const isUuid = (s: string | null | undefined): boolean => !!s && new RegExp(`^${UUID}$`, 'i').test(s.trim())
