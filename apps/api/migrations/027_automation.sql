-- Ф11 „Automation ядро" (08-plan-automation §2, A1/A15): правила Тригер → Условия
-- → Действия, състояние (хистерезис, cooldown), журнал на изпълненията с trace,
-- входящи hook-ове. Миграции 027–028 са запазени за тази фаза.

CREATE TABLE IF NOT EXISTS automation_rules (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL UNIQUE,
  description text,
  enabled     boolean NOT NULL DEFAULT false,
  -- user = създадено от оператор; parity = автоматично от notification_channels
  -- (паритет с днешните известия, Ф11/6) — управлява се от канала, не от UI-то
  origin      text NOT NULL DEFAULT 'user' CHECK (origin IN ('user','parity')),
  trigger     jsonb NOT NULL,
  conditions  jsonb NOT NULL DEFAULT '[]',
  actions     jsonb NOT NULL DEFAULT '[]',
  limits      jsonb NOT NULL DEFAULT '{}',
  created_by  text,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS automation_rules_enabled_idx ON automation_rules (enabled);

-- състояние: scope = <rule uuid> | 'global' | 'tag' | 'user'; key = <нод>|<ключ>
CREATE TABLE IF NOT EXISTS automation_state (
  scope      text NOT NULL,
  key        text NOT NULL,
  value      jsonb NOT NULL DEFAULT '{}',
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (scope, key)
);

-- журнал: fired | shadow (паритет, нищо не е изпратено) | dry_run | skipped | error
-- trace = {"steps":[{step,ok,detail}…], "sends":[{channel_id,would,text,bytes}…]}
CREATE TABLE IF NOT EXISTS automation_runs (
  id       bigserial PRIMARY KEY,
  rule_id  uuid,   -- без FK: журналът може да изпревари изтриването на правилото
  ts       timestamptz NOT NULL DEFAULT now(),
  kind     text NOT NULL,
  node_id  text,
  status   text NOT NULL CHECK (status IN ('fired','shadow','dry_run','skipped','error')),
  reason   text,
  shadow   boolean NOT NULL DEFAULT false,
  trace    jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS automation_runs_rule_idx ON automation_runs (rule_id, ts DESC);
CREATE INDEX IF NOT EXISTS automation_runs_ts_idx ON automation_runs (ts);

-- входящи hook-ове (A15): /v1/hooks/<id> с HMAC-SHA256; тайната е криптирана
CREATE TABLE IF NOT EXISTS automation_hooks (
  id         text PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9_-]{2,39}$'),
  secret_enc bytea NOT NULL,
  enabled    boolean NOT NULL DEFAULT true,
  note       text,
  created_at timestamptz NOT NULL DEFAULT now()
);
