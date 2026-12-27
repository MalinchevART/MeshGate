-- №14: тесни токени — срок, лимит заявки/мин, разрешени IP, цели на write:outbound.
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS expires_at timestamptz;
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS rate_limit_per_min integer;
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS allowed_ips jsonb NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS outbound_targets jsonb NOT NULL DEFAULT '[]'::jsonb;
