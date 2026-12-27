/* Правилата на формата за MQTT потребител. Чиста логика (node:test); същите проверки прави и сървърът. */
export type MqttKind = 'gateway' | 'ha' | 'iot' | 'client'
export const MQTT_KINDS: MqttKind[] = ['gateway', 'ha', 'iot', 'client']
export const KIND_TOPICS: Record<Exclude<MqttKind, 'gateway'>, string[]> = {
  ha: ['homeassistant/#', 'meshgate/#'], iot: ['mg/iot/#'], client: ['msh/#'],
}
export const mqttUserOk = (n: string): boolean => /^[A-Za-z0-9][A-Za-z0-9_.@-]{1,62}$/.test(n) && !/^(meshgate|nm-|tst-)/i.test(n)
/** „a1b2c3d4“, „!A1B2C3D4“ → „!a1b2c3d4“; друго → null */
export function gatewayId(s: string): string | null {
  const m = /^!?([0-9a-f]{8})$/i.exec(s.trim())
  return m ? `!${m[1].toLowerCase()}` : null
}
export const topicList = (s: string): string[] => [...new Set(s.split(/[\n,]/).map((x) => x.trim()).filter(Boolean))]
