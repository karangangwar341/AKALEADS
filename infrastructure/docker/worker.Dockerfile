FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/apps/api/src:/app

COPY pyproject.toml ./
RUN pip install --no-cache-dir uv \
    && uv pip install --system --no-cache ".[postgres,workers,ai,crawler,search]" \
    && playwright install --with-deps chromium

COPY apps/api ./apps/api
COPY ai ./ai
COPY integrations ./integrations
COPY workers ./workers

CMD ["celery", "-A", "workers.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=2"]
