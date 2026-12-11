"""Unit tests: Dagster UI link visibility by role and loopback.

Fixtures use reserved documentation values (RFC 2606 domains, RFC 5737 IPs);
nothing here refers to any real deployment.
"""

from hios.auth.models import AppUser
from hios.web.deps import dagster_link, is_loopback_url, public_dagster_url


def test_loopback_urls_are_hidden() -> None:
    assert public_dagster_url("http://127.0.0.1:3000") == ""
    assert public_dagster_url("http://localhost:3000") == ""
    assert public_dagster_url("http://[::1]:3000") == ""


def test_empty_url_is_hidden() -> None:
    assert public_dagster_url("") == ""


def test_public_url_is_kept() -> None:
    url = "https://dagster.example.org:8443"
    assert public_dagster_url(url) == url


def test_non_loopback_ip_is_kept() -> None:
    url = "http://192.0.2.10:3000"
    assert public_dagster_url(url) == url


def test_is_loopback_url() -> None:
    assert is_loopback_url("http://127.0.0.1:3000") is True
    assert is_loopback_url("http://localhost:3000") is True
    assert is_loopback_url("https://dagster.example.org") is False


def test_admin_keeps_loopback_link() -> None:
    url = "http://127.0.0.1:3000"
    assert dagster_link(url, AppUser(role="admin")) == url


def test_viewer_hides_loopback_link() -> None:
    assert dagster_link("http://127.0.0.1:3000", AppUser(role="viewer")) == ""


def test_anonymous_hides_loopback_link() -> None:
    assert dagster_link("http://127.0.0.1:3000", None) == ""


def test_public_link_shown_to_all_roles() -> None:
    url = "https://dagster.example.org:8443"
    assert dagster_link(url, AppUser(role="admin")) == url
    assert dagster_link(url, AppUser(role="viewer")) == url
