"""Unit tests: loopback detection and role-gated tool links (ADR 0006).

Fixtures use reserved documentation values (RFC 2606 domains, RFC 5737 IPs).
"""

from hios.auth.models import AppUser
from hios.web.deps import is_loopback_url, tool_links


def test_is_loopback_url() -> None:
    assert is_loopback_url("http://127.0.0.1:3000") is True
    assert is_loopback_url("http://localhost:3000") is True
    assert is_loopback_url("https://dagster.example.org") is False
    assert is_loopback_url("http://192.0.2.10:3000") is False


def test_anonymous_gets_no_tool_links() -> None:
    assert tool_links(None) == {"dagster": "", "prometheus": ""}


def test_viewer_gets_no_tool_links() -> None:
    assert tool_links(AppUser(role="viewer")) == {"dagster": "", "prometheus": ""}


def test_operator_gets_dagster_only() -> None:
    links = tool_links(AppUser(role="operator"))
    assert links["dagster"] == "/dagster"
    assert links["prometheus"] == ""


def test_admin_gets_both_tools() -> None:
    links = tool_links(AppUser(role="admin"))
    assert links["dagster"] == "/dagster"
    assert links["prometheus"] == "/prometheus"
