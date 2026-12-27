-- Е1 т.4, поправка след проверката (12.12.2026): 067 не бива да сменя поведението на точките,
-- които вече ги е имало. Опознаването и профилите важат за НОВИТЕ точки; старите остават както бяха.
--   1. Точките на нива 4–6, създадени преди 067: „пуснати“ (списък 1 + 2 влизат както досега).
--      Ръчно задържаните не се пипат.
--   2. Външните мостове и гейтовете с изход към ефира, създадени преди 067: профил „наш“ навън
--      (навън тече каквото и досега). Стесняването го предлага човекът, не миграцията.
--   3. Фабричните имена на Meshtastic в списък 1 са решение на администратора: махат се тези, които
--      067 добави сама; съществуващите се връщат в списък 2. Списък 1 се попълва от екрана.
DO $$
DECLARE t0 timestamptz;
BEGIN
    SELECT applied_at INTO t0 FROM schema_migrations WHERE name = '067_learning.sql';
    IF t0 IS NULL THEN
        t0 := now();
    END IF;
    UPDATE endpoints SET learn_full_at = t0,
                         learn_by = coalesce(learn_by, 'миграция 068: точката е от преди опознаването')
     WHERE created_at <= t0 AND trust_level BETWEEN 4 AND 6
       AND learn_full_at IS NULL AND NOT learn_hold;
    UPDATE endpoints e SET profile_out = 'own'
     WHERE e.created_at <= t0 AND e.profile_out IS NULL
       AND (e.kind = 'remote_bridge'
            OR (e.kind = 'gateway' AND lower(e.ref_id) IN (SELECT lower(gateway_id) FROM outbound_targets)));
END $$;

DELETE FROM known_channels WHERE added_by = 'система (фабрични имена)';
UPDATE known_channels SET list_no = 2
 WHERE list_no = 1 AND channel IN ('LongFast', 'LongModerate', 'LongSlow', 'MediumFast', 'MediumSlow',
                                    'ShortFast', 'ShortSlow', 'ShortTurbo');
