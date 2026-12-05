"""MLLP client: send payloads to a listener and count ACK classes."""

from __future__ import annotations

import asyncio
import contextlib

from hios.ingest.mllp import CR, EB, unwrap_frame, wrap_frame


async def _send(payloads: list[str], host: str, port: int) -> dict[str, int]:
    reader, writer = await asyncio.open_connection(host, port)
    counts = {"aa": 0, "ae": 0}
    try:
        for payload in payloads:
            writer.write(wrap_frame(payload.encode("ascii")))
            await writer.drain()
            ack = unwrap_frame(await reader.readuntil(EB + CR))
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
    return asyncio.run(_send(payloads, host, port))
