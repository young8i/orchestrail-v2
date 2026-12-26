FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=docker:28-cli /usr/local/bin/docker /usr/local/bin/
WORKDIR /app
COPY pyproject.toml uv.lock alembic.ini ./
COPY migrations migrations
COPY sandbox_demo sandbox_demo
COPY src src
COPY deploy/init.py deploy/start ./
ENV PATH=/app/.venv/bin:$PATH PLAYWRIGHT_BROWSERS_PATH=/opt/browsers PYTHONDONTWRITEBYTECODE=1
RUN uv sync --locked --no-dev && playwright install --with-deps chromium && chmod +x start && mkdir /lab /review && chown 10001 /lab /review
RUN useradd -m -u 10001 pilot
USER pilot
ENTRYPOINT ["/app/start"]
