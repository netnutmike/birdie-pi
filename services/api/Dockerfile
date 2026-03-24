# syntax=docker/dockerfile:1
# Dockerfile for BirdNET API Backend
# Supports arm64 (Raspberry Pi) and amd64 architectures
# Requirements: 6.1, 6.2, 6.6

# ---------------------------------------------------------------------------
# Stage 1: Builder – install Python deps in a venv
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Create a virtual-env so we can copy it cleanly into the runtime stage
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install the shared package first (changes less often → better layer cache)
COPY shared /tmp/shared
RUN pip install --no-cache-dir /tmp/shared

# Install API service dependencies
COPY services/api/pyproject.toml /tmp/api/pyproject.toml
COPY services/api/api /tmp/api/api
COPY services/api/README.md /tmp/api/README.md
RUN pip install --no-cache-dir /tmp/api

# ---------------------------------------------------------------------------
# Stage 2: Runtime – minimal image with only what we need
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

# Install only the runtime library for PostgreSQL (no -dev headers)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copy the pre-built virtual-env from the builder stage
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Create a non-root user for security
RUN groupadd --gid 1000 birdnet \
    && useradd --uid 1000 --gid birdnet --create-home birdnet

# Create directories for data (SQLite DB, audio clips) and config
RUN mkdir -p /data/clips /data/spectrograms /config \
    && chown -R birdnet:birdnet /data /config

# Copy application code and Alembic migrations
COPY services/api/api /app/api
COPY services/api/alembic /app/alembic
COPY services/api/alembic.ini /app/alembic.ini
WORKDIR /app

# Switch to non-root user
USER birdnet

# API port
EXPOSE 8000

# Entrypoint: run database migrations then start uvicorn
ENTRYPOINT ["sh", "-c", "alembic upgrade head && uvicorn api.app:app --host 0.0.0.0 --port 8000"]
