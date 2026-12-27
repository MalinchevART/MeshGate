/* Записи на помощта — показват се на /help и се търсят в Ctrl+K.
 * titleKey/bodyKey сочат в i18n речника; route (по желание) е къде да се отиде. */
export interface HelpEntry { id: string; titleKey: string; bodyKey: string; route?: string; whereKey?: string; sinceKey?: string; kwKey?: string }

/** Текст за търсене: заглавие + съдържание + „къде е“ + ключови думи. */
export function helpHay(h: HelpEntry, t: (k: string) => string): string {
  return [t(h.titleKey), t(h.bodyKey), h.whereKey ? t(h.whereKey) : '', h.kwKey ? t(h.kwKey) : ''].join(' ').toLowerCase()
}

export const HELP: HelpEntry[] = [
  { id: 'search', titleKey: 'help.search.title', bodyKey: 'help.search.body' },
  { id: 'glyphs', titleKey: 'help.glyphs.title', bodyKey: 'help.glyphs.body' },
  { id: 'colors', titleKey: 'help.colors.title', bodyKey: 'help.colors.body' },
  { id: 'palettes', titleKey: 'help.palettes.title', bodyKey: 'help.palettes.body', route: '/me' },
  { id: 'looks', titleKey: 'help.looks.title', bodyKey: 'help.looks.body', route: '/me' },
  { id: 'language', titleKey: 'help.language.title', bodyKey: 'help.language.body', route: '/me' },
  { id: 'roles', titleKey: 'help.roles.title', bodyKey: 'help.roles.body', route: '/admin/roles' },
  { id: 'guests', titleKey: 'help.guests.title', bodyKey: 'help.guests.body', route: '/admin/users' },
  { id: 'sessions', titleKey: 'help.sessions.title', bodyKey: 'help.sessions.body', route: '/admin/sessions' },
  { id: 'audit', titleKey: 'help.audit.title', bodyKey: 'help.audit.body', route: '/admin/audit' },
  { id: 'twofa', titleKey: 'help.twofa.title', bodyKey: 'help.twofa.body', route: '/admin/security' },
  { id: 'backup', titleKey: 'help.backup.title', bodyKey: 'help.backup.body', route: '/admin/system' },
  { id: 'bridges', titleKey: 'help.bridges.title', bodyKey: 'help.bridges.body', route: '/bridges', whereKey: 'help.bridges.where', sinceKey: 'help.bridges.since', kwKey: 'help.bridges.kw' },
  { id: 'guards', titleKey: 'help.guards.title', bodyKey: 'help.guards.body', route: '/bridges', whereKey: 'help.guards.where', sinceKey: 'help.guards.since', kwKey: 'help.guards.kw' },
  { id: 'ok_to_mqtt', titleKey: 'help.ok_to_mqtt.title', bodyKey: 'help.ok_to_mqtt.body', route: '/bridges', whereKey: 'help.ok_to_mqtt.where', sinceKey: 'help.ok_to_mqtt.since', kwKey: 'help.ok_to_mqtt.kw' },
  { id: 'gate_bridge', titleKey: 'help.gate_bridge.title', bodyKey: 'help.gate_bridge.body', route: '/gateways', whereKey: 'help.gate_bridge.where', sinceKey: 'help.gate_bridge.since', kwKey: 'help.gate_bridge.kw' },
  { id: 'airclock', titleKey: 'help.airclock.title', bodyKey: 'help.airclock.body', route: '/monitor/time', whereKey: 'help.airclock.where', sinceKey: 'help.airclock.since', kwKey: 'help.airclock.kw' },
  { id: 'filters', titleKey: 'help.filters.title', bodyKey: 'help.filters.body', route: '/filters', whereKey: 'help.filters.where', sinceKey: 'help.filters.since', kwKey: 'help.filters.kw' },
  { id: 'points', titleKey: 'help.points.title', bodyKey: 'help.points.body', route: '/points', whereKey: 'help.points.where', sinceKey: 'help.points.since', kwKey: 'help.points.kw' },
  { id: 'core_filters', titleKey: 'help.core_filters.title', bodyKey: 'help.core_filters.body', route: '/points', whereKey: 'help.core_filters.where', sinceKey: 'help.core_filters.since', kwKey: 'help.core_filters.kw' },
  { id: 'zones', titleKey: 'help.zones.title', bodyKey: 'help.zones.body', route: '/zones', whereKey: 'help.zones.where', sinceKey: 'help.zones.since', kwKey: 'help.zones.kw' },
  { id: 'own_foreign', titleKey: 'help.own_foreign.title', bodyKey: 'help.own_foreign.body', route: '/gateways', whereKey: 'help.own_foreign.where', sinceKey: 'help.own_foreign.since', kwKey: 'help.own_foreign.kw' },
  { id: 'automation', titleKey: 'help.automation.title', bodyKey: 'help.automation.body', route: '/automation', whereKey: 'help.automation.where', sinceKey: 'help.automation.since', kwKey: 'help.automation.kw' },
  { id: 'channels', titleKey: 'help.channels.title', bodyKey: 'help.channels.body', route: '/automation', whereKey: 'help.channels.where', sinceKey: 'help.channels.since', kwKey: 'help.channels.kw' },
  { id: 'enrichment', titleKey: 'help.enrichment.title', bodyKey: 'help.enrichment.body', route: '/nodes', whereKey: 'help.enrichment.where', sinceKey: 'help.enrichment.since', kwKey: 'help.enrichment.kw' },
  { id: 'anomalies', titleKey: 'help.anomalies.title', bodyKey: 'help.anomalies.body', route: '/dashboard', whereKey: 'help.anomalies.where', sinceKey: 'help.anomalies.since', kwKey: 'help.anomalies.kw' },
  { id: 'health', titleKey: 'help.health.title', bodyKey: 'help.health.body', route: '/admin/system', whereKey: 'help.health.where', sinceKey: 'help.health.since', kwKey: 'help.health.kw' },
  { id: 'ext', titleKey: 'help.ext.title', bodyKey: 'help.ext.body', route: '/integrations', whereKey: 'help.ext.where', sinceKey: 'help.ext.since', kwKey: 'help.ext.kw' },
  { id: 'center', titleKey: 'help.center.title', bodyKey: 'help.center.body', route: '/nm-control', whereKey: 'help.center.where', sinceKey: 'help.center.since', kwKey: 'help.center.kw' },
  { id: 'deeplinks', titleKey: 'help.deeplinks.title', bodyKey: 'help.deeplinks.body', route: '/nodes', whereKey: 'help.deeplinks.where', sinceKey: 'help.deeplinks.since', kwKey: 'help.deeplinks.kw' },
  { id: 'rules_time', titleKey: 'help.rules_time.title', bodyKey: 'help.rules_time.body', route: '/filters', whereKey: 'help.rules_time.where', sinceKey: 'help.rules_time.since', kwKey: 'help.rules_time.kw' },
  { id: 'gw_loss', titleKey: 'help.gw_loss.title', bodyKey: 'help.gw_loss.body', route: '/gateways', whereKey: 'help.gw_loss.where', sinceKey: 'help.gw_loss.since', kwKey: 'help.gw_loss.kw' },
  { id: 'grafana', titleKey: 'help.grafana.title', bodyKey: 'help.grafana.body', route: '/integrations', whereKey: 'help.grafana.where', sinceKey: 'help.grafana.since', kwKey: 'help.grafana.kw' },
  { id: 'audit_ext', titleKey: 'help.audit_ext.title', bodyKey: 'help.audit_ext.body', route: '/admin/audit', whereKey: 'help.audit_ext.where', sinceKey: 'help.audit_ext.since', kwKey: 'help.audit_ext.kw' },
]
