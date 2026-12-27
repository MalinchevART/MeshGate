-- №26: net_anomalies приема kind 'unknown_port' (непознат portnum; subject = номерът на порта).

ALTER TABLE net_anomalies DROP CONSTRAINT IF EXISTS net_anomalies_kind_check;
ALTER TABLE net_anomalies ADD CONSTRAINT net_anomalies_kind_check
    CHECK (kind IN ('flood','misconfig_gw','spoof','gateway_silent','bridge_degraded','unknown_port'));
