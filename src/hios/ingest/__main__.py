"""MLLP listener entry point for `python -m hios.ingest`."""

from __future__ import annotations

import asyncio
import logging

from hios.config import Settings
from hios.db.session import build_engine, build_session_factory
from hios.ingest.server import serve


async def _main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = Settings()
    factory = build_session_factory(build_engine(settings))
    server = await serve(factory, host=settings.mllp_host, port=settings.mllp_port)
    async with server:
        await server.serve_forever()


def main() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    main()
