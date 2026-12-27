-- №12: „Преди/след“ при промяна. Всяка промяна на филтър, защита, мост или зона оставя маркер
-- (change_marks), изведен от audit_log с тригер — така хваща всички пътища, не само един помощник.
-- Маркерът върху графиките е вертикална чертичка; сравнението 1 ч преди / 1 ч след се смята при заявка
-- (app/changes.py) от packet_obs и броячите. subject: uuid на филтъра (kind=filter) или на моста
-- (kind=guard|bridge, ако мостът още съществува); за зона и изтрит мост е NULL (цялата мрежа).
CREATE TABLE IF NOT EXISTS change_marks (
    id       bigserial   PRIMARY KEY,
    audit_id bigint      UNIQUE,
    ts       timestamptz NOT NULL,
    kind     text        NOT NULL CHECK (kind IN ('filter', 'guard', 'bridge', 'zone')),
    action   text        NOT NULL,
    subject  text,
    name     text,
    username text,
    details  jsonb       NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS change_marks_ts_idx ON change_marks (ts DESC);
CREATE INDEX IF NOT EXISTS change_marks_subject_idx ON change_marks (kind, subject, ts DESC);

CREATE OR REPLACE FUNCTION audit_change_kind(a text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN a IN ('filter.activate', 'filter.undo', 'filter.delete') THEN 'filter'
        WHEN a = 'bridge.guard.update' THEN 'guard'
        WHEN a IN ('bridge.create', 'bridge.delete', 'bridge.enable', 'bridge.disable') THEN 'bridge'
        WHEN a = 'zone.policy' THEN 'zone'
    END
$$;

CREATE OR REPLACE FUNCTION audit_mark_insert(a audit_log) RETURNS void LANGUAGE plpgsql AS $$
DECLARE k text := audit_change_kind(a.action); subj text; nm text;
BEGIN
    IF k IS NULL THEN RETURN; END IF;
    IF k = 'filter' THEN
        subj := a.entity_id; nm := coalesce(a.details->>'name', a.entity_id);
    ELSIF k IN ('guard', 'bridge') THEN
        SELECT id::text INTO subj FROM bridge_configs WHERE name = a.entity_id;
        nm := a.entity_id;
    ELSE
        subj := NULL; nm := NULL;
    END IF;
    INSERT INTO change_marks (audit_id, ts, kind, action, subject, name, username, details)
    VALUES (a.id, a.ts, k, a.action, subj, nm, a.username, a.details)
    ON CONFLICT (audit_id) DO NOTHING;
END $$;

CREATE OR REPLACE FUNCTION audit_to_change_mark() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM audit_mark_insert(NEW);
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS audit_change_mark_trg ON audit_log;
CREATE TRIGGER audit_change_mark_trg AFTER INSERT ON audit_log
    FOR EACH ROW WHEN (audit_change_kind(NEW.action) IS NOT NULL)
    EXECUTE FUNCTION audit_to_change_mark();

-- историята от вече записания одит (последната година)
SELECT audit_mark_insert(a) FROM audit_log a
 WHERE a.ts > now() - interval '365 days' AND audit_change_kind(a.action) IS NOT NULL;
