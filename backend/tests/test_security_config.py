import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_production_rejects_a_default_jwt_secret():
    with pytest.raises(ValidationError, match="unique JWT_SECRET"):
        Settings(_env_file=None, environment="production")


def test_production_rejects_default_database_credentials():
    with pytest.raises(ValidationError, match="non-default PostgreSQL credential"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret="secure-production-secret-with-sufficient-length",
            cors_origins=["https://flowforge.example.com"],
        )


def test_production_accepts_secure_secret_and_database_configuration():
    configuration = Settings(
        _env_file=None,
        environment="production",
        jwt_secret="secure-production-secret-with-sufficient-length",
        database_url="postgresql+psycopg://service:strong-password@database:5432/flowforge",
        smtp_security="starttls",
        smtp_host="smtp.example.com",
        smtp_sender="FlowForge <noreply@example.com>",
        public_app_url="https://flowforge.example.com",
        cors_origins=["https://flowforge.example.com"],
    )
    assert configuration.environment == "production"


def test_production_requires_encrypted_smtp_delivery():
    with pytest.raises(ValidationError, match="SMTP configured with TLS"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret="secure-production-secret-with-sufficient-length",
            database_url="postgresql+psycopg://service:strong-password@database:5432/flowforge",
            smtp_security="none",
            smtp_host="smtp.example.com",
            smtp_sender="FlowForge <noreply@example.com>",
            public_app_url="https://flowforge.example.com",
            cors_origins=["https://flowforge.example.com"],
        )
