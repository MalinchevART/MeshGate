-- №2: критичните събития приемат kind 'system' (здраве на самия Гейт: диск, прием, опашки, бекъп).

ALTER TABLE critical_events DROP CONSTRAINT critical_events_kind_check;
ALTER TABLE critical_events ADD CONSTRAINT critical_events_kind_check
    CHECK (kind IN ('battery', 'deadletter', 'silence', 'geofence', 'system'));
