"""Unit tests for password hashing, tokens, and role ordering (no database)."""

import pytest

from hios.auth.models import AppUser
from hios.auth.passwords import hash_password, verify_password
from hios.auth.service import require_role
from hios.auth.tokens import new_token, token_sha256


def test_password_roundtrip_and_rejection() -> None:
    h = hash_password("correct horse battery staple")
    assert verify_password(h, "correct horse battery staple") is True
    assert verify_password(h, "wrong") is False


def test_password_hash_is_argon2id() -> None:
    assert hash_password("x").startswith("$argon2id$")


def test_tokens_unique_and_hash_stable() -> None:
    a, b = new_token(), new_token()
    assert a != b
    assert token_sha256(a) == token_sha256(a)
    assert len(token_sha256(a)) == 64


def test_require_role_ordering() -> None:
    viewer = AppUser(role="viewer")
    operator = AppUser(role="operator")
    admin = AppUser(role="admin")
    require_role(admin, "viewer")
    require_role(operator, "operator")
    with pytest.raises(PermissionError):
        require_role(viewer, "operator")
    with pytest.raises(PermissionError):
        require_role(operator, "admin")
