"""MLLP client: send payloads to a listener and count ACK classes.

Two entry points: `send_batch_async` for callers already on an event loop
(async web routes), and `send_batch` for sync contexts (CLI, sync routes that
FastAPI runs in a worker thread). asyncio.run() must never be called from a
running loop, so async callers must use the coroutine directly.
"""

from __future__ import annotations

import asyncio
import contextlib

from hios.ingest.mllp import CR, EB, unwrap_frame, wrap_frame

# A listener that accepts but never replies must not hang the caller.
READ_TIMEOUT_SECONDS = 10.0


async def send_batch_async(payloads: list[str], host: str, port: int) -> dict[str, int]:
    """Send payloads on the caller's event loop and count ACK classes."""
    reader, writer = await asyncio.open_connection(host, port)
    counts = {"aa": 0, "ae": 0}
    try:
        for payload in payloads:
            writer.write(wrap_frame(payload.encode("ascii")))
            await writer.drain()
            ack = unwrap_frame(
                await asyncio.wait_for(reader.readuntil(EB + CR), READ_TIMEOUT_SECONDS)
            )
            if b"MSA|AA|" in ack:
                counts["aa"] += 1
            else:
                counts["ae"] += 1
    finally:
        writer.close()
        # Teardown reset must not mask the real error.
        with contextlib.suppress(ConnectionResetError):
            await writer.wait_closed()
    return counts


def send_batch(payloads: list[str], host: str, port: int) -> dict[str, int]:
    """Sync wrapper for CLI and sync routes. Never call from a running event loop."""
    return asyncio.run(send_batch_async(payloads, host, port))
