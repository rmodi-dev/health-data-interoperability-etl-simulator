"""Run the web console: `uv run python -m hios.web` (uvicorn, loopback by default)."""

from __future__ import annotations

import uvicorn

from hios.config import Settings
from hios.web.app import create_app


def main() -> None:
    settings = Settings()
    uvicorn.run(create_app(), host=settings.api_host, port=settings.api_port)


if __name__ == "__main__":
    main()
