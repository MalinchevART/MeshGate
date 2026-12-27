-- „Докато те нямаше“: кога човекът е бил последно в програмата и откога не е виждал новините
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_active_at timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS away_from timestamptz;
UPDATE users u SET last_active_at = greatest(u.last_login_at, (SELECT max(s.last_seen_at) FROM sessions s WHERE s.user_id = u.id)) WHERE last_active_at IS NULL;
-- служебните полета не са промяна в акаунта и не влизат в одита
DO $$
DECLARE d text := pg_get_functiondef('audit_track()'::regprocedure);
BEGIN
    IF position('last_active_at' IN d) = 0 THEN
        EXECUTE replace(d, '''last_login_at'',', '''last_login_at'', ''last_active_at'', ''away_from'',');
    END IF;
END $$;
