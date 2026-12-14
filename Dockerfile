# The MCP server over HTTP. Build: docker build -t anac-rbacs .
#
# Two stages: the first has uv and installs the dependencies, the second copies only the
# resulting virtual environment, so uv, its cache and the source tree stay out of the image.

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build

# Compile .py files now, not on the server's first start; copy files out of uv's cache
# instead of linking them, since the cache is not part of the image.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app

# Dependencies first, from the lock file alone: this layer is rebuilt only when the
# dependencies change, not on every code change.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

# Then the project itself, installed as a regular package (--no-editable), so the final
# stage needs the virtual environment only.
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable


FROM python:3.12-slim-bookworm

# Run as an unprivileged user: a flaw in the server would not hand over root.
RUN useradd --system --no-create-home app
COPY --from=build --chown=app:app /app/.venv /app/.venv
USER app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    ANAC_HOST=0.0.0.0 \
    ANAC_PORT=8000

EXPOSE 8000
# ANAC_DATABASE_URL, VOYAGE_API_KEY and ANAC_API_TOKEN come from the host's environment.
CMD ["python", "-m", "anac_rbacs.server", "--transport", "http"]
