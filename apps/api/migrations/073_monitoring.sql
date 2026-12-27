-- „Предпочитани“ устройства (звездата във „Възли“, „Гейтове“ и „Карта“): един списък за цялата програма
CREATE TABLE IF NOT EXISTS favorites (
  node_id  text PRIMARY KEY,
  added_by text,
  added_at timestamptz NOT NULL DEFAULT now()
);
-- Обикновената роля (CLIENT = 0) не се праща по мрежата: възел, казал името си без роля, е CLIENT, не „неизвестна“
UPDATE node_registry SET role = 0 WHERE role IS NULL AND name_source = 'nodeinfo';
-- За препрочитането на заключените пакети и за бързите изгледи в „Пакети“
CREATE INDEX IF NOT EXISTS packets_enc_idx ON packets (ts, id) WHERE packet_type = 'meshtastic-encrypted' AND NOT pki;
