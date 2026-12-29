"""Integration tests: a listener that accepts but never replies times out.

The routes' handling of TimeoutError and OSError is covered deterministically
elsewhere. This exercises the clients' own read expiry, which needs a real
socket: a fake transport cannot prove that wait_for actually fires.

The silent handler sleeps just long enough to outlast the patched timeout and
no longer, so server teardown does not stall the suite.
"""

import asyncio

import pytest

from hios.simulator import astm_client, client

pytestmark = pytest.mark.integration

_MLLP = "MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|TO-1|P|2.5.1\r"
_ASTM = "H|\\^&||TO-2|SYNTH_LIS|||||||P|1\rL|1|N\r"


async def _silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Accept the connection, then neither read nor reply."""
    await asyncio.sleep(1.0)


def test_mllp_client_read_expires(monkeypatch) -> None:
    monkeypatch.setattr(client, "READ_TIMEOUT_SECONDS", 0.2)

    async def run() -> None:
        server = await asyncio.start_server(_silent, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with pytest.raises(TimeoutError):
                await client.send_batch_async([_MLLP], "127.0.0.1", port)
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())


def test_astm_client_read_expires(monkeypatch) -> None:
    monkeypatch.setattr(astm_client, "READ_TIMEOUT_SECONDS", 0.2)

    async def run() -> None:
        server = await asyncio.start_server(_silent, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with pytest.raises(TimeoutError):
                await astm_client.send_astm_batch_async([_ASTM], "127.0.0.1", port)
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())
