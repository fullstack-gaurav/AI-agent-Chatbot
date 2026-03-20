FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Keep the virtual environment outside /app. Docker Compose mounts source code
# at /app in development, and that mount must not hide installed dependencies.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv

# Copy dependency metadata first so this layer remains cached when source code
# changes.
COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-dev --no-install-project

COPY . ./

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH="/app" \
    PYTHONUNBUFFERED=1

EXPOSE 8081
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8081"]
