-- Етап 4 „Локален суб-мост като точка" (план защитна стена и ротиране).
-- Локален мост = софтуер от комплекта (MeshControl пръв, после Окото и Вигито), свързан
-- към нашия брокер с ЛИЧЕН акаунт — отделен за всяко копие на софтуера (инсталация).
-- Акаунтът решава какво може: пише в мрежата само по одобрените канали (write_channels);
-- чете всички канали или само избраните (read_channels NULL = всички).
-- Правата живеят в EMQX (ACL); тук е източникът, от който се сглобяват.

ALTER TABLE mqtt_credentials
    ADD COLUMN IF NOT EXISTS instance       text,                         -- „шкаф", „вкъщи"… (NULL = общ за продукта)
    ADD COLUMN IF NOT EXISTS write_channels jsonb NOT NULL DEFAULT '[]',  -- може да пише само тук
    ADD COLUMN IF NOT EXISTS read_channels  jsonb,                        -- NULL = чете всички канали
    ADD COLUMN IF NOT EXISTS acl_applied_at timestamptz,                  -- кога правата са записани в EMQX
    ADD COLUMN IF NOT EXISTS acl_error      text,                         -- последната грешка от EMQX (NULL = наред)
    ADD COLUMN IF NOT EXISTS password_set_at timestamptz;                 -- кога е дадена/сменена паролата

CREATE UNIQUE INDEX IF NOT EXISTS mqtt_credentials_suite_instance_uq
    ON mqtt_credentials (product, instance) WHERE kind = 'suite' AND instance IS NOT NULL;
