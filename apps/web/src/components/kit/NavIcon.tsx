/* Линейни икони на менюто (16×16, stroke=currentColor) — наследяват цвета на бутона.
 * Нов екран → добави икона тук (ключът е RouteDef.icon). */
export const NAV_ICONS: Record<string, React.ReactNode> = {
  overview: (
    <>
      <rect x="2" y="2" width="5" height="5" rx="1" />
      <rect x="9" y="2" width="5" height="5" rx="1" />
      <rect x="2" y="9" width="5" height="5" rx="1" />
      <rect x="9" y="9" width="5" height="5" rx="1" />
    </>
  ),
  monitor: <path d="M1.5 8.5h3L6 4l3 8 1.5-3.5h4" />,
  'monitor-time': (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="M8 4.5V8l2.5 1.5" />
    </>
  ),
  'monitor-utility': (
    <>
      <path d="M2.5 3.5h11v2h-11z" />
      <path d="M4.5 7.5h7v2h-7z" />
      <path d="M6.5 11.5h3v2h-3z" />
    </>
  ),
  'monitor-air': (
    <>
      <path d="M8 7.5v6M5.5 13.5h5" />
      <path d="M5 8.5a4 4 0 0 1 0-5M11 8.5a4 4 0 0 0 0-5M2.8 10a7 7 0 0 1 0-8M13.2 10a7 7 0 0 0 0-8" />
    </>
  ),
  devices: (
    <>
      <rect x="4.5" y="4.5" width="7" height="7" rx="1" />
      <path d="M8 1.5v3M8 11.5v3M1.5 8h3M11.5 8h3" />
    </>
  ),
  packets: (
    <>
      <path d="M8 1.8l6.2 3.2L8 8.2 1.8 5z" />
      <path d="M1.8 8.4L8 11.6l6.2-3.2" />
      <path d="M1.8 11.4L8 14.6l6.2-3.2" />
    </>
  ),
  map: (
    <>
      <path d="M8 1.5c-2.9 0-5 2.2-5 4.9C3 10.2 8 14.5 8 14.5s5-4.3 5-8.1c0-2.7-2.1-4.9-5-4.9z" />
      <circle cx="8" cy="6.4" r="1.8" />
    </>
  ),
  broker: (
    <>
      <rect x="2.5" y="2" width="11" height="5" rx="1" />
      <rect x="2.5" y="9" width="11" height="5" rx="1" />
      <path d="M5 4.5h.01M5 11.5h.01" />
    </>
  ),
  bridges: (
    <>
      <circle cx="3.5" cy="8" r="2" />
      <circle cx="12.5" cy="8" r="2" />
      <path d="M5.5 8h5" />
    </>
  ),
  routing: (
    <>
      <path d="M3 14V8c0-3 2.2-4 5-4h2" />
      <path d="M8.5 1.8L11 4 8.5 6.2" />
    </>
  ),
  notifications: (
    <>
      <path d="M8 2a4.3 4.3 0 0 0-4.3 4.3c0 3.8-1.7 4.7-1.7 4.7h12s-1.7-.9-1.7-4.7A4.3 4.3 0 0 0 8 2z" />
      <path d="M6.5 13.5a1.6 1.6 0 0 0 3 0" />
    </>
  ),
  integrations: (
    <>
      <circle cx="3" cy="3.5" r="1.8" />
      <circle cx="3" cy="12.5" r="1.8" />
      <circle cx="13" cy="8" r="1.8" />
      <path d="M4.6 4.6l6.7 2.4M4.6 11.4l6.7-2.4" />
    </>
  ),
  system: (
    <>
      <path d="M8 1.5l5.5 2.2v3.8c0 3.8-2.9 5.7-5.5 7-2.6-1.3-5.5-3.2-5.5-7V3.7z" />
      <path d="M5.8 7.8l1.6 1.6 3-3.2" />
    </>
  ),
  profiles: (
    <>
      <circle cx="8" cy="5" r="2.8" />
      <path d="M2.8 14c.4-2.9 2.6-4.3 5.2-4.3s4.8 1.4 5.2 4.3" />
    </>
  ),
  plan: (
    <>
      <path d="M6 3.5h8M6 8h8M6 12.5h8" />
      <path d="M2 3.3l1 1 1.8-2M2 7.8l1 1 1.8-2M2 12.3l1 1 1.8-2" />
    </>
  ),
}

// ADR-012: N&M Control Center — възел в центъра, свързан с четири продукта
NAV_ICONS.center = (
  <>
    <circle cx="8" cy="8" r="2.2" />
    <circle cx="2.8" cy="2.8" r="1.3" />
    <circle cx="13.2" cy="2.8" r="1.3" />
    <circle cx="2.8" cy="13.2" r="1.3" />
    <circle cx="13.2" cy="13.2" r="1.3" />
    <path d="M3.8 3.8l2.6 2.6M12.2 3.8L9.6 6.4M3.8 12.2l2.6-2.6M12.2 12.2L9.6 9.6" />
  </>
)


NAV_ICONS.gateways = (
  <>
    <circle cx="8" cy="8" r="2" />
    <path d="M4.2 4.2a5.4 5.4 0 0 0 0 7.6M11.8 4.2a5.4 5.4 0 0 1 0 7.6" />
  </>
)
/* точки на връзка: ядро в центъра, точки по периферията */
NAV_ICONS.points = (
  <>
    <circle cx="8" cy="8" r="2.4" />
    <circle cx="2.6" cy="8" r="1.3" />
    <circle cx="13.4" cy="8" r="1.3" />
    <circle cx="8" cy="2.6" r="1.3" />
    <circle cx="8" cy="13.4" r="1.3" />
    <path d="M3.9 8h1.7M10.4 8h1.7M8 3.9v1.7M8 10.4v1.7" />
  </>
)
NAV_ICONS.zones = (
  <>
    <rect x="1.8" y="2.5" width="5.5" height="5" rx="1" />
    <rect x="8.7" y="8.5" width="5.5" height="5" rx="1" />
    <path d="M7.3 5h2.4v3.5" />
  </>
)
NAV_ICONS.filters = <path d="M2 3h12l-4.6 5.4V13l-2.8-1.4V8.4z" />
NAV_ICONS.clock = (
  <>
    <circle cx="8" cy="8" r="6" />
    <path d="M8 4.5V8l2.5 1.5" />
  </>
)

export default function NavIcon({ id }: { id: string }) {
  return (
    <svg className="side-btn__icon" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor"
         strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {NAV_ICONS[id] ?? null}
    </svg>
  )
}
