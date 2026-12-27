-- №10: оценка 0–100 на гейт и мост. Смята се периодично (почасово) от
-- gw_analytics.compute_scores и се пази тук — заявките четат готовото.
-- score е NULL, когато данните не стигат (packets < минимума); components е
-- разбивката по съставки [{key, value, score, weight, contrib}].
CREATE TABLE IF NOT EXISTS gw_scores (
    subject_type text        NOT NULL CHECK (subject_type IN ('gateway', 'bridge')),
    subject      text        NOT NULL,            -- !hex на гейта | uuid на моста
    score        smallint    CHECK (score BETWEEN 0 AND 100),
    components   jsonb       NOT NULL DEFAULT '[]',
    window_h     int         NOT NULL DEFAULT 24,
    packets      int         NOT NULL DEFAULT 0,
    computed_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (subject_type, subject)
);
