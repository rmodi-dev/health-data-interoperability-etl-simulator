FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

# Copy src/ BEFORE uv sync so hatchling can read __init__.py for version.
# Copy README.md because hatchling requires it if declared in pyproject.toml.
COPY src/ ./src/
COPY pyproject.toml uv.lock README.md ./

RUN uv sync --frozen --no-dev

ENV PYTHONUNBUFFERED=1

# --no-sync: the image already installed the locked runtime env at build time;
# plain `uv run` would re-sync (including dev groups) on every container start.
CMD ["uv", "run", "--no-sync", "python", "-m", "hios.ingest"]
