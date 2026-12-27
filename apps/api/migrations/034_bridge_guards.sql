-- Ф2 „Защити на моста": настройки на защитите по мост, минутни броячи, роля и
-- регионален филтър. Миграциите 027–032 са запазени за автоматизацията, 033 е
-- packet_obs. Съществуващите мостове запазват днешното поведение: ехо и
-- дубликатите са enforce (както досега), ВСИЧКИ нови защити са monitor —
-- т.е. само броят „щеше да спре", докато собственикът не ги превключи.

ALTER TABLE bridge_configs
  ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'public_feed'
    CHECK (role IN ('public_feed','peer','downlink','lab')),
  ADD COLUMN IF NOT EXISTS region_filter text;

CREATE TABLE IF NOT EXISTS bridge_guards (
  bridge_id uuid NOT NULL REFERENCES bridge_configs(id) ON DELETE CASCADE,
  guard     text NOT NULL,
  enabled   boolean NOT NULL DEFAULT true,
  mode      text NOT NULL DEFAULT 'monitor' CHECK (mode IN ('enforce','monitor')),
  params    jsonb NOT NULL DEFAULT '{}',
  PRIMARY KEY (bridge_id, guard)
);

CREATE TABLE IF NOT EXISTS bridge_counters_1m (
  bridge_id uuid        NOT NULL REFERENCES bridge_configs(id) ON DELETE CASCADE,
  minute    timestamptz NOT NULL,
  guard     text        NOT NULL,
  verdict   text        NOT NULL CHECK (verdict IN ('pass','block','would_block')),
  n         bigint      NOT NULL DEFAULT 0,
  PRIMARY KEY (bridge_id, minute, guard, verdict)
);
CREATE INDEX IF NOT EXISTS bridge_counters_1m_minute_idx ON bridge_counters_1m (minute);

-- Начално запълване за вече съществуващите мостове.
INSERT INTO bridge_guards (bridge_id, guard, enabled, mode, params)
SELECT b.id, g.guard, true, g.mode,
       CASE WHEN g.guard = 'rate_bridge'
            THEN jsonb_build_object('per_min', b.rate_limit_per_min) ELSE g.params::jsonb END
  FROM bridge_configs b
 CROSS JOIN (VALUES
   ('echo',             'enforce', '{}'),
   ('same_bridge_dup',  'enforce', '{"ttl_s": 120}'),
   ('cross_bridge_dup', 'enforce', '{"ttl_s": 120}'),
   ('rate_bridge',      'enforce', '{}'),
   ('malformed',        'monitor', '{}'),
   ('loop_via_mqtt',    'monitor', '{}'),
   ('own_gateway_echo', 'monitor', '{"gateway_ids": []}'),
   ('rate_gateway',     'monitor', '{"per_min": 120}'),
   ('rate_node',        'monitor', '{"per_min": 30}'),
   ('size_max',         'monitor', '{"max_bytes": 512}'),
   ('portnum',          'monitor', '{"allow": [], "deny": []}'),
   ('channel',          'monitor', '{"allow": [], "deny": []}'),
   ('region',           'monitor', '{}'),
   ('hop_sanity',       'monitor', '{"max_hops": 7}'),
   ('stale',            'monitor', '{"max_age_s": 3600}')
 ) AS g(guard, mode, params)
ON CONFLICT DO NOTHING;
