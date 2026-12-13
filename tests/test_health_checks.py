"""Unit tests for the health probes (no database; loopback sockets only)."""

import socket

from hios.web import health


def test_check_mllp_ok_against_a_listener() -> None:
    with socket.socket() as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        out = health.check_mllp("127.0.0.1", port)
    assert out["ok"] is True
    assert out["name"] == "mllp"


def test_check_mllp_down_on_a_closed_port() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    out = health.check_mllp("127.0.0.1", port, timeout=0.5)
    assert out["ok"] is False
    assert out["detail"]


def test_parse_graphql_ping_ok() -> None:
    out = health.parse_graphql_ping({"data": {"__typename": "Query"}})
    assert out["ok"] is True


def test_parse_graphql_ping_error() -> None:
    out = health.parse_graphql_ping({"errors": [{"message": "boom"}]})
    assert out["ok"] is False
    assert out["detail"] == "boom"
