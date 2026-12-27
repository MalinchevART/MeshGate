-- Е1 (12.12.2026): радиото, вързано към собствения MeshControl (локален мост),
-- минава направо в зоната на MeshControl — без опознаване и не влиза в списъците на точките.
-- Познава се по акаунта на публикуващия (mg_user от EMQX): пакетите с гейт = радиото идват
-- с личния акаунт на моста (mqtt_credentials.kind = 'suite').
--   via_suite      — акаунтът на моста, през който е чуто радиото
--   via_suite_at   — последното такова чуване
--   other_user_at  — последното качване на същия гейт с ДРУГ акаунт (тогава е и истински гейт)
ALTER TABLE gateways
    ADD COLUMN IF NOT EXISTS via_suite uuid REFERENCES mqtt_credentials(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS via_suite_at timestamptz,
    ADD COLUMN IF NOT EXISTS other_user_at timestamptz;
