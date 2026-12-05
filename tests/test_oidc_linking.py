"""Integration tests: verified-email OIDC account linking against real Postgres."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hios.auth.models import AppUser, OidcIdentity
from hios.auth.oidc import OidcIdentity as OidcIdentityInput
from hios.auth.service import AuthError, register_user, upsert_oidc_user

pytestmark = pytest.mark.integration


def _ident(subject: str, email: str, verified: bool = True) -> OidcIdentityInput:
    return OidcIdentityInput(
        provider="google", subject=subject, email=email, email_verified=verified, display_name="Fed"
    )


def test_oidc_creates_user_and_relogin_same_user(db_session: Session) -> None:
    first = upsert_oidc_user(db_session, identity=_ident("g-100", "fed@example.org"))
    second = upsert_oidc_user(db_session, identity=_ident("g-100", "fed@example.org"))
    assert first.id == second.id
    assert db_session.execute(select(func.count()).select_from(AppUser)).scalar_one() == 1
    assert db_session.execute(select(func.count()).select_from(OidcIdentity)).scalar_one() == 1


def test_oidc_links_to_existing_local_account(db_session: Session) -> None:
    local = register_user(db_session, email="shared@example.org", password="pw-local")
    fed = upsert_oidc_user(db_session, identity=_ident("g-200", "shared@example.org"))
    assert fed.id == local.id
    assert db_session.execute(select(func.count()).select_from(AppUser)).scalar_one() == 1


def test_oidc_unverified_email_rejected(db_session: Session) -> None:
    with pytest.raises(AuthError):
        upsert_oidc_user(db_session, identity=_ident("g-300", "no@example.org", verified=False))
    assert db_session.execute(select(func.count()).select_from(AppUser)).scalar_one() == 0
