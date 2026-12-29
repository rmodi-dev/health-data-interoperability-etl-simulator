"""Unit tests: the feed op's protocol branch, invoked in-process.

build_op_context runs the op's compute function without a Dagster instance,
executor or run storage, so this needs no database, socket or event loop. The
senders are capturing fakes: what is under test is the branch and its arguments,
not the transport, which the client tests cover.

Settings is stubbed so the assertions do not depend on ambient environment.
"""

from types import SimpleNamespace

import pytest
from dagster import build_op_context

from hios.pipeline import feed

_SETTINGS = SimpleNamespace(
    mllp_host="10.0.0.1", mllp_port=2575, astm_host="10.0.0.2", astm_port=2576
)


@pytest.fixture
def sent(monkeypatch) -> dict:
    calls: dict = {}

    def _hl7(payloads, host, port):
        calls["hl7"] = (list(payloads), host, port)
        return {"aa": len(payloads), "ae": 0}

    def _astm(payloads, host, port):
        calls["astm"] = (list(payloads), host, port)
        return {"ack": len(payloads), "nak": 0}

    monkeypatch.setattr(feed, "Settings", lambda: _SETTINGS)
    monkeypatch.setattr(feed, "send_batch", _hl7)
    monkeypatch.setattr(feed, "send_astm_batch", _astm)
    return calls


def test_astm_branch_uses_the_astm_sender_and_its_host(sent) -> None:
    out = feed.simulate_feed(
        build_op_context(config={"count": 2, "seed": 7, "malformed_ratio": 0.0, "protocol": "astm"})
    )
    assert out == {"ack": 2, "nak": 0}
    assert "hl7" not in sent
    payloads, host, port = sent["astm"]
    assert (host, port) == ("10.0.0.2", 2576)
    assert len(payloads) == 2
    assert all(p.startswith("H|") for p in payloads)


def test_hl7_branch_uses_the_mllp_sender_and_its_host(sent) -> None:
    out = feed.simulate_feed(
        build_op_context(config={"count": 3, "seed": 7, "malformed_ratio": 0.0, "protocol": "hl7"})
    )
    assert out == {"aa": 3, "ae": 0}
    assert "astm" not in sent
    payloads, host, port = sent["hl7"]
    assert (host, port) == ("10.0.0.1", 2575)
    assert len(payloads) == 3
    assert all(p.startswith("MSH|") for p in payloads)


def test_unknown_protocol_is_refused_before_anything_is_sent(sent) -> None:
    with pytest.raises(ValueError, match="protocol must be hl7 or astm"):
        feed.simulate_feed(
            build_op_context(
                config={"count": 1, "seed": 7, "malformed_ratio": 0.0, "protocol": "dicom"}
            )
        )
    assert sent == {}
