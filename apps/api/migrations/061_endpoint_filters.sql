-- Етап 2 „Филтър в точка и посока": филтърът се закача за точка на връзка и посока,
-- както списък за достъп се закача за интерфейс. Двигателят остава същият —
-- закачането се превежда в stage + match при запис (app/endpoints/filters.py):
--   гейт, навътре        → stage core,   match.gateway_ids = [гейта]
--   външен мост, навътре → stage edge,   match.bridge_ids  = [моста]
--   външен мост, навън   → stage egress, match.dst_zones   = [bridge:<id>] (проверява се
--                          само при изпращане към този мост; изходът към ефира ги прескача)
ALTER TABLE filter_rules
    ADD COLUMN IF NOT EXISTS endpoint_id uuid REFERENCES endpoints(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS direction   text CHECK (direction IN ('in', 'out'));
CREATE INDEX IF NOT EXISTS filter_rules_endpoint_idx ON filter_rules (endpoint_id) WHERE endpoint_id IS NOT NULL;
