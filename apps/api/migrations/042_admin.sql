-- UI0 „Администрация": роли с матрица на правата, видове потребители, сесии, заключване, профил.
-- Старите require_viewer/operator/admin остават (по users.role = „базово ниво");
-- require_perm(module, action) гледа матрицата на ролята (users.role_id).

CREATE TABLE IF NOT EXISTS roles (
  id text PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9_-]{1,31}$'),
  name text NOT NULL,
  builtin boolean NOT NULL DEFAULT false,
  -- базово ниво за старите require_* (viewer|operator|admin); за builtin = самата роля
  base text NOT NULL DEFAULT 'viewer' CHECK (base IN ('viewer','operator','admin')),
  perms jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {"filters": ["view","operate"], ...}
  description text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

-- вградените роли; перм-овете им се пазят в кода (permissions.BUILTIN) и се освежават при старт
INSERT INTO roles (id, name, builtin, base, description) VALUES
  ('admin', 'Administrator', true, 'admin', 'Пълен достъп'),
  ('operator', 'Operator', true, 'operator', 'Преглед и оперативни действия, без конфигурация и администрация'),
  ('viewer', 'Viewer', true, 'viewer', 'Само преглед')
ON CONFLICT (id) DO NOTHING;

ALTER TABLE users ADD COLUMN IF NOT EXISTS role_id text REFERENCES roles(id);
ALTER TABLE users ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'human'
  CHECK (kind IN ('human','service','suite_product','guest'));
ALTER TABLE users ADD COLUMN IF NOT EXISTS expires_at timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password boolean NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_logins int NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS prefs jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE users ADD COLUMN IF NOT EXISTS note text NOT NULL DEFAULT '';
UPDATE users SET role_id = role WHERE role_id IS NULL;

ALTER TABLE sessions ADD COLUMN IF NOT EXISTS id uuid NOT NULL DEFAULT gen_random_uuid();
CREATE UNIQUE INDEX IF NOT EXISTS sessions_id_idx ON sessions (id);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS ip text;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS user_agent text;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_seen_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);

ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS owner_user_id uuid REFERENCES users(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS audit_log_action_idx ON audit_log (action, ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_user_idx ON audit_log (username, ts DESC);
