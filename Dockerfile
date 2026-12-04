FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

# Copy src/ BEFORE uv sync so hatchling can read __init__.py for version.
# Copy README.md because hatchling requires it if declared in pyproject.toml.
COPY src/ ./src/
COPY pyproject.toml uv.lock README.md ./

RUN uv sync --frozen --no-dev

ENV PYTHONUNBUFFERED=1

CMD ["uv", "run", "python", "-m", "hios.ingest"]
