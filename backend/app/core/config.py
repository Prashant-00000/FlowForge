from typing import Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "FlowForge"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://flowforge:flowforge@postgres:5432/flowforge"
    redis_url: str = "redis://redis:6379/0"
    jwt_secret: str = "change-this-development-secret"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    login_rate_limit: int = 10
    login_rate_window_seconds: int = 60
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8080"]
    public_app_url: str = "http://localhost:8080"
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_sender: str = "FlowForge <flowforge@localhost>"
    smtp_security: Literal["none", "starttls", "ssl"] = "none"
    smtp_timeout_seconds: int = 10

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_production_secrets(self) -> Self:
        if self.jwt_algorithm != "HS256":
            raise ValueError("JWT_ALGORITHM must be HS256")
        if self.environment.lower() in {"prod", "production"}:
            insecure_secrets = {
                "change-this-development-secret",
                "insecure-development-only-change-me",
                "replace-with-a-long-random-secret",
            }
            if (
                len(self.jwt_secret) < 32
                or self.jwt_secret in insecure_secrets
                or "development" in self.jwt_secret.lower()
                or "replace" in self.jwt_secret.lower()
            ):
                raise ValueError("Production requires a unique JWT_SECRET of at least 32 characters")
            if "*" in self.cors_origins:
                raise ValueError("Production CORS origins cannot include a wildcard")
            if any(not origin.startswith("https://") for origin in self.cors_origins):
                raise ValueError("Production CORS origins must use HTTPS")
            if "flowforge:flowforge@" in self.database_url:
                raise ValueError("Production requires a non-default PostgreSQL credential")
            if (
                not self.smtp_host
                or self.smtp_host.lower() in {"mailpit", "localhost", "127.0.0.1"}
                or "@localhost" in self.smtp_sender.lower()
                or self.smtp_security == "none"
            ):
                raise ValueError("Production requires SMTP configured with TLS")
            if not self.public_app_url.startswith("https://"):
                raise ValueError("Production PUBLIC_APP_URL must use HTTPS")
            if bool(self.smtp_username) != bool(self.smtp_password):
                raise ValueError("SMTP username and password must be configured together")
        return self


settings = Settings()
