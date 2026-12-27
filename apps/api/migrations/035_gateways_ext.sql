-- Ф3 „Матрица гейт × мост": разширение на регистъра на гейтовете и часов
-- агрегат gw_bridge_1h (пълни се от app/ingest/gw_rollup.py на 5 мин).
-- Миграции 027–032 са запазени за автоматизацията.

ALTER TABLE gateways
  ADD COLUMN IF NOT EXISTS trust text NOT NULL DEFAULT 'observed'
    CHECK (trust IN ('unknown','observed','trusted')),
  ADD COLUMN IF NOT EXISTS credential_id uuid REFERENCES mqtt_credentials(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS node_num bigint,
  ADD COLUMN IF NOT EXISTS notes text;

-- !xxxxxxxx → числов номер на възела (за останалите го попълва rollup-ът)
UPDATE gateways SET node_num = ('x' || substr(gateway_id, 2))::bit(32)::bigint
 WHERE node_num IS NULL AND gateway_id ~ '^![0-9a-f]{8}$';

-- Час × гейт × мост. bridge_id NULL = директен гейт; PK ползва неналовия
-- ключ bridge_key (нулев uuid за директните), за да е уникален и за NULL.
--   packets     — уши (един пакет, чут през това ухо, се брои веднъж)
--   unique_pkts — пакети, чути в часа САМО през този гейт (никой друг гейт)
--   first_wins  — ухото е с най-ранен first_ts за пакета (при равенство: един победител)
--   dup_copies  — повторени копия на ухото (сума на copies-1)
CREATE TABLE IF NOT EXISTS gw_bridge_1h (
  gateway_id text        NOT NULL,
  bridge_id  uuid,
  bridge_key uuid        NOT NULL GENERATED ALWAYS AS
             (coalesce(bridge_id, '00000000-0000-0000-0000-000000000000'::uuid)) STORED,
  hour       timestamptz NOT NULL,
  packets    int         NOT NULL DEFAULT 0,
  unique_pkts int        NOT NULL DEFAULT 0,
  first_wins int         NOT NULL DEFAULT 0,
  dup_copies int         NOT NULL DEFAULT 0,
  PRIMARY KEY (gateway_id, bridge_key, hour)
);
CREATE INDEX IF NOT EXISTS gw_bridge_1h_hour_idx ON gw_bridge_1h (hour);

-- сканиране на прозорец по first_ts (rollup и API за ≤48 ч)
CREATE INDEX IF NOT EXISTS packet_obs_first_ts_idx ON packet_obs (first_ts);
