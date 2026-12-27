-- Етап 6 „Пренасочване канал → канал" (план защитна стена и ротиране).
-- Пример: канал София (от гейт 1 или от всички) излиза в канал Самоков на гейт 2.
-- Изходът е само към ефира през собствен гейт — през OutboundGateway (единственият пазен изход:
-- пауза, simulate, бюджет, ефирно време, ехо-защита). Пренася се текст (TEXT_MESSAGE_APP),
-- само общи съобщения (не лични). Пренесеното съобщение не се пренася втори път (ехото е own_tx).
-- mode: watch = само брои „щеше да пренесе" (в ефира нищо); live = пренася (само админ).

CREATE TABLE IF NOT EXISTS channel_relays (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text        NOT NULL,
    enabled       boolean     NOT NULL DEFAULT true,
    mode          text        NOT NULL DEFAULT 'watch' CHECK (mode IN ('watch', 'live')),
    src_channel   text        NOT NULL,
    src_kind      text        NOT NULL DEFAULT 'any' CHECK (src_kind IN ('any', 'gateway', 'bridge')),
    src_id        text,                                   -- !hex (гейт) | uuid (външен мост) | NULL
    target_id     uuid        NOT NULL REFERENCES outbound_targets(id) ON DELETE CASCADE,
    prefix_mode   text        NOT NULL DEFAULT 'name_ch' CHECK (prefix_mode IN ('name_ch', 'name', 'none')),
    pair_id       uuid,                                   -- обратната посока (двупосочно)
    last_hit_at   timestamptz,
    last_error    text,
    created_by    text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS channel_relays_uq
    ON channel_relays (src_channel, src_kind, coalesce(src_id, ''), target_id);

-- Броячи по час: видяни (пасват), пренесени (приети от изхода), отказани (от изхода/филтър).
CREATE TABLE IF NOT EXISTS relay_stats (
    relay_id  uuid        NOT NULL REFERENCES channel_relays(id) ON DELETE CASCADE,
    hour      timestamptz NOT NULL,
    seen      int         NOT NULL DEFAULT 0,
    sent      int         NOT NULL DEFAULT 0,
    dropped   int         NOT NULL DEFAULT 0,
    PRIMARY KEY (relay_id, hour)
);
