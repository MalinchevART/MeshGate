-- Ф7 „Анализи и аномалии" (06 §3 Т.8). Миграции 027–032 са запазени.
-- net_anomalies = живите (и затворените) аномалии на мрежата, намерени от
-- AnalyticsEngine (app/analytics/). Дедуп по (kind, subject): само един активен
-- (open|ack) ред на двойка; затворените остават като история.
--   kind    flood | misconfig_gw | spoof | gateway_silent | bridge_degraded
--   subject възел (!hex) за flood/spoof, гейт (!hex) за misconfig_gw/gateway_silent,
--           uuid на моста за bridge_degraded
--   score   сила (по-голямо = по-силно), сравнима само вътре в един вид
--   culprit {type: node|gateway|bridge, id, name} — виновникът за клик към профила
--   resolved_by NULL при автоматично затваряне, иначе потребителят
CREATE TABLE IF NOT EXISTS net_anomalies (
    id          bigserial   PRIMARY KEY,
    kind        text        NOT NULL
                CHECK (kind IN ('flood','misconfig_gw','spoof','gateway_silent','bridge_degraded')),
    subject     text        NOT NULL,
    score       real        NOT NULL DEFAULT 0,
    window_s    int         NOT NULL DEFAULT 300,
    details     jsonb       NOT NULL DEFAULT '{}',
    explain     text        NOT NULL DEFAULT '',
    first_ts    timestamptz NOT NULL DEFAULT now(),
    last_ts     timestamptz NOT NULL DEFAULT now(),
    status      text        NOT NULL DEFAULT 'open' CHECK (status IN ('open','ack','resolved')),
    culprit     jsonb,
    occurrences int         NOT NULL DEFAULT 1,
    ack_by      text,
    ack_at      timestamptz,
    resolved_at timestamptz,
    resolved_by text
);
CREATE UNIQUE INDEX IF NOT EXISTS net_anomalies_active_uq
    ON net_anomalies (kind, subject) WHERE status <> 'resolved';
CREATE INDEX IF NOT EXISTS net_anomalies_status_idx ON net_anomalies (status, last_ts DESC);
CREATE INDEX IF NOT EXISTS net_anomalies_last_idx   ON net_anomalies (last_ts);
