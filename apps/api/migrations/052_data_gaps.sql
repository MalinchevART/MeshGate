-- №18: „дупка в данните“ — период, в който приемникът не е бил свързан с брокера (обновяване, рестарт,
-- падане). Пуска се от ingest/gaps.py: пулс на всеки 20 с, а при стартиране/повторно свързване, ако
-- последният пулс е по-стар от 90 с, се записва дупка [последен пулс, сега]. Показва се като сива ивица
-- върху графиките на времето. resumed = брокерът върна постоянната сесия (QoS 1 опашката е наваксана).
CREATE TABLE IF NOT EXISTS data_gaps (
    id         bigserial   PRIMARY KEY,
    from_ts    timestamptz NOT NULL,
    to_ts      timestamptz NOT NULL,
    reason     text        NOT NULL DEFAULT 'receiver_stopped' CHECK (reason IN ('receiver_stopped', 'broker_down')),
    resumed    boolean,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (to_ts >= from_ts)
);
CREATE INDEX IF NOT EXISTS data_gaps_from_idx ON data_gaps (from_ts DESC);
