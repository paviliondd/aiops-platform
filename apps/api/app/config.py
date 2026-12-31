from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://aiops:aiops_dev_only@localhost:5432/aiops"
    redis_url: str = "redis://localhost:6379/0"  # optional: empty skips the readiness check
    temporal_address: str = "localhost:7233"
    execution_task_queue: str = Field(default="aiops-execution",pattern=r"^[a-z][a-z0-9-]{1,63}$")
    vault_addr: str = "http://localhost:8200"
    cors_origins: str = "http://localhost:3000"

    k8s_clusters: str = "[]"
    aws_billing_scopes: str = "[]"
    aws_cost_transport_enabled: bool = False
    aws_cost_token_file: str = ""
    aws_cost_daily_limit: int = Field(default=1, ge=1, le=10)
    public_url: str = ""
    panel_entry: str = ""  # secret first part of the address, when the panel guards the site
    runbooks_enabled: bool = False
    gitops_targets: str = "[]"
    gitops_token_env: str = Field(default="GITHUB_APP_TOKEN",pattern=r"^[A-Z][A-Z0-9_]{0,63}$")
    gitops_repository: str = Field(default="", pattern=r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?$")
    notifications_enabled: bool = False
    notification_outbox_enabled: bool = False
    notification_config_revision: str = Field(default='initial',pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$')
    notification_channels: str = "[]"

    watcher_poll_seconds: int = Field(default=5, ge=1, le=60)

    opa_url: str = "http://localhost:8181"

    # LLM Gateway (muc 1.9). Danh sach provider/model dang JSON; de trong = tat gateway.
    # Vi du: [{"provider":"anthropic","model":"<ten-model>","api_key_env":"ANTHROPIC_API_KEY",
    #          "input_usd_per_mtok":3.0,"output_usd_per_mtok":15.0}]
    llm_providers: str = "[]"
    llm_daily_budget_usd: float = 5.0
    llm_max_input_chars: int = 60000
    # Reasoning models spend output tokens on thinking before they write the JSON answer.
    llm_max_output_tokens: int = 8000

    # Automatic diagnosis. Rules always run; the LLM pass needs LLM_PROVIDERS and stays inside the daily budget.
    auto_analyze_enabled: bool = True
    auto_analyze_max_attempts: int = Field(default=3, ge=1, le=10)
    default_language: Literal["vi", "en"] = "vi"

    # Incident lifecycle.
    auto_resolve_minutes: int = Field(default=10, ge=0, le=1440)  # 0 disables automatic resolution
    escalate_minutes: int = Field(default=15, ge=0, le=1440)      # 0 disables escalation

    # Error log collection.
    log_scan_enabled: bool = True
    log_scan_seconds: int = Field(default=60, ge=15, le=3600)
    log_spike_threshold: int = Field(default=20, ge=1, le=100000)
    log_retention_days: int = Field(default=30, ge=1, le=365)

    # Learned detection, inventory and measurements.
    log_sources: str = "[]"          # Loki, Elasticsearch, Graylog, Splunk or CloudWatch; see logsources.py
    trace_sources: str = "[]"        # Tempo or Jaeger; see traces.py
    aws_accounts: str = "[]"         # accounts to watch, read only; see aws_watch.py
    aws_token_file: str = ""         # the pod's identity token for AWS; empty: an access key that may only assume the role
    aws_scan_seconds: int = Field(default=600, ge=120, le=86400)
    aws_open_incidents: bool = True
    inventory_seconds: int = Field(default=60, ge=15, le=3600)
    warning_scan_seconds: int = Field(default=600, ge=60, le=86400)
    watch_configmaps: bool = False   # needs permission to list ConfigMaps
    # CPU and memory of every pod in five-minute steps, for the charts. Older usage stays as hourly values per workload.
    pod_usage_hours: int = Field(default=48, ge=1, le=336)
    telemetry_retention_days: int = Field(default=35, ge=2, le=400)
    incident_retention_days: int = Field(default=365, ge=0, le=3650)  # counted from the day it was resolved; 0 keeps everything
    notify_resolved: bool = True
    self_watch_enabled: bool = True  # the API reports a collector that went quiet; see selfwatch.py
    # A good backup older than this is reported; 0: backups are not made by the chart.
    backup_max_age_hours: int = Field(default=0, ge=0, le=8784)

    # temporal: durable workflow. inline: the API executes, the collector verifies after 180 seconds.
    execution_backend: Literal["temporal", "inline"] = "temporal"

    # oidc: external identity provider. local: accounts stored by this service.
    auth_mode: Literal["oidc", "local"] = "oidc"
    local_auth_secret: str = ""
    local_admin_username: str = "admin"
    local_admin_password: str = ""
    local_session_minutes: int = Field(default=480, ge=5, le=1440)

    # Encrypts what administrators enter on the Connections page. Empty: derived from local_auth_secret.
    connections_key: str = ""

    # Maps a chat identity to a platform account:
    # {"slack:U012AB3CD": {"username": "alice", "role": "approver"}}
    chatops_identities: str = "{}"

    # OIDC (Keycloak). Issuer phai khop claim "iss" trong token (URL ma trinh duyet thay).
    oidc_issuer: str = "http://localhost:8080/realms/aiops"
    # JWKS lay tu URL noi bo (trong Docker network API goi qua ten dich vu keycloak)
    oidc_jwks_url: str = "http://localhost:8080/realms/aiops/protocol/openid-connect/certs"
    oidc_client_id: str = "aiops-web"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
