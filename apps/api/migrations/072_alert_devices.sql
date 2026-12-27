-- „Кажи ми, когато…“ само за избрани устройства (празно = за всички)
ALTER TABLE simple_alerts ADD COLUMN IF NOT EXISTS device_ids jsonb NOT NULL DEFAULT '[]';
