-- Ф12 „OutboundGateway" (08-plan-automation §2, A7/A8): единственият изход към
-- радио ефира. Allowlist на целите (firewall), журнал на заявките и частите им.
-- Номер 029 е запазен за тази фаза (027–028 = Ф11, 030 = чат мостове).

-- Разрешени цели: канал + ТВЪРДО определен собствен (trusted) TX гейт.
-- Без редове = нищо не може да излезе в ефира (дори в simulate заявките се отказват).
CREATE TABLE IF NOT EXISTS outbound_targets (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name           text NOT NULL UNIQUE,
  enabled        boolean NOT NULL DEFAULT true,
  channel        text NOT NULL,                       -- име на канала (LongFast, MeshGate …)
  channel_index  integer NOT NULL DEFAULT 0 CHECK (channel_index BETWEEN 0 AND 7),
  gateway_id     text NOT NULL,                       -- !xxxxxxxx; gateways.trust трябва да е 'trusted'
  root_topic     text NOT NULL DEFAULT 'msh/EU_868',  -- msh/<регион>[/…]
  preset         text,                                -- LONG_FAST … (за ефирното време); NULL = по името на канала
  ha_allowed     boolean NOT NULL DEFAULT false,
  nodered_allowed boolean NOT NULL DEFAULT false,
  n8n_allowed    boolean NOT NULL DEFAULT false,
  notes          text,
  created_by     text,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

-- Журнал: заявка → части → статус. parts = [{n, text, bytes, status, ts, airtime_ms, packet_id}]
-- status: accepted | queued | sent | simulated | rejected | failed | partial | expired
CREATE TABLE IF NOT EXISTS outbound_log (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  ts          timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  source      text NOT NULL,                  -- api|chat|bot|ha|nodered|n8n|schedule|probe|routing
  actor       text,                           -- потребител / правило
  rule        text,
  target_id   uuid,
  target_name text,
  channel     text,
  gateway_id  text,
  mode        text,                           -- simulate | json_downlink | protobuf
  kind        text NOT NULL DEFAULT 'text',   -- text | nodeinfo_request
  to_node     text,
  text        text,
  text_bytes  integer,
  chain_depth integer NOT NULL DEFAULT 0,
  status      text NOT NULL,
  reason      text,
  parts       jsonb NOT NULL DEFAULT '[]'::jsonb,
  airtime_ms  double precision NOT NULL DEFAULT 0,
  ctx         jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS outbound_log_ts_idx ON outbound_log (ts DESC);
CREATE INDEX IF NOT EXISTS outbound_log_status_idx ON outbound_log (status, ts DESC);
