"""Unit tests: the Dagster UI link is hidden when it points at loopback.

Fixtures use reserved documentation values (RFC 2606 domains, RFC 5737 IPs);
nothing here refers to any real deployment.
"""

from hios.web.deps import public_dagster_url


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
