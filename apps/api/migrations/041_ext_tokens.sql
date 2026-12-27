-- Ф9 „Федерация": обхвати (scopes) на API токените за /v1/ext/*, последна употреба,
-- и флаг ext_allowed на целите на OutboundGateway (външен токен праща САМО към изрично разрешена цел).
-- Съществуващите токени (n8n, интеграции) получават read:* — обратна съвместимост;
-- нови токени без явни обхвати също получават read:* (виж routes/integration.py).
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS scopes jsonb NOT NULL DEFAULT '["read:*"]'::jsonb;
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS last_used_at timestamptz;
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS last_used_ip text;

ALTER TABLE outbound_targets ADD COLUMN IF NOT EXISTS ext_allowed boolean NOT NULL DEFAULT false;
