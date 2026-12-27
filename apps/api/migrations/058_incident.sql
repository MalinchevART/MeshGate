-- №34: режим „инцидент“ — замразена давност, закачен прозорец, бележник
CREATE TABLE IF NOT EXISTS incidents (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    title       text        NOT NULL,
    started_at  timestamptz NOT NULL DEFAULT now(),
    window_from timestamptz NOT NULL,
    ended_at    timestamptz,
    started_by  text,
    ended_by    text,
    summary     text
);
CREATE UNIQUE INDEX IF NOT EXISTS incidents_one_active_uq ON incidents ((true)) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS incidents_started_idx ON incidents (started_at DESC);

CREATE TABLE IF NOT EXISTS incident_notes (
    id          bigserial   PRIMARY KEY,
    incident_id uuid        NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    ts          timestamptz NOT NULL DEFAULT now(),
    author      text,
    kind        text        NOT NULL DEFAULT 'note',   -- note | start | end
    text        text        NOT NULL
);
CREATE INDEX IF NOT EXISTS incident_notes_idx ON incident_notes (incident_id, ts);
