# KiwiAsk API image. Built and pushed by .github/workflows/image.yml.
# Two stages: uv and build files stay in the builder; the final image holds
# only the virtual environment and runs as a non-root user.

# One tag for both stages: the venv's python symlink must resolve to the same
# interpreter in the final image.
ARG PYTHON_IMAGE=python:3.11-slim

FROM ghcr.io/astral-sh/uv:0.12.18 AS uv

FROM ${PYTHON_IMAGE} AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.11
WORKDIR /app

# Dependencies first so this layer is reused when only src/ changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Then the project itself, installed into the venv (not editable), so the
# final image does not need src/.
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM ${PYTHON_IMAGE}
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=builder --chown=app:app /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "kiwi_ask.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
