-- ФZ „Зони на трафика" + Ф5 „собствени/външни гейтове" (ADR-011).
-- Миграции 029–032 са запазени за автоматизацията.

-- зона на пакета (източникът): internal | own | external | bridge:<id> | iot | ha
ALTER TABLE packets    ADD COLUMN IF NOT EXISTS zone text;
ALTER TABLE packet_obs ADD COLUMN IF NOT EXISTS zone text;

-- Броячи на потоците между зони: минута × src × dst × verdict.
-- verdict: allow | deny | monitor (monitor = би било deny, пуснато). dst='core' е
-- обикновеният входящ трафик към MeshGate (не е клетка на матрицата).
CREATE TABLE IF NOT EXISTS zone_counters_1m (
    minute   timestamptz NOT NULL,
    src_zone text        NOT NULL,
    dst_zone text        NOT NULL,
    verdict  text        NOT NULL CHECK (verdict IN ('allow','deny','monitor')),
    n        bigint      NOT NULL DEFAULT 0,
    PRIMARY KEY (minute, src_zone, dst_zone, verdict)
);
CREATE INDEX IF NOT EXISTS zone_counters_1m_minute_idx ON zone_counters_1m (minute);

-- Матрица: src/dst приемат '*' и 'bridge:*'. Липсваща двойка = allow.
CREATE TABLE IF NOT EXISTS zone_policy (
    src_zone   text        NOT NULL,
    dst_zone   text        NOT NULL,
    action     text        NOT NULL CHECK (action IN ('allow','deny','monitor')),
    params     jsonb       NOT NULL DEFAULT '{}',
    note       text,
    updated_by text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (src_zone, dst_zone)
);
INSERT INTO zone_policy (src_zone, dst_zone, action, params, note, updated_by) VALUES
  ('bridge:*','own',      'deny',   '{}',                    'публичен брокер → наши гейтове', 'default'),
  ('bridge:*','air',      'deny',   '{}',                    'публичен брокер → радио ефир', 'default'),
  ('bridge:*','internal', 'deny',   '{}',                    'публичен брокер → вътрешен протокол', 'default'),
  ('external','internal', 'deny',   '{}',                    'чужд гейт/клиент → вътрешен протокол', 'default'),
  ('external','air',      'deny',   '{}',                    'чужд гейт → радио ефир', 'default'),
  ('iot',     'air',      'deny',   '{}',                    'IoT → радио ефир', 'default'),
  ('iot',     'own',      'deny',   '{}',                    'IoT → собствени гейтове', 'default'),
  ('own',     'bridge:*', 'monitor','{"allow_channels": []}','uplink към публичен брокер (само избрани канали)', 'default')
ON CONFLICT (src_zone, dst_zone) DO NOTHING;

-- Вид на MQTT креденшъла: client (по подразбиране) | suite (продукт от комплекта,
-- нм/<product>/#) | ha | iot | gateway (привързан към гейт id, Ф5).
ALTER TABLE mqtt_credentials
    ADD COLUMN IF NOT EXISTS kind    text NOT NULL DEFAULT 'client'
        CHECK (kind IN ('client','suite','ha','iot','gateway')),
    ADD COLUMN IF NOT EXISTS product text;
