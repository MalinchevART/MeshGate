-- №11: авто-предложения. Фонова проверка (analytics/advisor.py) записва съвети с
-- доказателство и действие; операторът ги приема / скрива. Съветът НИКОГА не действа сам.
--   key        — дедуп: kind|subject (един ред на съвет)
--   title/body/why — {"bg": …, "en": …}
--   evidence   — {"period_h": 24, "numbers": {…}, "chart": [{key, value}]}
--   action     — {"type": "filter", "context": {…}} | {"type": "guard_mode", "bridge_id", "guard", "mode"}
--   status     — open | accepted | hidden; accepted/hidden не се връщат до hidden_until
CREATE TABLE IF NOT EXISTS advisor_items (
    id           bigserial   PRIMARY KEY,
    key          text        NOT NULL UNIQUE,
    kind         text        NOT NULL,
    subject_type text,
    subject      text,
    severity     text        NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warn')),
    title        jsonb       NOT NULL,
    body         jsonb       NOT NULL,
    why          jsonb       NOT NULL,
    evidence     jsonb       NOT NULL DEFAULT '{}',
    action       jsonb       NOT NULL DEFAULT '{}',
    status       text        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'accepted', 'hidden')),
    hidden_until timestamptz,
    decided_by   text,
    decided_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_seen    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS advisor_items_status_idx ON advisor_items (status, last_seen DESC);
