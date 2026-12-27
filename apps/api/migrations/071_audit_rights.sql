-- Одит, който не се трие и казва какво точно е сменено; права на отделен акаунт; спасителен вход.

-- ── права ────────────────────────────────────────────────────────────────────
ALTER TABLE users ADD COLUMN IF NOT EXISTS perms jsonb;          -- NULL = правата на ролята; иначе собствени за акаунта
ALTER TABLE users ADD COLUMN IF NOT EXISTS disabled_reason text;
ALTER TABLE roles ADD COLUMN IF NOT EXISTS customized boolean NOT NULL DEFAULT false;  -- вградена роля с променени права

-- ── спасителен вход (отделен от users: никой администратор не може да го пипне) ──
CREATE TABLE IF NOT EXISTS super_admin (
    id            int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    username      text NOT NULL,
    password_hash text NOT NULL,
    totp_enc      bytea NOT NULL,
    last_step     bigint NOT NULL DEFAULT 0,        -- един код важи само веднъж
    recovery      jsonb NOT NULL DEFAULT '[]'::jsonb,
    failed        int NOT NULL DEFAULT 0,
    locked_until  timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz
);

-- ── одит: откъде, с каква роля, защо, степен, верига ─────────────────────────
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS ip text;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS role text;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS reason text;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS req uuid;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS tier smallint NOT NULL DEFAULT 3;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS chain bigint;
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS hash bytea;
CREATE INDEX IF NOT EXISTS audit_log_req_idx ON audit_log (req) WHERE req IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS audit_log_chain_idx ON audit_log (chain) WHERE chain IS NOT NULL;

-- 1 = завинаги; 2 = поне година; 3 = може да се чисти
CREATE OR REPLACE FUNCTION audit_tier(a text) RETURNS smallint LANGUAGE sql IMMUTABLE AS $$
    SELECT (CASE
        WHEN a ~ '^(user|role|session|security|super|token|audit)\.' THEN 1
        WHEN a IN ('auth.login', 'auth.lockout', 'integration.token_create', 'integration.token_delete', 'broker.credential_create',
                   'broker.credential_delete', 'broker.suite_credential_create', 'local_bridge.password', 'local_bridge.create',
                   'local_bridge.rights', 'settings_pack.import', 'system.upgrade_prepare', 'config.change') THEN 1
        WHEN a ~ '^(auth|bridge|filter|zone|zone_level|routing|relay|gateway|endpoint|broker|local_bridge|integration|outbound|automation|hook|notify|ports|learning|known_channel|center|system|settings_pack|backup|capacity|device|incident|ha|probing|map_names|critical|analytics|ext|egress)\.' THEN 2
        ELSE 3 END)::smallint
$$;

CREATE OR REPLACE FUNCTION audit_hash(prev bytea, a audit_log) RETURNS bytea LANGUAGE sql IMMUTABLE AS $$
    SELECT sha256(coalesce(prev, ''::bytea) || convert_to(concat_ws('|', a.chain, extract(epoch FROM a.ts)::text, coalesce(a.username, ''),
        coalesce(a.role, ''), a.action, coalesce(a.entity, ''), coalesce(a.entity_id, ''), a.details::text, coalesce(a.ip, ''),
        coalesce(a.reason, ''), coalesce(a.req::text, '')), 'UTF8'))
$$;

CREATE OR REPLACE FUNCTION audit_before_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last record;
BEGIN
    NEW.tier := audit_tier(NEW.action);
    NEW.chain := NULL; NEW.hash := NULL;
    IF NEW.tier = 1 THEN
        PERFORM pg_advisory_xact_lock(7126001);            -- веригата е една: записите се нареждат един след друг
        SELECT chain, hash INTO last FROM audit_log WHERE chain IS NOT NULL ORDER BY chain DESC LIMIT 1;
        NEW.chain := coalesce(last.chain, 0) + 1;
        NEW.hash := audit_hash(last.hash, NEW);
    END IF;
    RETURN NEW;
END $$;

-- вече записаното: степен и верига по реда на записване
UPDATE audit_log SET tier = audit_tier(action) WHERE hash IS NULL;
DO $$
DECLARE r audit_log; prev bytea; n bigint := 0;
BEGIN
    IF EXISTS (SELECT 1 FROM audit_log WHERE chain IS NOT NULL) THEN RETURN; END IF;
    FOR r IN SELECT * FROM audit_log WHERE tier = 1 ORDER BY id LOOP
        n := n + 1; r.chain := n; prev := audit_hash(prev, r);
        UPDATE audit_log SET chain = n, hash = prev WHERE id = r.id;
    END LOOP;
END $$;

