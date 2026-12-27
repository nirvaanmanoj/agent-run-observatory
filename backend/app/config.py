"""Application settings, read from environment variables or the local .env file."""

from pathlib import Path
from typing import Literal, Self
from urllib.parse import parse_qs, urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # SecretStr prints as "**********", so secrets cannot leak through logs.
    database_url: SecretStr
    secret_key: SecretStr = Field(min_length=32)
    environment: Literal["development", "production"] = "development"
    # 5173 is the dashboard's development server, 8000 the API's own documentation page.
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

    # Proves that a request came through our Cloudflare forwarder. See rate_limit.py.
    proxy_secret: SecretStr | None = Field(default=None, min_length=32)
    registration_open: bool = True
    render_git_commit: str | None = None  # set by Render, shown by /health

    @field_validator("database_url", mode="after")
    @classmethod
    def use_our_driver(cls, value: SecretStr) -> SecretStr:
        """Accept addresses as database providers show them."""
        url = value.get_secret_value()
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return SecretStr("postgresql+psycopg://" + url.removeprefix(prefix))
        return value

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def check_origins(self) -> Self:
        """Refuse to start with origins that could never match or would be unsafe."""
        for origin in self.allowed_origins:
            parts = urlsplit(origin)
            if origin != f"{parts.scheme}://{parts.netloc}" or not parts.hostname or "*" in origin:
                raise ValueError(
                    f"ALLOWED_ORIGINS needs exact origins such as https://a.com: {origin}"
                )
            if self.is_production and parts.scheme != "https":
                raise ValueError(f"ALLOWED_ORIGINS must use https in production: {origin}")
        return self

    @model_validator(mode="after")
    def check_production(self) -> Self:
        if self.is_production:
            if self.proxy_secret is None:
                raise ValueError("PROXY_SECRET is required in production")
            query = parse_qs(urlsplit(self.database_url.get_secret_value()).query)
            if query.get("sslmode", [""])[-1] not in ("require", "verify-ca", "verify-full"):
                raise ValueError("DATABASE_URL needs sslmode=require in production")
        return self
