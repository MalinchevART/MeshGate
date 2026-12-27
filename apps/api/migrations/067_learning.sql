-- Е1 т.4 / етап 7a+7b (05.12.2026): опознаване на нова точка и профили навън
-- (идеята на собственика, 20.11.2026).
--
-- НАВЪТРЕ (от точката към нас) — пускане по време и ниво, за всяка точка поотделно:
--   фаза 0 „само слуша“   — нищо не влиза, трафикът ѝ само се брои;
--   фаза 1 „списък 1“     — влизат общите канали (списък 1);
--   фаза 2 „списък 2“     — влизат и вторичните познати канали (списък 2);
--   непознат канал        — само ръчно, винаги (етап 3: „спри непознат канал“).
-- Сроковете са по ниво (часове от появата на точката); NULL = само ръчно.
-- Подразбиране (план Е1, 04.12): 4 DMZ 24/48 · 5 външна позната 48/72 · 6 външна недоверена 48/ръчно ·
-- 7 нищо (там „нищо не влиза“ остава). Нива 1–3 не се опознават.
--
-- НАВЪН (от нас към точката) — профил на точката:
--   common  „общ“      — само каналите от списък 1 (подразбиране за нива 4–7);
--   friends „приятели“ — списък 1 + списък 2 (ръчно);
--   own     „наш“      — всичко (подразбиране за нива 1–3).

ALTER TABLE zone_levels
    ADD COLUMN IF NOT EXISTS learn_list1_h smallint CHECK (learn_list1_h BETWEEN 0 AND 8760),
    ADD COLUMN IF NOT EXISTS learn_list2_h smallint CHECK (learn_list2_h BETWEEN 0 AND 8760);
UPDATE zone_levels SET learn_list1_h = 24, learn_list2_h = 48 WHERE level = 4 AND learn_list1_h IS NULL AND learn_list2_h IS NULL;
UPDATE zone_levels SET learn_list1_h = 48, learn_list2_h = 72 WHERE level = 5 AND learn_list1_h IS NULL AND learn_list2_h IS NULL;
UPDATE zone_levels SET learn_list1_h = 48 WHERE level = 6 AND learn_list1_h IS NULL AND learn_list2_h IS NULL;

-- списък 1 = общи (публични) канали; списък 2 = вторични познати (наши, разрешени за обмен)
ALTER TABLE known_channels
    ADD COLUMN IF NOT EXISTS list_no smallint NOT NULL DEFAULT 2 CHECK (list_no IN (1, 2));
-- фабричните имена на Meshtastic (основният канал по подразбиране) са общи
INSERT INTO known_channels (channel, source, added_by, list_no)
SELECT c, 'manual', 'система (фабрични имена)', 1
  FROM unnest(ARRAY['LongFast', 'LongModerate', 'LongSlow', 'MediumFast', 'MediumSlow',
                    'ShortFast', 'ShortSlow', 'ShortTurbo']) AS c
ON CONFLICT (channel) DO UPDATE SET list_no = 1;

ALTER TABLE endpoints
    ADD COLUMN IF NOT EXISTS learn_since   timestamptz,       -- откога се опознава (появата или „започни отначало“)
    ADD COLUMN IF NOT EXISTS learn_hold    boolean NOT NULL DEFAULT false,   -- „задръж да слуша“
    ADD COLUMN IF NOT EXISTS learn_full_at timestamptz,       -- пусната ръчно (списък 1 + 2 веднага)
    ADD COLUMN IF NOT EXISTS learn_by      text,
    ADD COLUMN IF NOT EXISTS list2_block   text[] NOT NULL DEFAULT '{}',     -- стеснява списък 2 за точката
    ADD COLUMN IF NOT EXISTS profile_out   text CHECK (profile_out IN ('common', 'friends', 'own'));  -- NULL = по нивото
-- съществуващите точки: от появата им (гейт — първото му чуване; иначе — създаването на точката)
UPDATE endpoints e SET learn_since = least(e.created_at, coalesce(
        (SELECT g.first_seen FROM gateways g WHERE e.kind = 'gateway' AND g.gateway_id = e.ref_id), e.created_at))
 WHERE e.learn_since IS NULL;
ALTER TABLE endpoints ALTER COLUMN learn_since SET DEFAULT now();
UPDATE endpoints SET learn_since = created_at WHERE learn_since IS NULL;
ALTER TABLE endpoints ALTER COLUMN learn_since SET NOT NULL;
