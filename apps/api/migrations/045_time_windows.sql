-- Вълна 1 №19: правила по време. `active` = cron израз (Europe/Sofia, 5 полета), който
-- трябва да пасва на текущата минута, за да важи правилото; NULL = винаги.
ALTER TABLE filter_rules ADD COLUMN IF NOT EXISTS active text;
ALTER TABLE zone_policy  ADD COLUMN IF NOT EXISTS active text;
