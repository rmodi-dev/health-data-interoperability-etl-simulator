FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

ENV PYTHONUNBUFFERED=1 \
    UV_CACHE_DIR=/root/.cache/uv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy

# Dependencies live in their own cached layer. Only the manifests are copied
# here, so editing source code does NOT invalidate this layer or re-download
# any wheel. The BuildKit cache mount persists downloaded wheels across builds,
# so even a lock change fetches only new/changed packages.
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Now copy the source and install the project itself. hatchling reads
# src/hios/__init__.py for the dynamic version; dependencies are already present,
# so this step downloads nothing.
COPY src/ ./src/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# --no-sync: the image already installed the locked runtime env at build time;
# plain `uv run` would re-sync (including dev groups) on every container start.
CMD ["uv", "run", "--no-sync", "python", "-m", "hios.ingest"]
