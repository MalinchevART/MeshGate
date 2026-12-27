-- №17: дълга история на слаб компютър (Pi 5). Суровите уши (packet_obs) стоят 9 дни;
-- за година история се пазят два малки агрегата, пълнени от ingest/gw_rollup.py:
--   node_1h — по час × нод × канал × порт: packets (уникални пакети, брои се при най-ранното ухо),
--             ears (уши = гейт×мост), copies (сума на копията). '' = неизвестен канал, -1 = неизвестен порт.
--   net_1d  — по ден × канал × порт за цялата мрежа (+ ред „всичко“: channel='*', portnum=-2);
--             nodes = различни податели за деня (смята се от node_1h, не от packet_obs).
-- Идемпотентен upsert; давност 365 дни (settings 'retention': node_1h_days / net_1d_days).
CREATE TABLE IF NOT EXISTS node_1h (
    hour      timestamptz NOT NULL,
    mesh_from bigint      NOT NULL,
    channel   text        NOT NULL DEFAULT '',
    portnum   smallint    NOT NULL DEFAULT -1,
    packets   int         NOT NULL DEFAULT 0,
    ears      int         NOT NULL DEFAULT 0,
    copies    int         NOT NULL DEFAULT 0,
    PRIMARY KEY (hour, mesh_from, channel, portnum)
);
CREATE INDEX IF NOT EXISTS node_1h_node_idx ON node_1h (mesh_from, hour);

CREATE TABLE IF NOT EXISTS net_1d (
    day     date     NOT NULL,
    channel text     NOT NULL DEFAULT '',
    portnum smallint NOT NULL DEFAULT -1,
    packets int      NOT NULL DEFAULT 0,
    ears    int      NOT NULL DEFAULT 0,
    copies  int      NOT NULL DEFAULT 0,
    nodes   int      NOT NULL DEFAULT 0,
    PRIMARY KEY (day, channel, portnum)
);
