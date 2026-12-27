-- Ф0b (N1): идентичност на подателя. Досега device_key/регистърът/историята
-- се водеха по `!xxxx` от MQTT темата — а това е ГЕЙТЪТ, качил пакета, не
-- подателят (MeshPacket.from). Тук добавяме колоните за истинския подател
-- и гейта, и метаданните за качеството на имената (docs: 08 §4).
-- Миграцията е само адитивна (IF NOT EXISTS); старите редове се поправят с
-- tools/fix_n1.py (--dry-run по подразбиране).

ALTER TABLE packets ADD COLUMN IF NOT EXISTS from_node    text;   -- !hex, lower (подател)
ALTER TABLE packets ADD COLUMN IF NOT EXISTS gateway_node text;   -- !hex или тема/gw (гейт)
CREATE INDEX IF NOT EXISTS packets_from_node_ts_idx
    ON packets (from_node, ts DESC) WHERE from_node IS NOT NULL;
CREATE INDEX IF NOT EXISTS packets_gateway_node_ts_idx
    ON packets (gateway_node, ts DESC) WHERE gateway_node IS NOT NULL;

ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS name_source     text;  -- nodeinfo|map_report|alias|fix_n1
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS name_quality    text NOT NULL DEFAULT 'unknown';  -- ok|default|oversize|suspicious|unknown
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS long_name_bytes int;
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS last_name_at    timestamptz;
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS alias           text;  -- локален прякор (никога към mesh)
CREATE INDEX IF NOT EXISTS node_registry_alias_idx ON node_registry (lower(alias)) WHERE alias IS NOT NULL;

ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS source     text;
ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS gateway_id text;
ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS hw_model   int;
ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS role       int;
ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS seen_count int NOT NULL DEFAULT 1;
ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS last_seen  timestamptz;
ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS long_raw   text;  -- суровото име преди нормализация
ALTER TABLE node_names_history ADD COLUMN IF NOT EXISTS short_raw  text;
