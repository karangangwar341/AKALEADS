FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/apps/api/src:/app

COPY pyproject.toml ./
RUN pip install --no-cache-dir uv && uv pip install --system --no-cache ".[postgres,workers,ai,search]"

COPY apps/api ./apps/api
COPY ai ./ai
COPY integrations ./integrations
COPY workers ./workers

EXPOSE 8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