CREATE OR REPLACE FUNCTION audit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'TRUNCATE' THEN RAISE EXCEPTION 'audit_protected: одитът не се изпразва'; END IF;
    IF TG_OP = 'UPDATE' THEN
        -- изтрит акаунт: връзката към него изчезва, записът остава
        IF NEW.user_id IS NULL AND (to_jsonb(OLD) - 'user_id') = (to_jsonb(NEW) - 'user_id') THEN RETURN NEW; END IF;
        RAISE EXCEPTION 'audit_protected: записите в одита не се променят';
    END IF;
    IF OLD.tier = 1 THEN RAISE EXCEPTION 'audit_protected: този запис се пази завинаги'; END IF;
    IF OLD.tier = 2 AND OLD.ts > now() - interval '365 days' THEN RAISE EXCEPTION 'audit_protected: този запис се пази поне година'; END IF;
    RETURN OLD;
END $$;

DROP TRIGGER IF EXISTS audit_before_insert_trg ON audit_log;
CREATE TRIGGER audit_before_insert_trg BEFORE INSERT ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_before_insert();
DROP TRIGGER IF EXISTS audit_guard_trg ON audit_log;
CREATE TRIGGER audit_guard_trg BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_guard();
DROP TRIGGER IF EXISTS audit_guard_all_trg ON audit_log;
CREATE TRIGGER audit_guard_all_trg BEFORE TRUNCATE ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION audit_guard();

-- Липсва ли или е пипан ли защитен запис: първото скъсано място; NULL = всичко е цяло
CREATE OR REPLACE FUNCTION audit_verify() RETURNS TABLE (total bigint, broken_at bigint, broken_id bigint) LANGUAGE plpgsql STABLE AS $$
DECLARE r audit_log; prev bytea; n bigint := 0;
BEGIN
    total := 0; broken_at := NULL; broken_id := NULL;
    FOR r IN SELECT * FROM audit_log WHERE chain IS NOT NULL ORDER BY chain LOOP
        n := n + 1;
        IF r.chain <> n OR r.hash IS DISTINCT FROM audit_hash(prev, r) OR r.tier <> 1 THEN broken_at := n; broken_id := r.id; EXIT; END IF;
        prev := r.hash;
    END LOOP;
    total := n;
    RETURN NEXT;
END $$;

