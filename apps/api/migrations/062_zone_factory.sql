-- Етап 3 „Фабрични филтри по ниво (зона)" — стълбата 0–7 започва да действа.
-- Всяко ниво има набор фабрични правила (app/endpoints/factory.py). Те са ПО НИВО, не по
-- точка: едно правило носи всички гейтове (или мостове) на нивото, затова и при стотици
-- гейтове фабричните правила са най-много няколко десетки. Приоритет 900+ — ръчните
-- филтри (100) винаги решават първи.
-- Задължително първо в НАБЛЮДЕНИЕ: всяко ниво започва в dry_run; „Спира наистина" се
-- разрешава от администратор и чак след 24 ч наблюдение (watch_since).

CREATE TABLE IF NOT EXISTS zone_levels (
    level        smallint PRIMARY KEY CHECK (level BETWEEN 1 AND 7),
    mode         text NOT NULL DEFAULT 'dry_run' CHECK (mode IN ('dry_run', 'enforce')),
    enabled      boolean NOT NULL DEFAULT true,     -- false = фабричните правила на нивото са спрени
    watch_since  timestamptz NOT NULL DEFAULT now(),
    updated_by   text,
    updated_at   timestamptz NOT NULL DEFAULT now()
);
INSERT INTO zone_levels (level) SELECT g FROM generate_series(1, 7) g ON CONFLICT DO NOTHING;

-- Познати канали: каналът „вече съществува у нас". Непознат канал от DMZ/външна зона
-- се спира от фабричното правило. auto = видян през точка от вътрешната зона (1–3);
-- manual = добавен от човек.
CREATE TABLE IF NOT EXISTS known_channels (
    channel   text PRIMARY KEY,
    source    text NOT NULL DEFAULT 'manual' CHECK (source IN ('auto', 'manual')),
    added_by  text,
    added_at  timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE filter_rules
    ADD COLUMN IF NOT EXISTS factory_key   text,          -- 'L4:admin:gw' … NULL = не е фабрично
    ADD COLUMN IF NOT EXISTS factory_level smallint;
CREATE UNIQUE INDEX IF NOT EXISTS filter_rules_factory_uq ON filter_rules (factory_key) WHERE factory_key IS NOT NULL;

-- точка, изключена от фабричните правила на нивото си (ръчно решение)
ALTER TABLE endpoints ADD COLUMN IF NOT EXISTS factory_off boolean NOT NULL DEFAULT false;
