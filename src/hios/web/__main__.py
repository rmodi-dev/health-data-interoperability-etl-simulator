"""Run the web console: `uv run python -m hios.web` (uvicorn, loopback by default).

Uvicorn's stock formatters carry no timestamp, which makes an access log useless
for correlating a request with a listener or pipeline event. The config below
adds asctime to both formatters and keeps every access field intact.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from hios.config import Settings
from hios.web.app import create_app

_DATEFMT = "%Y-%m-%dT%H:%M:%S%z"


def log_config() -> dict[str, Any]:
    """Uvicorn's own config, with timestamps added. A copy, never the global."""
    config = deepcopy(LOGGING_CONFIG)
    config["formatters"]["default"]["fmt"] = "%(asctime)s %(levelprefix)s %(message)s"
    config["formatters"]["default"]["datefmt"] = _DATEFMT
    config["formatters"]["access"]["fmt"] = (
        '%(asctime)s %(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s'
    )
    config["formatters"]["access"]["datefmt"] = _DATEFMT
    return config


def main() -> None:
    settings = Settings()
    uvicorn.run(
        create_app(),
        host=settings.api_host,
        port=settings.api_port,
        log_config=log_config(),
    )


if __name__ == "__main__":
    main()
