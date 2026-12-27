from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# №30: готови стойности по профил на хоста. retention = ключове на settings.retention (дни);
# docker = какво слага deploy/profiles/<профил>.env (само за показване в UI).
HOST_PROFILES: dict[str, dict] = {
    "standard": {"label": "Стандартен", "retention": {}, "docker": {}},
    "rpi5": {
        "label": "Raspberry Pi 5",
        "retention": {"packets_raw_days": 3, "packet_obs_days": 3, "packets_days": 30, "bridge_events_days": 14,
                      "bridge_counters_days": 14, "notification_log_days": 30, "packet_heard_days": 7,
                      "filter_counters_days": 14, "zone_counters_days": 14, "automation_runs_days": 14,
                      "center_events_days": 14, "node_attr_obs_days": 14, "outbound_log_days": 14, "net_anomalies_days": 60},
        "docker": {"PG_SHARED_BUFFERS": "256MB", "PG_MAX_CONNECTIONS": "50", "MESHGATE_MQUEUE_LEN": "20000",
                   "MESHGATE_EMQX_MAX_CONN": "2000"},
    },
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # PG* имената са без долни черти (конвенция на libpq/asyncpg env)
    pg_host: str = Field(default="postgres", validation_alias="PGHOST")
    pg_port: int = Field(default=5432, validation_alias="PGPORT")
    pg_user: str = Field(default="meshgate", validation_alias="PGUSER")
    pg_password: str = Field(default="meshgate", validation_alias="PGPASSWORD")
    pg_database: str = Field(default="meshgate", validation_alias="PGDATABASE")

    meshgate_profile: str = "standard"   # №30: standard | rpi5 (от deploy/.env)

    meshgate_secret_key: str = "dev-only-secret"
    meshgate_admin_user: str = "admin"
    meshgate_admin_password: str = "admin"

    emqx_host: str = "emqx"
    emqx_api_port: int = 18083
    emqx_dashboard_user: str = "admin"
    emqx_dashboard_password: str = "public"
    emqx_ingest_user: str = "meshgate-ingest"
    emqx_ingest_password: str = "meshgate-ingest"

    retention_packets_raw: int = 14
    retention_events: int = 365
    # QA-B13: давност (дни) за таблиците, които растяха без ограничение.
    # Презаписват се от settings 'retention' (packets_days, bridge_events_days, ...)
    retention_packets: int = 90
    retention_bridge_events: int = 30
    retention_bridge_counters: int = 30  # Ф2: bridge_counters_1m
    retention_notification_log: int = 90
    retention_gateway_channels: int = 180
    retention_packet_heard: int = 14
    retention_gw_bridge: int = 365  # Ф3: gw_bridge_1h
    retention_filter_counters: int = 30  # Ф4: filter_counters_1m
    retention_packet_obs: int = 9  # Ф1: дни дялове на packet_obs (№17: суровите уши 9 дни, годината е в node_1h/net_1d)
    retention_node_1h: int = 365  # №17
    retention_net_1d: int = 365   # №17
    retention_change_marks: int = 365  # №12
    retention_data_gaps: int = 365     # №18
    retention_automation_runs: int = 30  # Ф11: журнал на автоматизацията
    retention_zone_counters: int = 30  # ФZ: zone_counters_1m
    retention_center_events: int = 30  # Център: обща времева линия
    retention_node_attr_obs: int = 30  # Ф6: node_attr_obs (журналът на пробите: същото)
    retention_center_jobs: int = 90    # Център: заявки за разгръщане
    retention_net_anomalies: int = 90  # Ф7: затворени аномалии
    retention_outbound_log: int = 30   # Ф12: журнал на изхода към ефира

    # ФZ (ADR-011): откъде идва потребителят на публикуващия клиент.
    # auto = само ако EMQX message transformation е инсталирана; property = винаги
    # вярвай на user property mg_user (dev/mosquitto, небезопасно без доверен брокер);
    # off = никога (само по гейт id)
    zones_identity: str = "auto"
    meshgate_server_name: str = ""    # показва се до логото: „MeshGate DevOps“
    meshgate_instance: str = "main"   # ФZ/6: nm/meshgate/<instance>/…

    # Т7: цикъл на критичния evaluator в секунди (тестов профил го смъква)
    critical_tick_s: float = 30.0
    # Ф7: цикъл на AnalyticsEngine (сек) и токен за Prometheus /metrics (празен = само админ/loopback)
    analytics_tick_s: float = 60.0
    meshgate_metrics_token: str = ""


    # Ф16a: вътрешен адрес на n8n (профил "n8n"); недостъпен = честно "не работи"
    n8n_internal_url: str = "http://n8n:5678"
    # Ф16b: вътрешен адрес на Grafana (профил "grafana")
    grafana_internal_url: str = "http://grafana:3000"

    # N&M Control Center (ADR-012)
    meshgate_public_url: str = ""          # http://<хост> — за ui_url/api_url в статуса
    center_deployer_token: str = ""        # споделен с center-deployer; празен = deployer изключен
    center_meshcontrol_url: str = ""       # по желание: MeshControl ≥2.3 (/api/health)
    center_netsight_url: str = ""          # по желание: NetSight
    center_probe_s: float = 30.0           # период на пробите

    # SMTP за имейл известия (празен host = имейл каналите дават ясна грешка)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""


@lru_cache
def settings() -> Settings:
    return Settings()
