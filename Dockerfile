FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    DEMO_MODE=true

WORKDIR /app

# Install backend dependencies first for layer caching
COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend /app/backend
COPY shared /app/shared
COPY config /app/config
COPY scripts /app/scripts

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir /app/backend \
    && chmod +x /app/scripts/start_backend.sh /app/scripts/reset.sh \
    && mkdir -p /app/data

EXPOSE 8000

CMD ["/app/scripts/start_backend.sh"]
