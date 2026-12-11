"""Unit tests for HL7 file splitting (pure string logic, no DB)."""

import pytest

from hios.ingest.hl7file import split_messages


def _msg(control: str) -> str:
    return f"MSH|^~\\&|A|B|C|D|20260101||ORU^R01|{control}|P|2.5.1\rOBX|1|NM|718-7||13.5|g/dL\r"


def test_single_message_crlf_normalised() -> None:
    text = _msg("X1").replace("\r", "\r\n")
    out = split_messages(text)
    assert len(out) == 1
    assert "\n" not in out[0]
    assert out[0].startswith("MSH")


def test_single_message_lf_normalised() -> None:
    text = _msg("X2").replace("\r", "\n")
    out = split_messages(text)
    assert len(out) == 1
    assert "\n" not in out[0]


def test_multiple_messages_split() -> None:
    out = split_messages(_msg("A") + _msg("B") + _msg("C"))
    assert len(out) == 3
    assert all(m.startswith("MSH") for m in out)


def test_leading_junk_before_first_msh_ignored() -> None:
    out = split_messages("junk\r" + _msg("J"))
    assert len(out) == 1
    assert out[0].startswith("MSH")


def test_empty_raises() -> None:
    with pytest.raises(ValueError, match="no MSH"):
        split_messages("")


def test_no_msh_raises() -> None:
    with pytest.raises(ValueError, match="no MSH"):
        split_messages("PID|1||x\rOBX|1|NM|718-7||1\r")


def test_nul_rejected() -> None:
    with pytest.raises(ValueError, match="0x00"):
        split_messages(_msg("N") + "\x00")


def test_framing_byte_rejected() -> None:
    with pytest.raises(ValueError, match="0x0B"):
        split_messages("\x0b" + _msg("F"))


def test_max_messages_enforced() -> None:
    with pytest.raises(ValueError, match="2-message limit"):
        split_messages(_msg("A") + _msg("B") + _msg("C"), max_messages=2)


def test_whitespace_only_raises() -> None:
    with pytest.raises(ValueError, match="no MSH"):
        split_messages("   \r\n  ")