-- ── какво точно е сменено: преди и след, за всяка заявка на човек ─────────────
CREATE TABLE IF NOT EXISTS audit_changes (
    id     bigserial PRIMARY KEY,
    ts     timestamptz NOT NULL DEFAULT now(),
    req    uuid NOT NULL,
    tbl    text NOT NULL,
    row_id text,
    label  text,
    op     text NOT NULL,
    before jsonb NOT NULL DEFAULT '{}'::jsonb,
    after  jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS audit_changes_req_idx ON audit_changes (req);

-- тайните никога не влизат в одита: пише се само, че са сменени
CREATE OR REPLACE FUNCTION audit_is_secret(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
    SELECT k ~* '(pass|secret|token|hash|psk|private|credential|api_?key|^key$|keys$|_enc$|webhook|smtp|totp|recovery|authorization)'
$$;
CREATE OR REPLACE FUNCTION audit_mask(v jsonb, deep int DEFAULT 0) RETURNS jsonb LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF v IS NULL OR deep > 8 THEN RETURN v; END IF;
    IF jsonb_typeof(v) = 'object' THEN
        RETURN coalesce((SELECT jsonb_object_agg(e.key, CASE WHEN audit_is_secret(e.key) AND e.value <> 'null'::jsonb AND jsonb_typeof(e.value) <> 'boolean'
            THEN '"•••"'::jsonb ELSE audit_mask(e.value, deep + 1) END) FROM jsonb_each(v) e), '{}'::jsonb);
    ELSIF jsonb_typeof(v) = 'array' THEN
        RETURN coalesce((SELECT jsonb_agg(audit_mask(e, deep + 1)) FROM jsonb_array_elements(v) e), '[]'::jsonb);
    END IF;
    RETURN v;
END $$;

CREATE OR REPLACE FUNCTION audit_track() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE o jsonb := '{}'; n jsonb := '{}'; b jsonb := '{}'; a jsonb := '{}'; k text; r jsonb; sec boolean := false;
    noise text[] := ARRAY['updated_at', 'created_at', 'last_seen_at', 'last_seen', 'last_login_at', 'last_used_at', 'failed_logins', 'health', 'last_error',
                          'last_ok_at', 'last_run_at', 'status_at', 'first_seen', 'prefs', 'last_fired_at', 'last_connected_at'];
BEGIN
    IF TG_OP <> 'INSERT' THEN o := to_jsonb(OLD) - noise; END IF;
    IF TG_OP <> 'DELETE' THEN n := to_jsonb(NEW) - noise; END IF;
    r := CASE WHEN TG_OP = 'DELETE' THEN o ELSE n END;
    IF TG_TABLE_NAME = 'settings' THEN sec := audit_is_secret(r->>'key') OR r->>'key' LIKE '%keys%'; END IF;
    FOR k IN SELECT jsonb_object_keys(o || n) LOOP
        IF o->k IS DISTINCT FROM n->k THEN
            IF audit_is_secret(k) AND NOT (TG_TABLE_NAME = 'settings' AND k = 'key') OR (sec AND k = 'value') THEN
                IF o ? k AND o->k <> 'null'::jsonb THEN b := b || jsonb_build_object(k, '•••'); END IF;
                IF n ? k AND n->k <> 'null'::jsonb THEN a := a || jsonb_build_object(k, '••• (сменено)'); END IF;
            ELSE
                IF o ? k THEN b := b || jsonb_build_object(k, audit_mask(o->k)); END IF;
                IF n ? k THEN a := a || jsonb_build_object(k, audit_mask(n->k)); END IF;
            END IF;
        END IF;
    END LOOP;
    IF b = '{}'::jsonb AND a = '{}'::jsonb THEN RETURN NULL; END IF;
    IF length(b::text) > 60000 THEN b := jsonb_build_object('…', 'твърде голямо'); END IF;
    IF length(a::text) > 60000 THEN a := jsonb_build_object('…', 'твърде голямо'); END IF;
    INSERT INTO audit_changes (req, tbl, row_id, label, op, before, after)
    VALUES (current_setting('mg.req')::uuid, TG_TABLE_NAME, coalesce(r->>'id', r->>'key', r->>'gateway_id', r->>'level', r->>'name'),
            coalesce(r->>'username', r->>'name', r->>'title', r->>'key', r->>'gateway_id', r->>'channel', r->>'id'), lower(TG_OP), b, a);
    RETURN NULL;
END $$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['users', 'roles', 'api_tokens', 'mqtt_credentials', 'settings', 'bridge_configs', 'bridge_guards', 'filter_rules',
        'routing_rules', 'automation_rules', 'automation_hooks', 'channel_relays', 'notification_channels', 'simple_alerts', 'zone_levels',
        'zone_policy', 'known_channels', 'endpoints', 'gateways', 'devices', 'outbound_targets', 'center_services', 'profiles'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS audit_track_trg ON %I', t);
        -- само заявка на човек (mg.req): приемникът и фоновите задачи не минават оттук
        EXECUTE format('CREATE TRIGGER audit_track_trg AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW'
            ' WHEN (coalesce(current_setting(''mg.req'', true), '''') <> '''') EXECUTE FUNCTION audit_track()', t);
    END LOOP;
END $$;

CREATE OR REPLACE FUNCTION audit_changes_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM audit_log WHERE req = OLD.req) AND OLD.ts < now() - interval '1 day' THEN RETURN OLD; END IF;
    RAISE EXCEPTION 'audit_protected: промяната се пази заедно със записа си';
END $$;
DROP TRIGGER IF EXISTS audit_changes_guard_trg ON audit_changes;
CREATE TRIGGER audit_changes_guard_trg BEFORE UPDATE OR DELETE ON audit_changes FOR EACH ROW EXECUTE FUNCTION audit_changes_guard();
DROP TRIGGER IF EXISTS audit_changes_guard_all_trg ON audit_changes;
CREATE TRIGGER audit_changes_guard_all_trg BEFORE TRUNCATE ON audit_changes FOR EACH STATEMENT EXECUTE FUNCTION audit_guard();

-- ── остатъци от старите автоматични тестове: администраторът им беше с парола, написана в кода ──
-- изтритият акаунт оставя следите си: връзката към него се празни, записът остава (без това триенето гърмеше)
DO $$
DECLARE c record;
BEGIN
    FOR c IN SELECT k.conrelid::regclass::text AS t, k.conname, a.attname FROM pg_constraint k JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
             WHERE k.contype = 'f' AND k.confrelid = 'users'::regclass AND k.confdeltype = 'a' AND NOT a.attnotnull LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', c.t, c.conname);
        EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES users(id) ON DELETE SET NULL', c.t, c.conname, c.attname);
    END LOOP;
END $$;
DELETE FROM users WHERE username = 'mg-itest'
    OR (username ~ '^(op|vw|viewer)-[0-9a-f]{6,8}$' AND last_login_at IS NULL AND created_at < '2026-12-25');
