"""CLI: `uv run python -m hios.simulator [--count N] [--seed S] [--send] [--out DIR]`.

Default prints a JSON summary only. --send delivers the batch over MLLP to the
listener; --out writes one .hl7 file per message plus a manifest.json (labelled
kinds), for the upload path and evidence transcripts.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
from collections import Counter
from pathlib import Path

from hios.config import Settings
from hios.ingest.mllp import CR, EB, unwrap_frame, wrap_frame
from hios.simulator.generator import generate_batch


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


def main() -> None:
    parser = argparse.ArgumentParser(prog="hios.simulator", description=__doc__)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--malformed-ratio", type=float, default=0.1)
    parser.add_argument("--send", action="store_true", help="deliver over MLLP")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None, help="write .hl7 files + manifest")
    args = parser.parse_args()

    batch = generate_batch(args.count, args.seed, args.malformed_ratio)
    kinds = Counter(m.kind for m in batch if m.kind != "normal")
    summary: dict[str, object] = {
        "generated": len(batch),
        "malformed": sum(kinds.values()),
        "kinds": dict(sorted(kinds.items())),
        "obx_total": sum(m.obx_count for m in batch),
        "seed": args.seed,
    }

    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        for m in batch:
            (args.out / f"{m.control_id}.hl7").write_bytes(m.payload.encode("ascii"))
        (args.out / "manifest.json").write_text(
            json.dumps(
                [
                    {"control_id": m.control_id, "kind": m.kind, "obx_count": m.obx_count}
                    for m in batch
                ],
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        summary["out"] = str(args.out)

    if args.send:
        settings = Settings()
        host = args.host if args.host is not None else settings.mllp_host
        port = args.port if args.port is not None else settings.mllp_port
        summary.update(asyncio.run(_send([m.payload for m in batch], host, port)))

    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
