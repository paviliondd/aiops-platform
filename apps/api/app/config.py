from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://aiops:aiops_dev_only@localhost:5432/aiops"
    redis_url: str = "redis://localhost:6379/0"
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
    llm_max_output_tokens: int = 2000

    # OIDC (Keycloak). Issuer phai khop claim "iss" trong token (URL ma trinh duyet thay).
    oidc_issuer: str = "http://localhost:8080/realms/aiops"
    # JWKS lay tu URL noi bo (trong Docker network API goi qua ten dich vu keycloak)
    oidc_jwks_url: str = "http://localhost:8080/realms/aiops/protocol/openid-connect/certs"
    oidc_client_id: str = "aiops-web"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
