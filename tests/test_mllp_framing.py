"""Unit tests for the MLLP framing codec (no sockets required)."""

import pytest

from hios.ingest.mllp import (
    ACK_AA,
    ACK_AE,
    CR,
    EB,
    SB,
    MllpFramingError,
    build_ack,
    parse_msh_fields,
    split_frames,
    unwrap_frame,
    wrap_frame,
)

MSG = b"MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|C-1|P|2.5.1\r"


def test_wrap_unwrap_roundtrip() -> None:
    framed = wrap_frame(MSG)
    assert framed.startswith(SB)
    assert framed.endswith(EB + CR)
    assert unwrap_frame(framed) == MSG


def test_wrap_rejects_framing_bytes_in_payload() -> None:
    with pytest.raises(MllpFramingError):
        wrap_frame(b"MSH|" + SB + b"bad")
    with pytest.raises(MllpFramingError):
        wrap_frame(b"MSH|" + EB + b"bad")


def test_unwrap_rejects_bad_envelopes() -> None:
    with pytest.raises(MllpFramingError):
        unwrap_frame(MSG + EB + CR)  # missing SB
    with pytest.raises(MllpFramingError):
        unwrap_frame(SB + MSG + EB)  # missing CR


def test_split_frames_handles_multiple_and_partial() -> None:
    stream = wrap_frame(MSG) + wrap_frame(MSG) + SB + b"MSH|partial"
    payloads = list(split_frames(stream))
    assert payloads == [MSG, MSG]


def test_msh_parse_and_ack_echo_control_id() -> None:
    msh = parse_msh_fields(MSG)
    assert msh.control_id == "C-1"
    assert msh.message_type == "ORU^R01"
    ack = unwrap_frame(build_ack(msh, ACK_AA))
    assert b"MSA|AA|C-1" in ack
    with pytest.raises(ValueError):
        build_ack(msh, "ZZ")
    assert ACK_AE == "AE"
