-- Тестовата мрежа: отчетите на проверките (очаквано / получено) — пазят се и след рестарт.
-- Самите тестови обекти са в обичайните таблици (гейтове, акаунти, точки) с ID !7e57… и регион msh/TEST.
CREATE TABLE IF NOT EXISTS testnet_runs (
    id          text        PRIMARY KEY,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    scenarios   jsonb       NOT NULL DEFAULT '[]',
    status      text        NOT NULL DEFAULT 'running',
    summary     jsonb       NOT NULL DEFAULT '{}',
    checks      jsonb       NOT NULL DEFAULT '[]',
    log         jsonb       NOT NULL DEFAULT '[]',
    created_by  text
);
CREATE INDEX IF NOT EXISTS testnet_runs_started_idx ON testnet_runs (started_at DESC);
