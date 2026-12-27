/** Кратко име на браузъра от User-Agent (без библиотека). */
export function shortAgent(ua: string | null): string {
  if (!ua) return '—'
  const b = /(Edg|OPR|Firefox|Chrome|Safari)\/[\d.]+/.exec(ua)?.[1]
  const os = /(Windows|Android|iPhone|iPad|Mac OS X|Linux)/.exec(ua)?.[1]
  const name = b === 'Edg' ? 'Edge' : b === 'OPR' ? 'Opera' : b
  return [name, os].filter(Boolean).join(' · ') || ua.slice(0, 40)
}
