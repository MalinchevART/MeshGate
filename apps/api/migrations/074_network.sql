-- „Мрежа и трафик“: на кого е акаунтът, пълно четене през външен мост, свързване на канали между мостове и гейтове,
-- предложения за филтри, отказани опити за вход.

-- „Чий е?“: mine (мой) · friend (на приятел) · unknown (непознат, със собствен акаунт) · public (обществен)
ALTER TABLE mqtt_credentials ADD COLUMN IF NOT EXISTS owner text CHECK (owner IN ('mine', 'friend', 'unknown', 'public'));
ALTER TABLE mqtt_credentials ADD COLUMN IF NOT EXISTS label text;
ALTER TABLE bridge_configs   ADD COLUMN IF NOT EXISTS owner text CHECK (owner IN ('mine', 'friend', 'unknown', 'public'));
-- с кой акаунт гейтът качва направо (името идва от брокера, не от пакета)
ALTER TABLE gateways ADD COLUMN IF NOT EXISTS last_user text;
ALTER TABLE gateways ADD COLUMN IF NOT EXISTS last_user_at timestamptz;
-- отговорът „Чий е?“ за гейт без свой акаунт (идва през външен мост); записаното тук е пред акаунта
ALTER TABLE gateways ADD COLUMN IF NOT EXISTS owner text CHECK (owner IN ('mine', 'friend', 'unknown', 'public'));

-- „Четем всичко“: правилата „непознат канал“, опознаването и лимитът на нивото не важат навътре за точката
ALTER TABLE endpoints ADD COLUMN IF NOT EXISTS read_all boolean NOT NULL DEFAULT false;
-- сегашните гейтове са опознати: остават на нивото си, входът им е отворен
UPDATE endpoints SET read_all = true, learn_full_at = coalesce(learn_full_at, now())
 WHERE (kind = 'gateway' AND trust_level = 4)
    OR (kind = 'remote_bridge' AND ref_id IN (SELECT id::text FROM bridge_configs WHERE direction <> 'outbound'));

-- Обществените канали на мрежата в България (ключ AQ==) са списък 1
INSERT INTO known_channels (channel, source, list_no) VALUES ('Bulgaria', 'manual', 1), ('Sofia', 'manual', 1), ('Samokov', 'manual', 1)
ON CONFLICT (channel) DO UPDATE SET list_no = 1, source = 'manual';

-- Цел на изхода: гейт (ефир) или канал зад външен мост
ALTER TABLE outbound_targets ADD COLUMN IF NOT EXISTS bridge_id uuid REFERENCES bridge_configs(id) ON DELETE CASCADE;
-- Свързване на канали: кой възел може да минава, до кого, само с тези думи, кога важи, коя връзка
ALTER TABLE channel_relays ADD COLUMN IF NOT EXISTS only_from bigint[];
ALTER TABLE channel_relays ADD COLUMN IF NOT EXISTS only_to   bigint;
ALTER TABLE channel_relays ADD COLUMN IF NOT EXISTS words     text[];
ALTER TABLE channel_relays ADD COLUMN IF NOT EXISTS active    text;
ALTER TABLE channel_relays ADD COLUMN IF NOT EXISTS group_id  uuid;

-- Предложенията за филтри, на които е казано „Остави“ (until) или „Не ме питай повече“ (until IS NULL)
CREATE TABLE IF NOT EXISTS noise_ignores (
  kind  text NOT NULL CHECK (kind IN ('node', 'gateway', 'bridge')),
  ref_id text NOT NULL,
  until timestamptz,
  by_user text,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (kind, ref_id)
);
-- Автоматичните филтри „шумен възел“ стават предложения (списък, подреден по шум); включените наистина остават
DELETE FROM filter_rules WHERE origin_context->>'auto' = 'noisy' AND mode = 'dry_run';

CREATE TABLE IF NOT EXISTS mqtt_denied (
  id bigserial PRIMARY KEY,
  ts timestamptz NOT NULL DEFAULT now(),
  username text, client_id text, ip text, reason text
);
CREATE INDEX IF NOT EXISTS mqtt_denied_ts_idx ON mqtt_denied (ts DESC);

-- Остатъци от тестове: пишат в теми, които никой не чете, и пълнят списъка с гейтове
DELETE FROM routing_rules WHERE name IN ('low-battery-alarm', 'longfast-to-routed') AND created_by = 'admin';
DELETE FROM bridge_configs WHERE name ~ '^br-[0-9a-f]{8}$' AND remote_host IN ('remote-broker', 'meshgate-remote-broker');
