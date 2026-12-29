# Reproducible pipeline image: `docker build -t route-radar .` then
#   docker run --rm -v "$PWD/data:/app/data" -v "$PWD/site/data:/app/site/data" route-radar all
# Data is mounted, not baked in: the image holds code and a locked environment only.
FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends nodejs unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN uv sync --frozen --no-dev
ENTRYPOINT ["/app/.venv/bin/route-radar"]
CMD ["--help"]
