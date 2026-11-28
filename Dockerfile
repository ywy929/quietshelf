FROM python:3.12.16-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.21 /uv /usr/local/bin/uv

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra claude --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev --extra claude

RUN useradd --system --no-create-home quietshelf && mkdir /data /keys /camera-keys && chown quietshelf:quietshelf /data /keys /camera-keys
USER quietshelf

ENTRYPOINT ["quietshelf"]
