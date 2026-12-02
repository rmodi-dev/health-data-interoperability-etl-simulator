"""Application settings, read from the environment / .env (12-factor)."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """Runtime configuration. Secrets come from .env or the environment only."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "hios"
    postgres_user: str = "hios"
    postgres_password: SecretStr = SecretStr("")

    api_host: str = "127.0.0.1"
    api_port: int = 8000

    mllp_host: str = "127.0.0.1"
    mllp_port: int = 2575

    secret_key: SecretStr = SecretStr("")

    @property
    def database_url(self) -> URL:
        """SQLAlchemy URL for psycopg v3. URL.create escapes credentials safely."""
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
