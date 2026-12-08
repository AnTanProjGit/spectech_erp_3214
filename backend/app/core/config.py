import secrets
from functools import lru_cache
from pathlib import Path
from typing import List
from urllib.parse import urlparse

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _resolve_backend_path(raw_path: str) -> Path:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        return (BACKEND_ROOT / candidate).resolve()
    return candidate.resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SpecialTech AI ERP API"
    app_version: str = "1.6.0"
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    # PostgreSQL 15+/17+ async connection string (set explicit credentials in backend/.env)
    database_url: str = Field(
        default="postgresql+asyncpg://postgres@localhost:5432/buildingmachinedb"
    )
    db_sslmode: str = "disable"
    db_pool_size: int = Field(default=10, ge=1, le=200)
    db_max_overflow: int = Field(default=20, ge=0, le=500)
    db_connect_timeout: int = Field(default=10, ge=1, le=120)
    sql_echo: bool = False
    log_level: str = "INFO"
    log_format: str = "auto"  # auto (json in production, text in dev) | json | text

    # Required (>= 32 chars) when APP_ENV=production; ephemeral random fallback in development
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    # Auth endpoint rate limiting (per client IP, sliding window)
    auth_rate_limit_max: int = Field(default=10, ge=1, le=200)
    auth_rate_limit_window_sec: int = Field(default=60, ge=10, le=3600)
    bootstrap_rate_limit_max: int = Field(default=5, ge=1, le=50)
    trust_proxy_headers: bool = False

    cors_origins: List[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ]
    )

    bootstrap_setup_token: str = ""
    gemini_api_key: str = ""
    local_llm_base_url: str = "http://127.0.0.1:11434/v1"
    local_llm_api_key: str = ""
    allow_local_network_probes: bool = False

    # GLONASS / GPS & external telemetry sensors
    glonass_api_url: str = ""
    glonass_api_login: str = ""
    glonass_api_token: str = ""
    telemetry_webhook_secret: str = ""
    max_webhook_secret: str = ""
    onec_api_secret: str = ""

    # OCR recognition for hour meters (м/ч) and odometers / mileage (км)
    ocr_enabled: bool = True
    ocr_engine: str = "auto"  # auto | local | onnx | easyocr | paddleocr | tesseract | gemini | disabled
    ocr_weights_dir: str = "./ocr_weights"
    ocr_min_confidence: float = Field(default=0.72, ge=0.1, le=1.0)
    ocr_max_image_mb: int = Field(default=10, ge=1, le=25)

    upload_dir: str = "./uploads"
    frontend_dist_dir: str = "../dist"

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    def validate_security_settings(self) -> None:
        """Fail fast on insecure defaults when running with APP_ENV=production."""
        if not self.is_production:
            return

        db_url = (self.database_url or "").strip()
        if not db_url:
            raise RuntimeError("DATABASE_URL обязателен при APP_ENV=production.")

        parsed = urlparse(db_url)
        db_password = (parsed.password or "").strip()
        if not db_password or db_password in {"postgres", "password", "admin", "changeme", "<PASSWORD>"} or "<PASSWORD>" in db_url:
            raise RuntimeError(
                "DATABASE_URL в режиме APP_ENV=production должен содержать надёжный пароль (без шаблонов и значений по умолчанию)."
            )

        secret = (self.jwt_secret_key or "").strip()
        if len(secret) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY обязателен при APP_ENV=production и должен содержать минимум 32 символа."
            )

        if any(origin.strip() == "*" for origin in self.cors_origins):
            raise RuntimeError(
                "CORS_ORIGINS в режиме APP_ENV=production не должен содержать wildcard '*'."
            )

        allowed_ssl_modes = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
        if self.db_sslmode not in allowed_ssl_modes:
            raise RuntimeError(
                "DB_SSLMODE содержит недопустимое значение PostgreSQL SSL mode."
            )

    @property
    def upload_path(self) -> Path:
        path = _resolve_backend_path(self.upload_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def ocr_weights_path(self) -> Path:
        path = _resolve_backend_path(self.ocr_weights_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def dist_path(self) -> Path:
        return _resolve_backend_path(self.frontend_dist_dir)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.is_production:
        settings.validate_security_settings()
    elif not settings.jwt_secret_key.strip():
        settings.jwt_secret_key = secrets.token_urlsafe(32)
    return settings
