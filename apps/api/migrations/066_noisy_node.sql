-- Е1 т.3 (04.12.2026): „шумен възел“ — праща много повече от другите (динамичен праг по медианата).
ALTER TABLE net_anomalies DROP CONSTRAINT IF EXISTS net_anomalies_kind_check;
ALTER TABLE net_anomalies ADD CONSTRAINT net_anomalies_kind_check
    CHECK (kind IN ('flood','misconfig_gw','spoof','gateway_silent','bridge_degraded','unknown_port','gateway_deaf','noisy_node'));
