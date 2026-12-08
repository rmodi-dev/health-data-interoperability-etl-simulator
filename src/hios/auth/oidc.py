"""OIDC/OAuth2 client registry (Authlib) and provider identity extraction.

Google and Microsoft are OIDC (discovery via server_metadata_url); GitHub is
OAuth2 (no id_token) so identity comes from /user and /user/emails. State and
PKCE are handled by Authlib's Starlette integration (transient signed-cookie
state); the durable login session is our server-side AppSession.

Microsoft's /common discovery document publishes a templated issuer
(".../{tenantid}/v2.0"), which cannot match a token's concrete iss claim.
A concrete tenant must therefore be configured: "consumers" for personal
Microsoft accounts, or a directory (tenant) ID for work/school accounts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from authlib.integrations.starlette_client import OAuth

PROVIDER_LABELS = {"google": "Google", "microsoft": "Microsoft", "github": "GitHub"}

GOOGLE_METADATA = "https://accounts.google.com/.well-known/openid-configuration"


def microsoft_metadata_url(tenant: str) -> str:
    """Discovery URL for a Microsoft tenant ("common", "consumers", or a tenant ID)."""
    return f"https://login.microsoftonline.com/{tenant}/v2.0/.well-known/openid-configuration"


@dataclass(frozen=True, slots=True)
class OidcIdentity:
    provider: str
    subject: str
    email: str
    email_verified: bool
    display_name: str | None


def build_oauth(clients: dict[str, tuple[str, str]], *, microsoft_tenant: str = "common") -> OAuth:
    """Register only the providers that have credentials configured."""
    oauth = OAuth()
    if "google" in clients:
        cid, secret = clients["google"]
        oauth.register(
            name="google",
            client_id=cid,
            client_secret=secret,
            server_metadata_url=GOOGLE_METADATA,
            client_kwargs={"scope": "openid email profile"},
        )
    if "microsoft" in clients:
        cid, secret = clients["microsoft"]
        oauth.register(
            name="microsoft",
            client_id=cid,
            client_secret=secret,
            server_metadata_url=microsoft_metadata_url(microsoft_tenant),
            client_kwargs={"scope": "openid email profile"},
        )
    if "github" in clients:
        cid, secret = clients["github"]
        oauth.register(
            name="github",
            client_id=cid,
            client_secret=secret,
            access_token_url="https://github.com/login/oauth/access_token",
            authorize_url="https://github.com/login/oauth/authorize",
            api_base_url="https://api.github.com/",
            client_kwargs={"scope": "read:user user:email"},
        )
    return oauth


def extract_identity(provider: str, payload: dict[str, Any]) -> OidcIdentity:
    """Normalise a provider payload into a linkable identity."""
    if provider == "google":
        return OidcIdentity(
            provider=provider,
            subject=str(payload["sub"]),
            email=str(payload.get("email", "")).lower(),
            email_verified=bool(payload.get("email_verified", False)),
            display_name=payload.get("name"),
        )
    if provider == "microsoft":
        email = str(payload.get("email") or payload.get("preferred_username") or "").lower()
        return OidcIdentity(
            provider=provider,
            subject=str(payload["sub"]),
            email=email,
            # Microsoft tenant addresses are organisation-managed; treat as verified.
            email_verified=bool(email),
            display_name=payload.get("name"),
        )
    if provider == "github":
        user = payload["user"]
        emails = payload.get("emails", [])
        primary = next((e for e in emails if e.get("primary") and e.get("verified")), None)
        return OidcIdentity(
            provider=provider,
            subject=str(user["id"]),
            email=str(primary["email"]).lower() if primary else "",
            email_verified=primary is not None,
            display_name=user.get("name") or user.get("login"),
        )
    raise ValueError(f"unknown provider {provider!r}")
