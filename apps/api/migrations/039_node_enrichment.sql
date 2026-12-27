-- Ф6 „Обогатяване на непознати нодове" (06 §3 Т.9). Миграции 027–032 са запазени.
-- Пасивно: всяко наблюдение на атрибут (NODEINFO, MAP_REPORT, POSITION,
-- NEIGHBORINFO, TRACEROUTE, TELEMETRY, изведено) е ред в node_attr_obs с
-- източник и доверие; node_registry пази текущия статус unknown|partial|known.

-- Наблюдение на атрибут. Два вида:
--   „състояние" (имена, hw, роля, pubkey, firmware, регион…): един ред за различна
--     стойност (vkey = md5 на стойността) → историята на промените, seen_count брои повторенията;
--   „летливи" (position, device_metrics, neighbors, route…): един ред на
--     (нод, атрибут, източник, гейт, мост), стойността се замества с последната (vkey = '').
CREATE TABLE IF NOT EXISTS node_attr_obs (
    id         bigserial   PRIMARY KEY,
    node_id    text        NOT NULL,
    attr       text        NOT NULL,
    value      jsonb       NOT NULL,
    source     text        NOT NULL CHECK (source IN
               ('nodeinfo','mapreport','position','neighbor','traceroute','telemetry','probe','inferred')),
    confidence real        NOT NULL DEFAULT 0.5,
    gateway_id text,
    bridge_id  uuid,
    zone       text,
    vkey       text        NOT NULL DEFAULT '',
    seen_count int         NOT NULL DEFAULT 1,
    first_ts   timestamptz NOT NULL DEFAULT now(),
    ts         timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS node_attr_obs_uq
    ON node_attr_obs (node_id, attr, source, coalesce(gateway_id, ''),
                      (coalesce(bridge_id, '00000000-0000-0000-0000-000000000000'::uuid)), vkey);
CREATE INDEX IF NOT EXISTS node_attr_obs_node_idx ON node_attr_obs (node_id, attr, ts DESC);
CREATE INDEX IF NOT EXISTS node_attr_obs_ts_idx   ON node_attr_obs (ts);

ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS status           text NOT NULL DEFAULT 'unknown'
    CHECK (status IN ('unknown','partial','known'));
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS first_pubkey_fp  text;         -- TOFU: първият видян отпечатък
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS pubkey_changed_at timestamptz;
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS probe_attempts   int  NOT NULL DEFAULT 0;
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS last_probe_at    timestamptz;
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS last_position    jsonb;        -- {lat,lng,alt?,source,confidence,ts}
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS firmware         text;
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS hw_model         int;          -- вече има от 011; IF NOT EXISTS е безобиден
ALTER TABLE node_registry ADD COLUMN IF NOT EXISTS role             int;
CREATE INDEX IF NOT EXISTS node_registry_status_idx ON node_registry (status) WHERE status <> 'known';

-- TOFU за вече учени възли: първият известен отпечатък е текущият
UPDATE node_registry SET first_pubkey_fp = pubkey_fp WHERE first_pubkey_fp IS NULL AND pubkey_fp IS NOT NULL;
-- начален статус по вече събраното (NODEINFO име → known; друго име/hw → partial)
UPDATE node_registry SET status = CASE
    WHEN (long_name IS NOT NULL OR short_name IS NOT NULL) AND coalesce(name_source,'nodeinfo') <> 'map_report' THEN 'known'
    WHEN long_name IS NOT NULL OR short_name IS NOT NULL OR hw_model IS NOT NULL OR role IS NOT NULL THEN 'partial'
    ELSE 'unknown' END
 WHERE status = 'unknown';

-- Опашка/журнал на активните заявки (6b, изключено по подразбиране).
-- status: queued | simulated (Ф12 още няма OutboundGateway → само „би изпратил") | sent | failed | skipped
CREATE TABLE IF NOT EXISTS node_probe_queue (
    id           bigserial   PRIMARY KEY,
    node_id      text        NOT NULL,
    via_gateway  text,
    kind         text        NOT NULL DEFAULT 'nodeinfo',
    status       text        NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued','simulated','sent','failed','skipped')),
    reason       text,
    requested_by text        NOT NULL DEFAULT 'auto',    -- auto | <потребител>
    hops         smallint,
    channel_util real,
    created_at   timestamptz NOT NULL DEFAULT now(),
    executed_at  timestamptz
);
CREATE INDEX IF NOT EXISTS node_probe_queue_node_idx ON node_probe_queue (node_id, created_at DESC);
CREATE INDEX IF NOT EXISTS node_probe_queue_ts_idx   ON node_probe_queue (created_at);
