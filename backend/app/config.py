"""Application settings, read from environment variables or the local .env file."""

from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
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
