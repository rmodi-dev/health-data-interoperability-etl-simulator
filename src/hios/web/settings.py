"""Web-tier settings: session secret, OIDC credentials, Dagster endpoints.

Additive BaseSettings reading .env; a provider with empty id/secret is disabled.
SECRET_KEY signs the transient Authlib state cookie (set a strong value outside the lab).
"""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class WebSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    secret_key: SecretStr = SecretStr("dev-only-change-me")
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    microsoft_client_id: str = ""
    microsoft_client_secret: SecretStr = SecretStr("")
    github_client_id: str = ""
    github_client_secret: SecretStr = SecretStr("")
    dagster_ui_url: str = "http://127.0.0.1:3000"
    dagster_graphql_url: str = "http://127.0.0.1:3000/graphql"

    def oauth_clients(self) -> dict[str, tuple[str, str]]:
        clients: dict[str, tuple[str, str]] = {}
        for name in ("google", "microsoft", "github"):
            cid = getattr(self, f"{name}_client_id")
            secret = getattr(self, f"{name}_client_secret").get_secret_value()
            if cid and secret:
                clients[name] = (cid, secret)
        return clients
