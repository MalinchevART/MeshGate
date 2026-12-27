-- Ф4 „Firewall": правила за филтриране (policy engine), версии за undo,
-- броячи по минута. Номерът е 036 (по задание; в 06-plan.md е бил 022).

CREATE TABLE IF NOT EXISTS filter_rules (
    id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    name           text        NOT NULL,
    enabled        boolean     NOT NULL DEFAULT false,
    mode           text        NOT NULL DEFAULT 'dry_run' CHECK (mode IN ('enforce','dry_run')),
    stage          text        NOT NULL DEFAULT 'edge' CHECK (stage IN ('edge','core','egress')),
    priority       int         NOT NULL DEFAULT 100,
    match          jsonb       NOT NULL DEFAULT '{}',
    action         text        NOT NULL CHECK (action IN ('allow','deny','rate','tag')),
    params         jsonb       NOT NULL DEFAULT '{}',
    origin_context jsonb       NOT NULL DEFAULT '{}',   -- от къде е създадено (2 клика)
    expires_at     timestamptz,
    hits           bigint      NOT NULL DEFAULT 0,
    last_hit_at    timestamptz,
    created_by     text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS filter_rules_enabled_idx ON filter_rules (enabled, stage, priority);

-- Моментна снимка на правилото преди/след всяка промяна — undo връща
-- предишната версия (version 1 = създаване).
CREATE TABLE IF NOT EXISTS filter_rule_versions (
    rule_id  uuid        NOT NULL REFERENCES filter_rules(id) ON DELETE CASCADE,
    version  int         NOT NULL,
    snapshot jsonb       NOT NULL,
    ts       timestamptz NOT NULL DEFAULT now(),
    username text,
    note     text,
    PRIMARY KEY (rule_id, version)
);

-- verdict: deny | would_deny | pass (съвпадение на allow/rate под лимита) | tag
CREATE TABLE IF NOT EXISTS filter_counters_1m (
    rule_id uuid        NOT NULL REFERENCES filter_rules(id) ON DELETE CASCADE,
    minute  timestamptz NOT NULL,
    verdict text        NOT NULL CHECK (verdict IN ('deny','would_deny','pass','tag')),
    n       bigint      NOT NULL DEFAULT 0,
    PRIMARY KEY (rule_id, minute, verdict)
);
CREATE INDEX IF NOT EXISTS filter_counters_1m_minute_idx ON filter_counters_1m (minute);
