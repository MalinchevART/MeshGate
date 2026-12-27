-- Известия: видимост от край до край.
-- 1) журналът пази кой е получателят, за колко ms е отговорил доставчикът,
--    кое е събитието-повод (препратка) и защо е пратено;
-- 2) каналът помни последната си проверка и последната грешка (за таблото);
-- 3) прости правила „Кажи ми, когато…“ са правила на автоматизацията с origin='simple'.
ALTER TABLE notification_log
  ADD COLUMN IF NOT EXISTS recipient text,
  ADD COLUMN IF NOT EXISTS latency_ms int,
  ADD COLUMN IF NOT EXISTS event_ref text,
  ADD COLUMN IF NOT EXISTS reason text;
CREATE INDEX IF NOT EXISTS idx_notification_log_channel_ts ON notification_log (channel_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_notification_log_status_ts ON notification_log (status, ts DESC);

ALTER TABLE notification_channels
  ADD COLUMN IF NOT EXISTS last_ok_at timestamptz,
  ADD COLUMN IF NOT EXISTS last_ok_ms int,
  ADD COLUMN IF NOT EXISTS last_error text,
  ADD COLUMN IF NOT EXISTS last_error_at timestamptz,
  ADD COLUMN IF NOT EXISTS last_test_at timestamptz,
  ADD COLUMN IF NOT EXISTS last_test_ok boolean;

ALTER TABLE automation_rules DROP CONSTRAINT IF EXISTS automation_rules_origin_check;
ALTER TABLE automation_rules
  ADD CONSTRAINT automation_rules_origin_check CHECK (origin IN ('user','parity','simple'));

-- състоянието на превключвателите „Кажи ми, когато…“
CREATE TABLE IF NOT EXISTS simple_alerts (
  key         text PRIMARY KEY,
  enabled     boolean NOT NULL DEFAULT false,
  channel_ids jsonb NOT NULL DEFAULT '[]',
  quiet_start text,
  quiet_end   text,
  rule_id     uuid REFERENCES automation_rules(id) ON DELETE SET NULL,
  updated_at  timestamptz NOT NULL DEFAULT now()
);
