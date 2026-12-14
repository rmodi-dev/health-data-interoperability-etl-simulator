"""Web-tier settings: session secret, OIDC credentials, proxied tool upstreams.

Additive BaseSettings reading .env; a provider with empty id/secret is disabled.
SECRET_KEY signs the transient Authlib state cookie (set a strong value outside the lab).
PUBLIC_BASE_URL is the URL browsers use; OIDC redirect_uri is built from it so it
matches provider-registered callbacks exactly, independent of proxy headers.
MICROSOFT_TENANT_ID must be concrete ("consumers" or a tenant ID) for iss validation.
The Dagster selector names default to this repo's single code location, verified
by GraphQL introspection; override them if the code location is renamed.
Upstreams are loopback-only: the proxy refuses any other host (ADR 0006).
"""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class WebSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    secret_key: SecretStr = SecretStr("dev-only-change-me")
    public_base_url: str = ""
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    microsoft_client_id: str = ""
    microsoft_client_secret: SecretStr = SecretStr("")
    microsoft_tenant_id: str = "common"
    github_client_id: str = ""
    github_client_secret: SecretStr = SecretStr("")
    dagster_ui_url: str = "/dagster"
    dagster_upstream_url: str = "http://127.0.0.1:3000"
    dagster_graphql_url: str = "http://127.0.0.1:3000/dagster/graphql"
    prometheus_upstream_url: str = "http://127.0.0.1:9090"
    dagster_job_name: str = "simulate_feed_job"
    dagster_repository_name: str = "__repository__"
    dagster_location_name: str = "hios.pipeline.assets"

    def oauth_clients(self) -> dict[str, tuple[str, str]]:
        clients: dict[str, tuple[str, str]] = {}
        for name in ("google", "microsoft", "github"):
            cid = getattr(self, f"{name}_client_id")
            secret = getattr(self, f"{name}_client_secret").get_secret_value()
            if cid and secret:
                clients[name] = (cid, secret)
        return clients
