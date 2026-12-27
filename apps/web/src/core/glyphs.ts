/* Централен речник на знаците — ЕДИН знак = ЕДНО значение навсякъде (идея от MeshEye glyphs.js).
 * Текстът е двуезичен тук (това е речник на знаци, не страница): <Glyph id="trusted"/> показва
 * знака, а при посочване — обяснение на езика на потребителя. Нов знак → добави го ТУК и
 * автоматично влиза в панела „Знаци“ (legend) и в помощта /help.
 *
 * tone: цветът следва ролята (ok/warn/danger/info/muted/accent), не декорация.
 * group: секция в панела „Знаци“. */
export type GlyphTone = 'ok' | 'warn' | 'danger' | 'info' | 'muted' | 'accent'
export type GlyphGroup = 'trust' | 'path' | 'state' | 'guards' | 'signal'

export interface GlyphDef {
  g: string
  tone: GlyphTone
  group: GlyphGroup
  bg: string
  en: string
}

export const GLYPHS: Record<string, GlyphDef> = {
  trusted: { g: '✔', tone: 'ok', group: 'trust', bg: 'доверен — познат и разрешен източник', en: 'trusted — a known and allowed source' },
  watched: { g: '◐', tone: 'warn', group: 'trust', bg: 'наблюдаван — още не е доверен, трафикът му се следи', en: 'watched — not trusted yet, its traffic is being observed' },
  unknown: { g: '?', tone: 'danger', group: 'trust', bg: 'непознат — няма име/профил; провери кой е', en: 'unknown — no name or profile yet; find out who it is' },
  unique: { g: '◆', tone: 'accent', group: 'trust', bg: 'уникален — носи трафик, който никой друг не носи (ако го изключиш, го губиш)', en: 'unique — carries traffic nobody else carries (turn it off and you lose it)' },
  own: { g: '⌂', tone: 'info', group: 'path', bg: 'собствен — твой гейт/възел', en: 'own — your gateway/node' },
  external: { g: '⇄', tone: 'muted', group: 'path', bg: 'външен — чужд гейт или мост към чужд брокер', en: 'external — someone else’s gateway or a bridge to a foreign broker' },
  inbound: { g: '↓', tone: 'info', group: 'path', bg: 'входящ — трафик, който идва при теб', en: 'inbound — traffic coming to you' },
  outbound: { g: '↑', tone: 'info', group: 'path', bg: 'изходящ — трафик, който излиза навън/към ефира', en: 'outbound — traffic leaving to the outside / on air' },
  bidir: { g: '↕', tone: 'info', group: 'path', bg: 'двупосочен', en: 'bidirectional' },
  mqtt: { g: 'Ⓜ', tone: 'muted', group: 'path', bg: 'дошло през интернет (MQTT)', en: 'came over the internet (MQTT)' },
  lora: { g: '≋', tone: 'muted', group: 'path', bg: 'чуто по радио (LoRa)', en: 'heard over radio (LoRa)' },
  hop: { g: '▪', tone: 'muted', group: 'path', bg: 'скок: всяко квадратче = едно препращане по пътя', en: 'hop: each square = one relay on the way' },
  online: { g: '●', tone: 'ok', group: 'state', bg: 'на линия / активно', en: 'online / active' },
  idle: { g: '◌', tone: 'muted', group: 'state', bg: 'тихо — няма скорошна активност', en: 'quiet — no recent activity' },
  offline: { g: '○', tone: 'danger', group: 'state', bg: 'офлайн — не е чут над прага', en: 'offline — not heard within the threshold' },
  live: { g: '◉', tone: 'ok', group: 'state', bg: 'жив поток (WebSocket) — пулсира при нови данни', en: 'live stream (WebSocket) — pulses on new data' },
  anomaly: { g: '⚡', tone: 'danger', group: 'state', bg: 'аномалия — рязък скок или отклонение от нормата', en: 'anomaly — a sudden spike or deviation from normal' },
  muted: { g: '🔇', tone: 'muted', group: 'state', bg: 'заглушен — известията/трафикът са спрени ръчно', en: 'muted — notifications/traffic switched off by hand' },
  guest: { g: '⏳', tone: 'warn', group: 'state', bg: 'гост — акаунт с изтичане', en: 'guest — an account that expires' },
  service: { g: '⚙', tone: 'muted', group: 'state', bg: 'услуга/API акаунт — без интерактивен вход', en: 'service/API account — no interactive login' },
  locked: { g: '🔒', tone: 'danger', group: 'state', bg: 'заключен след неуспешни опити за вход', en: 'locked after failed login attempts' },
  guard_on: { g: '🛡', tone: 'ok', group: 'guards', bg: 'защита включена — спира нежелан трафик', en: 'guard on — stops unwanted traffic' },
  guard_count: { g: '👁', tone: 'warn', group: 'guards', bg: 'защита „само брои“ — вижда, но не спира', en: 'guard “count only” — sees but does not stop' },
  guard_off: { g: '⊘', tone: 'muted', group: 'guards', bg: 'защита изключена', en: 'guard off' },
  stopped: { g: '✋', tone: 'warn', group: 'guards', bg: 'спрени пакети (за периода)', en: 'packets stopped (in the period)' },
  filter: { g: '▽', tone: 'accent', group: 'guards', bg: 'активен филтър', en: 'active filter' },
  snr_good: { g: '▲', tone: 'ok', group: 'signal', bg: 'добър сигнал (SNR над 0 dB)', en: 'good signal (SNR above 0 dB)' },
  snr_bad: { g: '▼', tone: 'danger', group: 'signal', bg: 'слаб сигнал (SNR под −10 dB — на ръба)', en: 'weak signal (SNR below −10 dB — at the edge)' },
  info: { g: 'ⓘ', tone: 'info', group: 'state', bg: 'пояснение — посочи или кликни за повече', en: 'explanation — hover or click for more' },
}

export const GROUP_TITLES: Record<GlyphGroup, { bg: string; en: string }> = {
  trust: { bg: 'Доверие', en: 'Trust' },
  path: { bg: 'Път на трафика', en: 'Traffic path' },
  state: { bg: 'Състояния', en: 'States' },
  guards: { bg: 'Защити и филтри', en: 'Guards and filters' },
  signal: { bg: 'Сигнал', en: 'Signal' },
}

export function glyphText(id: string, lang: 'bg' | 'en'): string {
  const d = GLYPHS[id]
  return d ? d[lang] : id
}
