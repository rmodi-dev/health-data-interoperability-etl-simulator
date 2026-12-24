"""ASTM E1381 client: send record payloads to a listener and count ACK/NAK.

Two entry points, mirroring the MLLP client: `send_astm_batch_async` for callers
already on an event loop (async web routes), and `send_astm_batch` for sync
contexts (CLI, sync routes FastAPI runs in a worker thread). asyncio.run() must
never be called from a running loop.

The session is ENQ -> ACK, then one framed message -> ACK/NAK, repeated per
message, then EOT. A refused enquiry counts as a NAK for that message and the
batch continues: one bad message must not abandon the rest. That branch is
defensive — the HIOS listener always acknowledges an enquiry.

Known boundary, shared with the MLLP client: reads carry no timeout, so a silent
listener can hang the caller. Both clients will gain one together.
"""

from __future__ import annotations

import asyncio
import contextlib

from hios.ingest.astm import ACK, ENQ, EOT, wrap_frame


async def send_astm_batch_async(payloads: list[str], host: str, port: int) -> dict[str, int]:
    """Send payloads on the caller's event loop and count ACK/NAK replies."""
    reader, writer = await asyncio.open_connection(host, port)
    counts = {"ack": 0, "nak": 0}
    try:
        for payload in payloads:
            writer.write(ENQ)
            await writer.drain()
            if await reader.readexactly(1) != ACK:
                counts["nak"] += 1
                continue
            writer.write(wrap_frame(payload))
            await writer.drain()
            if await reader.readexactly(1) == ACK:
                counts["ack"] += 1
            else:
                counts["nak"] += 1
        writer.write(EOT)
        await writer.drain()
    finally:
        writer.close()
        # Teardown reset must not mask the real error.
        with contextlib.suppress(ConnectionResetError):
            await writer.wait_closed()
    return counts


def send_astm_batch(payloads: list[str], host: str, port: int) -> dict[str, int]:
    """Sync wrapper for CLI and sync routes. Never call from a running event loop."""
    return asyncio.run(send_astm_batch_async(payloads, host, port))
