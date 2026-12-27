-- MeshGate „измервателен уред“: агрегати от модула app/measure (почасови задачи).
-- Всичко се презаписва идемпотентно; приемът не ги чете и не ги пише.

-- 1. Скрит брояч: процент доставка за подател (packet_id & 1023 е брояч във фърмуера).
--    pkts = уникални пакети; pairs = съседни двойки с разлика 1..64 по модул 1024;
--    holes = сума (разлика−1) = пакети, които никой гейт не е чул; share_counter = дял на
--    разликите 1..8 от всички ненулеви (≈0,01 при случайни ID, ≥0,5 при брояч).
CREATE TABLE IF NOT EXISTS measure_delivery (
    mesh_from     bigint      NOT NULL,
    win           text        NOT NULL CHECK (win IN ('24h', '7d')),
    pkts          int         NOT NULL,
    pairs         int         NOT NULL,
    holes         int         NOT NULL,
    breaks        int         NOT NULL DEFAULT 0,   -- разлики >64: прекъсване, не се броят
    share_counter real        NOT NULL,
    has_counter   boolean     NOT NULL,
    delivery      real,                              -- pairs / (pairs + holes); NULL без брояч
    computed_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (mesh_from, win)
);

-- 2. Диференциална фотометрия: дневна медиана на SNR(A) − SNR(B) за един и същ пакет (хоп 0).
CREATE TABLE IF NOT EXISTS measure_gw_diff_1d (
    day        date   NOT NULL,
    gw_a       text   NOT NULL,                      -- gw_a < gw_b
    gw_b       text   NOT NULL,
    n          int    NOT NULL,
    median_db  real   NOT NULL,
    PRIMARY KEY (day, gw_a, gw_b)
);
CREATE INDEX IF NOT EXISTS measure_gw_diff_b_idx ON measure_gw_diff_1d (gw_b, day);

-- 3. Пределна полза от скок.
CREATE TABLE IF NOT EXISTS measure_hops (
    win           text        NOT NULL CHECK (win IN ('24h', '7d')),
    hop           smallint    NOT NULL,
    new_ears      int         NOT NULL,              -- гейтове, чули пакета ПЪРВИ път на този скок
    pkts_reaching int         NOT NULL,              -- пакети, видени поне на този скок
    airtime_ms    double precision NOT NULL,         -- оценка (Semtech) на ефира на този скок
    computed_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (win, hop)
);

-- 4. Улов и повторен улов по двойка гейтове.
CREATE TABLE IF NOT EXISTS measure_capture (
    unit        text   NOT NULL CHECK (unit IN ('packets', 'nodes')),
    gw_a        text   NOT NULL,
    gw_b        text   NOT NULL,
    only_a      int    NOT NULL,
    only_b      int    NOT NULL,
    in_both     int    NOT NULL,
    seen        int    NOT NULL,
    chao        real   NOT NULL,                     -- долна граница на всички (Чао)
    unseen      real   NOT NULL,                     -- chao − seen
    chapman     real,                                -- консервативна оценка на всички (Chapman)
    third_gain  real,                                -- поне колко повече би чул трети гейт, дял от seen
    computed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (unit, gw_a, gw_b)
);

CREATE TABLE IF NOT EXISTS measure_runs (
    job         text        PRIMARY KEY,
    last_ok     timestamptz,
    last_error  text,
    duration_s  real,
    rows        int
);

-- 5. Аномалия „гейт оглушал“.
ALTER TABLE net_anomalies DROP CONSTRAINT IF EXISTS net_anomalies_kind_check;
ALTER TABLE net_anomalies ADD CONSTRAINT net_anomalies_kind_check
    CHECK (kind IN ('flood','misconfig_gw','spoof','gateway_silent','bridge_degraded','unknown_port','gateway_deaf'));
