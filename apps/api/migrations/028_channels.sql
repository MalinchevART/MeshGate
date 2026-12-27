-- Ф11/5 „Регистър на каналите" (A5): notification_channels остава единствената
-- таблица (/v1/notifications е псевдоним на /v1/channels). Тайните отиват в
-- secret_enc (Fernet, ключ от MESHGATE_SECRET_KEY) — миграцията на старите
-- плейнтекст тайни е в кода при старт (трябва ключът), идемпотентна.
ALTER TABLE notification_channels
  ADD COLUMN IF NOT EXISTS secret_enc bytea,
  ADD COLUMN IF NOT EXISTS capabilities jsonb NOT NULL DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS inbound_enabled boolean NOT NULL DEFAULT false;

ALTER TABLE notification_channels
  DROP CONSTRAINT IF EXISTS notification_channels_kind_check;
ALTER TABLE notification_channels
  ADD CONSTRAINT notification_channels_kind_check
  CHECK (kind IN ('telegram','email','webhook','whatsapp',
                  'ntfy','gotify','pushover','discord','matrix','apprise'));

-- откъде е изпращането (паритет legacy/автоматизация) и кое правило го е пратило
ALTER TABLE notification_log
  ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'legacy',
  ADD COLUMN IF NOT EXISTS rule_id uuid;
CREATE INDEX IF NOT EXISTS idx_notification_log_source_ts ON notification_log (source, ts DESC);

-- парити правилата сочат канала си; изтриването на канала ги маха
ALTER TABLE automation_rules
  ADD COLUMN IF NOT EXISTS channel_ref uuid REFERENCES notification_channels(id) ON DELETE CASCADE;
CREATE UNIQUE INDEX IF NOT EXISTS automation_rules_parity_idx
  ON automation_rules (channel_ref, name) WHERE origin = 'parity';
