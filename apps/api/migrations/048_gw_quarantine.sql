-- №9: карантина за нов гейт. Нов (непознат досега) MQTT гейт влиза в зона
-- `quarantine` — само наблюдение, без препращане — за N часа; излиза по
-- критерии (пакети, без аномалии, оценка над праг) или с един клик.
--   pending   — още не е преценен (новоизлюпен ред)
--   suggested — режим advice: само предложение, нищо не се блокира
--   active    — режим auto или прието предложение: зона quarantine (стената е вдигната)
--   released  — излязъл (quarantine_reason = criteria|manual|…)
--   exempt    — познат от преди функцията / собствен / не-MQTT: не се карантинира
ALTER TABLE gateways
    ADD COLUMN IF NOT EXISTS quarantine_state text NOT NULL DEFAULT 'pending'
        CHECK (quarantine_state IN ('pending','suggested','active','released','exempt')),
    ADD COLUMN IF NOT EXISTS quarantine_since timestamptz,
    ADD COLUMN IF NOT EXISTS quarantine_until timestamptz,
    ADD COLUMN IF NOT EXISTS quarantine_released_at timestamptz,
    ADD COLUMN IF NOT EXISTS quarantine_reason text;

-- всички гейтове, познати до този момент, са извън карантината
UPDATE gateways SET quarantine_state = 'exempt' WHERE quarantine_state = 'pending';

-- зоната quarantine: нищо не се препраща навън/навътре (само се наблюдава)
INSERT INTO zone_policy (src_zone, dst_zone, action, params, note, updated_by) VALUES
  ('quarantine','bridge:*', 'deny', '{}', 'карантина → публичен брокер', 'default'),
  ('quarantine','air',      'deny', '{}', 'карантина → радио ефир', 'default'),
  ('quarantine','own',      'deny', '{}', 'карантина → собствени гейтове', 'default'),
  ('quarantine','internal', 'deny', '{}', 'карантина → вътрешен протокол', 'default'),
  ('quarantine','ha',       'deny', '{}', 'карантина → Home Assistant', 'default'),
  ('quarantine','iot',      'deny', '{}', 'карантина → IoT', 'default')
ON CONFLICT (src_zone, dst_zone) DO NOTHING;
