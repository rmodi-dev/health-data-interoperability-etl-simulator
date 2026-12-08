"""Unit tests for provider identity extraction and registry (no network, no DB)."""

import pytest

from hios.auth.oidc import build_oauth, extract_identity, microsoft_metadata_url


def test_google_extraction() -> None:
    ident = extract_identity(
        "google",
        {"sub": "g-1", "email": "User@Example.org", "email_verified": True, "name": "User"},
    )
    assert ident.email == "user@example.org"
    assert ident.email_verified is True
    assert ident.subject == "g-1"


def test_microsoft_extraction_preferred_username() -> None:
    ident = extract_identity(
        "microsoft", {"sub": "m-1", "preferred_username": "Org@Example.org", "name": "Org"}
    )
    assert ident.email == "org@example.org"
    assert ident.email_verified is True


def test_github_extraction_primary_verified() -> None:
    ident = extract_identity(
        "github",
        {
            "user": {"id": 42, "login": "octo", "name": "Octo"},
            "emails": [
                {"email": "alt@example.org", "primary": False, "verified": True},
                {"email": "octo@example.org", "primary": True, "verified": True},
            ],
        },
    )
    assert ident.subject == "42"
    assert ident.email == "octo@example.org"
    assert ident.email_verified is True
    assert ident.display_name == "Octo"


def test_github_unverified_email_not_verified() -> None:
    ident = extract_identity(
        "github",
        {
            "user": {"id": 7, "login": "x"},
            "emails": [{"email": "x@example.org", "primary": True, "verified": False}],
        },
    )
    assert ident.email == ""
    assert ident.email_verified is False


def test_unknown_provider_raises() -> None:
    with pytest.raises(ValueError):
        extract_identity("nope", {})


def test_registry_registers_configured_providers() -> None:
    oauth = build_oauth({"google": ("id", "secret"), "github": ("id", "secret")})
    assert hasattr(oauth, "google")
    assert hasattr(oauth, "github")
    assert not hasattr(oauth, "microsoft")


def test_microsoft_metadata_url_default_is_common() -> None:
    assert microsoft_metadata_url("common") == (
        "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration"
    )


def test_microsoft_metadata_url_uses_configured_tenant() -> None:
    assert microsoft_metadata_url("consumers") == (
        "https://login.microsoftonline.com/consumers/v2.0/.well-known/openid-configuration"
    )
    assert "9188040d-6c67-4c5b-b112-36a304b66dad" in microsoft_metadata_url(
        "9188040d-6c67-4c5b-b112-36a304b66dad"
    )
