from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    app_name: str = "AKA Growth Engine"
    api_prefix: str = "/api/v1"
    secret_key: str = "dev-secret-key-change-in-production-32bytes"
    access_token_expire_minutes: int = 60 * 12
    auth_cookie_name: str = "aka_access_token"
    auth_cookie_secure: bool | None = None
    auth_cookie_domain: str = ""
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    database_url: str = "sqlite:///./aka_growth_engine.db"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = ""

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    default_ai_provider: str = "local"
    ai_enable_llm_outreach: bool = True
    ai_enable_llm_reply_fallback: bool = True

    google_places_api_key: str = ""
    exa_api_key: str = ""
    apify_api_key: str = ""
    apify_google_maps_actor: str = "compass/crawler-google-places"
    search_enable_ddgs: bool = True
    pagespeed_api_key: str = ""
    crawl_timeout_seconds: int = 12
    crawl_max_bytes: int = 2_000_000
    crawl_max_pages: int = 12
    crawl_use_browser_fallback: bool = True
    crawl_browser_timeout_ms: int = 20000

    email_provider: str = "console"
    email_from_address: str = "outreach@akainnovations.example"
    email_webhook_secret: str = "dev-webhook-secret"
    resend_webhook_secret: str = ""
    resend_api_key: str = ""
    outbound_enforce_quiet_hours: bool = False
    outbound_start_hour_ist: int = 9
    outbound_end_hour_ist: int = 20

    seed_admin_email: str = "admin@akainnovations.in"
    seed_admin_password: str = "AdminChangeMe123!"
    auto_seed: bool = True

    public_intake_api_key: str = ""
    public_app_url: str = "https://admin.akainnovations.com"
    analytics_provider: str = "internal"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower().strip() not in {"development", "dev", "test", "local"}

    def validate_production_security(self) -> None:
        """Fail closed at startup if insecure dev defaults are present in production."""
        if not self.is_production:
            return
        issues: list[str] = []
        if self.secret_key in {"", "dev-secret-key-change-in-production-32bytes", "change-me-in-production"} or len(self.secret_key) < 32:
            issues.append("SECRET_KEY must be a strong random value of at least 32 characters")
        if self.email_webhook_secret in {"", "dev-webhook-secret"}:
            issues.append("EMAIL_WEBHOOK_SECRET must be set to a strong non-default secret")
        if not self.public_intake_api_key:
            issues.append("PUBLIC_INTAKE_API_KEY must be set in production to protect /public/inquiries")
        if "*" in self.cors_origin_list:
            issues.append("CORS_ORIGINS must not contain wildcard '*' when credentials are enabled")
        if self.auto_seed and self.seed_admin_password == "AdminChangeMe123!":
            issues.append("AUTO_SEED cannot use the default SEED_ADMIN_PASSWORD in production")
        if issues:
            raise RuntimeError("Production security check failed: " + "; ".join(issues))


@lru_cache
def get_settings() -> Settings:
    return Settings()
