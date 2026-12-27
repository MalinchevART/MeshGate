/* Имената на действията в одита и на маркерите — за човека, не машинният код („gateway.trust“ → „Гейт: доверие“).
 * Сглобяват се от обект (началото) и глагол (останалото). Тестът actions.test.mjs търси всички кодове в API-то. */
type B = { bg: string; en: string }
const b = (bg: string, en: string): B => ({ bg, en })

export const ACT_OBJ: Record<string, B> = {
  advisor: b('Съветник', 'Advisor'), analytics: b('Анализ', 'Analytics'), audit: b('Одит', 'Audit'), auth: b('Вход', 'Sign-in'),
  automation: b('Автоматизация', 'Automation'), backup: b('Бекъп', 'Backup'), bridge: b('Мост', 'Bridge'), broker: b('Брокер', 'Broker'),
  capacity: b('Капацитет', 'Capacity'), center: b('Център', 'Center'), critical: b('Критично събитие', 'Critical event'), dash: b('Табло', 'Dashboard'),
  device: b('Възел', 'Node'), egress: b('Изходяща тема', 'Outgoing topic'), endpoint: b('Точка', 'Point'), ext: b('Външна програма', 'External app'),
  filter: b('Филтър', 'Filter'), gateway: b('Гейт', 'Gateway'), ha: b('Home Assistant', 'Home Assistant'), hook: b('Входящ адрес', 'Incoming hook'),
  incident: b('Инцидент', 'Incident'), integration: b('Интеграция', 'Integration'), known_channel: b('Познат канал', 'Known channel'),
  learning: b('Опознаване', 'Learning'), link: b('Връзка между канали', 'Channel link'), net: b('Брокер', 'Broker'), noise: b('Предложение за филтър', 'Filter suggestion'), local_bridge: b('Локален мост', 'Local bridge'), map_names: b('Имена от картата', 'Names from the map'),
  node: b('Възел', 'Node'), notify: b('Известия', 'Notifications'), outbound: b('Изход към ефира', 'Path to the air'), ports: b('Портове', 'Ports'),
  probing: b('Проучване', 'Probing'), profile: b('Профил', 'Profile'), relay: b('Пренасочване', 'Relay'), role: b('Роля', 'Role'), routing: b('Рутиране', 'Routing'),
  security: b('Сигурност', 'Security'), server: b('Сървър', 'Server'), setup: b('Първа настройка', 'First setup'), super: b('Супер администратор', 'Super administrator'), config: b('Настройка', 'Setting'), session: b('Сесия', 'Session'), settings_pack: b('Пакет настройки', 'Settings pack'), system: b('Система', 'System'),
  testnet: b('Тестова мрежа', 'Test network'), token: b('Токен', 'Token'), user: b('Потребител', 'User'), zone: b('Зони', 'Zones'), zone_level: b('Ниво на доверие', 'Trust level'),
}

