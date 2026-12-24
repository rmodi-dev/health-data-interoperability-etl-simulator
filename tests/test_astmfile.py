"""Unit tests for ASTM file splitting (pure string logic, no DB)."""

import pytest

from hios.ingest.astmfile import split_messages


def _msg(control: str) -> str:
    return (
        f"H|\\^&||{control}|SYNTH_LIS|||||||P|1\r"
        "P|1||MRN-1||SYNTHETIC^Test||19800101|M\r"
        "O|1|SPM-1||^^^718-7^Hemoglobin^LN|||20260101000000\r"
        "R|1|^^^718-7^Hemoglobin^LN|13.5|g/dL|12.0-16.0|N||F||||20260101010000\r"
        "L|1|N\r"
    )


def test_single_message_crlf_normalised() -> None:
    out = split_messages(_msg("A1").replace("\r", "\r\n"))
    assert len(out) == 1
    assert "\n" not in out[0]
    assert out[0].startswith("H|")


def test_single_message_lf_normalised() -> None:
    out = split_messages(_msg("A2").replace("\r", "\n"))
    assert len(out) == 1
    assert "\n" not in out[0]


def test_multiple_messages_split() -> None:
    out = split_messages(_msg("A") + _msg("B") + _msg("C"))
    assert len(out) == 3
    assert all(m.startswith("H|") for m in out)


def test_leading_junk_before_first_h_ignored() -> None:
    out = split_messages("junk\r" + _msg("J"))
    assert len(out) == 1
    assert out[0].startswith("H|")


def test_empty_raises() -> None:
    with pytest.raises(ValueError, match="no H record"):
        split_messages("")


def test_no_h_record_raises() -> None:
    with pytest.raises(ValueError, match="no H record"):
        split_messages("P|1||MRN-1\rR|1|^^^718-7|1|g/dL\r")


def test_nul_rejected() -> None:
    with pytest.raises(ValueError, match="0x00"):
        split_messages(_msg("N") + "\x00")


def test_framing_byte_rejected() -> None:
    with pytest.raises(ValueError, match="0x02"):
        split_messages("\x02" + _msg("F"))


def test_max_messages_enforced() -> None:
    with pytest.raises(ValueError, match="2-message limit"):
        split_messages(_msg("A") + _msg("B") + _msg("C"), max_messages=2)


def test_whitespace_only_raises() -> None:
    with pytest.raises(ValueError, match="no H record"):
        split_messages("   \r\n  ")
