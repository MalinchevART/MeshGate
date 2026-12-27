-- N&M Control Center (ADR-012): регистър на услугите, заявки за разгръщане,
-- обща времева линия на събитията nm.event.v1.

CREATE TABLE IF NOT EXISTS center_services (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    product      text NOT NULL,
    instance     text NOT NULL DEFAULT 'main',
    version      text,
    ui_url       text,
    api_url      text,
    -- online | offline | degraded | unknown
    status       text NOT NULL DEFAULT 'unknown',
    health       text,                 -- ok | degraded | down (каквото продуктът обяви)
    reason       text,                 -- последната причина (проба/LWT/…)
    last_seen    timestamptz,
    -- managed = разгърнат в този compose стек; external = свързан по URL + токен
    deploy_mode  text NOT NULL DEFAULT 'external' CHECK (deploy_mode IN ('managed', 'external')),
    -- откъде знаем за него: mqtt | probe | connect | static
    source       text NOT NULL DEFAULT 'mqtt',
    token_enc    bytea,                -- Fernet (същият ключ като тайните на каналите)
    meta         jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (product, instance)
);

CREATE TABLE IF NOT EXISTS center_jobs (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    product      text NOT NULL,
    action       text NOT NULL,        -- up | stop | restart | pull
    -- queued | running | succeeded | failed | manual | canceled
    state        text NOT NULL DEFAULT 'queued',
    requested_by text,
    manual_cmd   text,                 -- точната команда, ако deployer-ът не работи
    progress     jsonb NOT NULL DEFAULT '[]'::jsonb,   -- [{ts, line}]
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    started_at   timestamptz,
    finished_at  timestamptz
);
CREATE INDEX IF NOT EXISTS center_jobs_created_idx ON center_jobs (created_at DESC);
CREATE INDEX IF NOT EXISTS center_jobs_state_idx ON center_jobs (state) WHERE state IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS center_events (
    id           uuid PRIMARY KEY,
    ts           timestamptz NOT NULL,
    received_at  timestamptz NOT NULL DEFAULT now(),
    product      text NOT NULL,
    instance     text NOT NULL,
    kind         text NOT NULL,
    severity     text NOT NULL DEFAULT 'info',
    title        text,
    subject      jsonb,
    data         jsonb NOT NULL DEFAULT '{}'::jsonb,
    links        jsonb,
    topic        text
);
CREATE INDEX IF NOT EXISTS center_events_ts_idx ON center_events (ts DESC);
CREATE INDEX IF NOT EXISTS center_events_product_ts_idx ON center_events (product, ts DESC);
