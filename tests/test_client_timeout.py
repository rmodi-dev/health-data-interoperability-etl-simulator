"""Integration tests: a listener that accepts but never replies times out.

The routes' handling of TimeoutError and OSError is covered deterministically
elsewhere. This exercises the clients' own read expiry, which needs a real
socket: a fake transport cannot prove that wait_for actually fires.

The peer must eventually close. asyncio's writer.wait_closed() waits for
connection_lost, which needs the far end to close too — a handler that never
closes hangs the client's teardown rather than the read. The handler therefore
stays silent long enough for the read to expire, then closes.

An outer bound turns any future hang into a failure in seconds. Elapsed time is
asserted so that outer bound cannot be mistaken for the read expiry.
"""

import asyncio
import time

import pytest

from hios.simulator import astm_client, client

pytestmark = pytest.mark.integration

_MLLP = "MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|TO-1|P|2.5.1\r"
_ASTM = "H|\\^&||TO-2|SYNTH_LIS|||||||P|1\rL|1|N\r"

_READ_TIMEOUT = 0.2
_PEER_CLOSES_AFTER = 0.6
_OUTER_BOUND = 5.0


async def _silent_then_close(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Neither read nor reply, then close so the client's teardown can finish."""
    await asyncio.sleep(_PEER_CLOSES_AFTER)
    writer.close()


def test_mllp_client_read_expires(monkeypatch) -> None:
    monkeypatch.setattr(client, "READ_TIMEOUT_SECONDS", _READ_TIMEOUT)

    async def run() -> None:
        server = await asyncio.start_server(_silent_then_close, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            start = time.monotonic()
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(
                    client.send_batch_async([_MLLP], "127.0.0.1", port), _OUTER_BOUND
                )
            assert time.monotonic() - start < 2.0, "outer bound fired, not the read expiry"
        finally:
            server.close()

    asyncio.run(run())


def test_astm_client_read_expires(monkeypatch) -> None:
    monkeypatch.setattr(astm_client, "READ_TIMEOUT_SECONDS", _READ_TIMEOUT)

    async def run() -> None:
        server = await asyncio.start_server(_silent_then_close, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            start = time.monotonic()
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(
                    astm_client.send_astm_batch_async([_ASTM], "127.0.0.1", port), _OUTER_BOUND
                )
            assert time.monotonic() - start < 2.0, "outer bound fired, not the read expiry"
        finally:
            server.close()

    asyncio.run(run())
