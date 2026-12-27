/* Известията в самия интерфейс (Профил → „Известия“): чиста логика — кое е НОВО от последното гледане.
 * Каналите (Telegram, webhook…) са отделно, в Автоматизация; тук е само какво изскача на екрана на ТОЗИ потребител. */
export interface AlertItem { id: string; since: string }

/** Първото зареждане само запомня какво вече го има (null) — при вход екранът не се засипва със старото.
 * Решено и пак отворено събитие е ново: междувременно е излязло от списъка на отворените. */
export function freshAlerts<T extends AlertItem>(seen: ReadonlySet<string> | null, now: T[]): { fresh: T[]; seen: Set<string> } {
  const key = (x: AlertItem) => `${x.id}@${x.since}`
  return { fresh: seen ? now.filter((x) => !seen.has(key(x))) : [], seen: new Set(now.map(key)) }
}

/** Дневната справка — веднъж на календарен ден за потребител, при първото отваряне. */
export function digestDue(last: string | null, now: Date): string | null {
  const p = (n: number) => String(n).padStart(2, '0')
  const day = `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`
  return last === day ? null : day
}
