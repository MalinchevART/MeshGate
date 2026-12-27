-- Находките на измервателния уред, които са списък от „досиета“ (един ред = един обект).
-- kind: roles (кой рутер пречи), keystone (какво губиш, ако възел падне), …
-- Всяко пускане презаписва целия вид; приемът не чете и не пише тук.
CREATE TABLE IF NOT EXISTS measure_findings (
    kind        text             NOT NULL,
    subject     text             NOT NULL,           -- !id или byte:58, когато възелът не е еднозначен
    rank        double precision NOT NULL DEFAULT 0, -- по-голямо = по-важно
    data        jsonb            NOT NULL,
    computed_at timestamptz      NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, subject)
);
CREATE TABLE IF NOT EXISTS measure_meta (
    kind        text        PRIMARY KEY,
    data        jsonb       NOT NULL,                -- обхват: дни, пакети, прагове
    computed_at timestamptz NOT NULL DEFAULT now()
);
