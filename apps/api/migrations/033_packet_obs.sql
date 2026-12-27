-- Ф1 „Атрибуция": packet_obs = ухо (подател × пакет × гейт × мост) на ден.
-- Заменя packet_heard (016), който беше с ключ само packet_id (колизии между
-- податели) и без мост. Миграциите 027–032 са запазени за автоматизацията.
--
-- Дялове по ДЕН. Ключът на дяла е колоната day (UTC денят на first_ts) —
-- unique индекс върху дялована таблица трябва да съдържа ключа на дяла, а
-- „едно ухо на ден" изисква ключът да е ден, не момент. Дялът се казва
-- packet_obs_YYYYMMDD. Създаването/триенето се прави от app (ObsWriter/
-- retention) и от функцията по-долу; тук се създават дялове за днес-1..днес+7.

CREATE TABLE IF NOT EXISTS packet_obs (
    mesh_from  bigint      NOT NULL,            -- MeshPacket.from (uint32)
    packet_id  bigint      NOT NULL,            -- MeshPacket.id
    gateway_id text        NOT NULL,            -- !hex (lower) или тема/gw
    bridge_id  uuid,                            -- NULL = директен гейт
    day        date        NOT NULL,            -- UTC денят на first_ts (ключ на дяла)
    first_ts   timestamptz NOT NULL,
    last_ts    timestamptz NOT NULL,
    copies     int         NOT NULL DEFAULT 1,
    channel    text,
    portnum    smallint,
    hop_start  smallint,
    hop_limit  smallint,
    via_mqtt   boolean,
    rx_snr     real,
    rx_rssi    int,
    size       int
) PARTITION BY RANGE (day);

CREATE UNIQUE INDEX IF NOT EXISTS packet_obs_uq
    ON packet_obs (mesh_from, packet_id, gateway_id,
                   (coalesce(bridge_id, '00000000-0000-0000-0000-000000000000'::uuid)), day);
CREATE INDEX IF NOT EXISTS packet_obs_packet_idx ON packet_obs (packet_id, mesh_from);
CREATE INDEX IF NOT EXISTS packet_obs_gw_ts_idx  ON packet_obs (gateway_id, first_ts);

CREATE OR REPLACE FUNCTION packet_obs_ensure_partition(d date) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE pname text := 'packet_obs_' || to_char(d, 'YYYYMMDD');
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS %I PARTITION OF packet_obs FOR VALUES FROM (%L) TO (%L)',
        pname, d, d + 1);
    RETURN pname;
END $$;

CREATE OR REPLACE FUNCTION packet_obs_ensure_partitions(p_from date, p_days int) RETURNS int
LANGUAGE plpgsql AS $$
BEGIN
    FOR i IN 0..p_days LOOP
        PERFORM packet_obs_ensure_partition(p_from + i);
    END LOOP;
    RETURN p_days + 1;
END $$;

SELECT packet_obs_ensure_partitions(((now() AT TIME ZONE 'UTC')::date) - 1, 8);

-- packet_heard → съвместим изглед над packet_obs. Старата таблица остава
-- като packet_heard_legacy (празни от записи; старее по retention) и се
-- чете само като резерва от /packets/{id}/heard.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE c.relname = 'packet_heard' AND c.relkind = 'r'
                 AND n.nspname = current_schema()) THEN
        ALTER TABLE packet_heard RENAME TO packet_heard_legacy;
        ALTER INDEX IF EXISTS packet_heard_pkey RENAME TO packet_heard_legacy_pkey;
        ALTER INDEX IF EXISTS packet_heard_first_ts_idx RENAME TO packet_heard_legacy_first_ts_idx;
    END IF;
END $$;

CREATE OR REPLACE VIEW packet_heard AS
    SELECT packet_id, gateway_id,
           min(first_ts) AS first_ts, max(last_ts) AS last_ts,
           sum(copies)::int AS copies
      FROM packet_obs
     GROUP BY packet_id, gateway_id;

-- Атрибуция в самия пакет (само адитивно)
ALTER TABLE packets ADD COLUMN IF NOT EXISTS mesh_packet_id bigint;
ALTER TABLE packets ADD COLUMN IF NOT EXISTS portnum        smallint;
ALTER TABLE packets ADD COLUMN IF NOT EXISTS channel        text;
ALTER TABLE packets ADD COLUMN IF NOT EXISTS bridge_id      uuid;
ALTER TABLE packets ADD COLUMN IF NOT EXISTS hop_start      smallint;
ALTER TABLE packets ADD COLUMN IF NOT EXISTS hop_limit      smallint;
ALTER TABLE packets ADD COLUMN IF NOT EXISTS via_mqtt       boolean;
CREATE INDEX IF NOT EXISTS packets_from_meshid_idx
    ON packets (from_node, mesh_packet_id) WHERE mesh_packet_id IS NOT NULL;