export const ACT_VERB: Record<string, B> = {
  owner: b('чий е', 'whose it is'), bulk_level: b('ниво на няколко точки', 'level of several points'), cleanup: b('почистени неустройства', 'non-devices cleaned up'),
  'account.create': b('нов акаунт за гейт', 'new gateway account'), 'account.password': b('нова парола на акаунт', 'new account password'), 'account.update': b('променен акаунт', 'account changed'),
  test_message: b('пробно съобщение', 'test message'), filter: b('нов филтър', 'new filter'), channels: b('познати канали', 'known channels'), leave: b('остави', 'left'), never: b('не питай повече', 'never ask again'), ask: b('питай пак', 'ask again'),
  favorite: b('предпочитан', 'favourite'), service_log: b('свален лог на сервис', 'service log downloaded'),
  accepted: b('приет съвет', 'advice accepted'), hidden: b('скрит съвет', 'advice hidden'), owner_report: b('отчет за собственика', 'owner report'), run: b('пускане', 'run'),
  thresholds: b('прагове', 'thresholds'), export: b('износ', 'export'), import: b('внос', 'import'), lockout: b('заключване', 'lockout'), login: b('успешен', 'successful'),
  login_denied_kind: b('отказан — акаунтът няма вход през екрана', 'denied — account has no screen sign-in'), login_expired: b('отказан — изтекъл акаунт', 'denied — account expired'),
  login_failed: b('неуспешен', 'failed'), login_locked: b('отказан — заключен', 'denied — locked'), 'ticket.issue': b('общ вход — билет', 'shared sign-in ticket'), 'ticket.keys': b('общ вход — ключове', 'shared sign-in keys'),
  create: b('създаване', 'created'), delete: b('изтриване', 'deleted'), enable: b('включване', 'enabled'), disable: b('изключване', 'disabled'), update: b('промяна', 'changed'), edit: b('промяна', 'changed'),
  events_out: b('събития навън', 'outgoing events'), 'hook.create': b('нов входящ адрес', 'hook created'), 'hook.delete': b('изтрит входящ адрес', 'hook deleted'), parity_mode: b('режим', 'mode'),
  module: b('показване или скриване на модул', 'module shown or hidden'), config: b('настройка', 'configured'), failed: b('неуспешен', 'failed'), manual_hint: b('ръчен', 'manual'), 'guard.update': b('защита', 'guard'),
  credential_create: b('нов акаунт', 'account created'), credential_delete: b('изтрит акаунт', 'account deleted'), suite_credential_create: b('акаунт за продукт от комплекта', 'suite account created'),
  kick_client: b('прекъсната връзка', 'client disconnected'), test_publish: b('пробно съобщение', 'test message'), apply_retention: b('срок на пазене', 'retention'),
  connect: b('свързване', 'connected'), disconnect: b('прекъсване', 'disconnected'), job_cancel: b('отказана задача', 'job cancelled'), deploy: b('инсталиране', 'deploy'), up: b('пускане', 'started'),
  stop: b('спиране', 'stopped'), restart: b('рестарт', 'restarted'), pull: b('обновяване', 'updated'), ack: b('прието', 'acknowledged'), acked: b('прието', 'acknowledged'), resolved: b('приключено', 'resolved'), resolve: b('приключено', 'resolved'),
  silence: b('заглушено', 'silenced'), unsilence: b('заглушаването е махнато', 'unsilenced'), defaults: b('фабрична подредба', 'default layout'), hold_back: b('задържане на доставките', 'hold deliveries'),
  priority: b('приоритет', 'priority'), denied: b('отказ', 'denied'), factory: b('фабрични правила', 'factory rules'), 'filter.from_context': b('нов филтър', 'filter created'), 'node.alias': b('прякор на възел', 'node alias'),
  'notify.send': b('известие', 'notification'), 'outbound.send': b('изпратено в ефира', 'sent to the air'), activate: b('пускане', 'activated'), core_create: b('спрян канал в ядрото', 'core channel stop'),
  core_mode: b('режим на филтъра в ядрото', 'core filter mode'), core_off: b('изключен филтър в ядрото', 'core filter off'), from_context: b('създаден от страница', 'created from a page'), point_create: b('нов на точка', 'created on a point'),
  point_off: b('изключен на точка', 'off on a point'), undo: b('отмяна', 'undone'), 'quarantine.enter': b('в карантина', 'quarantined'), 'quarantine.release': b('излиза от карантина', 'released from quarantine'),
  'quarantine.settings': b('настройки на карантината', 'quarantine settings'), 'quarantine.start': b('започва карантина', 'quarantine started'), trust: b('доверие', 'trust'), kill_switch: b('общ стоп', 'kill switch'), call: b('извикан', 'called'),
  end: b('приключване', 'closed'), start: b('начало', 'opened'), clean_stream: b('чист поток', 'clean stream'), clean_stream_credential: b('акаунт за чистия поток', 'clean stream account'), ext_settings: b('външни програми', 'external apps'),
  homeassistant: b('Home Assistant', 'Home Assistant'), homeassistant_settings: b('Home Assistant — настройки', 'Home Assistant settings'), homeassistant_credential: b('акаунт за Home Assistant', 'Home Assistant account'), homeassistant_test: b('Home Assistant — проба', 'Home Assistant test'),
  n8n_mqtt: b('n8n — MQTT', 'n8n MQTT'), n8n_settings: b('n8n — настройки', 'n8n settings'), n8n_token: b('n8n — токен', 'n8n token'), publish: b('публикуване', 'published'),
  token_create: b('нов токен', 'token created'), token_delete: b('изтрит токен', 'token deleted'), add: b('добавен', 'added'), remove: b('махнат', 'removed'), channel: b('канал', 'channel'), hours: b('часове', 'hours'), point: b('точка', 'point'),
  password: b('нова парола', 'new password'), reapply: b('права, приложени отново', 'rights reapplied'), rights: b('права', 'rights'), settings: b('настройки', 'settings'), alias: b('прякор', 'alias'), probe: b('проучване', 'probed'),
  'channel.create': b('нов канал', 'channel created'), 'channel.delete': b('изтрит канал', 'channel deleted'), 'channel.update': b('променен канал', 'channel changed'), mute: b('заглушаване', 'muted'), unmute: b('пак се чува', 'unmuted'), block: b('блокиран', 'blocked'), unblock: b('отблокиран', 'unblocked'), simple: b('бърза настройка', 'quick setup'),
  'telegram.chats': b('чатове в Telegram', 'Telegram chats'), auto_pause: b('автоматична пауза', 'automatic pause'), pause: b('пауза', 'paused'), resume: b('продължава', 'resumed'), send: b('изпратено', 'sent'),
  'target.create': b('нова цел', 'target created'), 'target.delete': b('изтрита цел', 'target deleted'), 'target.edit': b('променена цел', 'target changed'), custom: b('собствени имена', 'custom names'), apply: b('приложен', 'applied'),
  mode: b('режим', 'mode'), on: b('включване', 'switched on'), off: b('изключване', 'switched off'), deadletter_resend: b('мъртва буква — пратена пак', 'dead letter resent'), edit_draft: b('чернова', 'draft'), hold_back_flush: b('пуснати задържани доставки', 'held deliveries sent'),
  rollback: b('върната версия', 'rolled back'), revoke: b('прекратена', 'revoked'), revoke_all: b('прекратени всички', 'all revoked'), revoke_own: b('прекратена своя', 'own revoked'), emulator: b('демо възли', 'demo nodes'), geofence: b('геозона', 'geofence'),
  psk: b('ключ', 'key'), psk_keys: b('ключове на канали', 'channel keys'), upgrade_prepare: b('подготовка за обновяване', 'update prepared'), clear: b('изчистване', 'cleared'), setup: b('изграждане', 'built'), create_own: b('нов личен', 'own created'),
  delete_own: b('изтрит личен', 'own deleted'), password_change: b('сменена парола', 'password changed'), password_reset: b('нова парола от администратор', 'password reset by an administrator'), policy: b('политика', 'policy'), change: b('променена', 'changed'), purge: b('изчистени ежедневни записи', 'everyday records cleaned'),
  step: b('стъпка отложена или върната', 'step postponed or resumed'), download: b('свалена база', 'database downloaded'), mqtt: b('свалени MQTT потребители', 'MQTT users downloaded'), adopt: b('разгърнато копие', 'copy set up'),
  reset: b('нулиран от самия компютър', 'reset on the computer itself'), setup_refused: b('отказана настройка', 'setup refused'),
}

/** „gateway.trust“ → „Гейт: доверие“; непознат код се показва какъвто е. */
export function actName(code: string, lang: 'bg' | 'en'): string {
  const i = code.indexOf('.')
  const o = ACT_OBJ[i < 0 ? code : code.slice(0, i)]
  if (i < 0) return o ? o[lang] : code
  const v = ACT_VERB[code.slice(i + 1)]
  return o && v ? `${o[lang]}: ${v[lang]}` : code
}
