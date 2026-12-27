-- Етап 1 „Точка на връзка" (план защитна стена и ротиране, 18.11.2026).
-- Точката е ОБЩИЯТ поглед върху вече съществуващите таблици — gateways,
-- bridge_configs и mqtt_credentials (kind='suite') остават източникът на истината.
-- Тук се пази само това, което е свойство на точката: нивото на доверие (0–7),
-- кой го е сменил, бележка. Редовете се поддържат от app/endpoints/sync.py.
--
-- Стълба на доверието (по-малко число = повече доверие):
--   0 ядро (не е точка) · 1 доверен гейт · 2 MeshControl · 3 Окото/Вигито ·
--   4 недоверена локална точка · 5 доверен външен мост · 6 публичен външен мост ·
--   7 резерв (IoT, други MQTT устройства)
-- trust_default е предложението на системата; trust_level е действащото.
-- В етап 1 нивото само се записва и показва — трафикът го ползва от етап 3.

CREATE TABLE IF NOT EXISTS endpoints (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind          text NOT NULL
                  CHECK (kind IN ('gateway', 'local_bridge', 'remote_bridge', 'iot')),
    ref_id        text NOT NULL,             -- gateways.gateway_id | bridge_configs.id | mqtt_credentials.id
    name          text,
    trust_default smallint NOT NULL CHECK (trust_default BETWEEN 1 AND 7),
    trust_level   smallint NOT NULL CHECK (trust_level BETWEEN 1 AND 7),
    trust_set_by  text,                      -- NULL = следва предложението на системата
    trust_set_at  timestamptz,
    credential_id uuid REFERENCES mqtt_credentials(id) ON DELETE SET NULL,
    notes         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kind, ref_id)
);
CREATE INDEX IF NOT EXISTS endpoints_kind_idx ON endpoints (kind, trust_level);
