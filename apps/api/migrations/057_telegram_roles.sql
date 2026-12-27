-- №32 Telegram: чат ↔ роля на Гейта, команди и бутони (входящ канал).
-- Роли: viewer (само четене: /gw /bridge), operator (+ /ack /mute /send), admin.
CREATE TABLE IF NOT EXISTS telegram_chats (
  id         bigserial PRIMARY KEY,
  channel_id uuid NOT NULL REFERENCES notification_channels(id) ON DELETE CASCADE,
  chat_id    text NOT NULL,
  role       text NOT NULL DEFAULT 'viewer' CHECK (role IN ('viewer','operator','admin')),
  label      text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (channel_id, chat_id)
);
-- позиция в getUpdates (offset) на канал
CREATE TABLE IF NOT EXISTS telegram_offsets (
  channel_id uuid PRIMARY KEY REFERENCES notification_channels(id) ON DELETE CASCADE,
  next_offset bigint NOT NULL DEFAULT 0
);
-- „/mute 1h“: канал, заглушен до време (критичното минава винаги)
ALTER TABLE notification_channels ADD COLUMN IF NOT EXISTS muted_until timestamptz;
