# syntax=docker/dockerfile:1
# Dockerfile for BirdNET Listener Service
# Supports arm64 (Raspberry Pi) and amd64 architectures
# Requirements: 6.1, 6.2, 6.6

# ---------------------------------------------------------------------------
# Stage 1: Builder – install Python deps in a venv
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libasound2-dev \
        portaudio19-dev \
    && rm -rf /var/lib/apt/lists/*

# Create a virtual-env so we can copy it cleanly into the runtime stage
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install the shared package first (changes less often → better layer cache)
COPY shared /tmp/shared
RUN pip install --no-cache-dir /tmp/shared

# Install listener service dependencies
COPY services/listener/pyproject.toml /tmp/listener/pyproject.toml
COPY services/listener/listener /tmp/listener/listener
COPY services/listener/README.md /tmp/listener/README.md
RUN pip install --no-cache-dir /tmp/listener

# ---------------------------------------------------------------------------
# Stage 2: Runtime – minimal image with only what we need
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

# Install only the runtime libraries for ALSA / PortAudio (no -dev headers)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libasound2 \
        libportaudio2 \
        libportaudiocpp0 \
    && rm -rf /var/lib/apt/lists/*

# Copy the pre-built virtual-env from the builder stage
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Create a non-root user for security
RUN groupadd --gid 1000 birdnet \
    && useradd --uid 1000 --gid birdnet --create-home birdnet

# Create directories for data and config
RUN mkdir -p /data/buffer /config && chown -R birdnet:birdnet /data /config

# Copy application code
COPY services/listener/listener /app/listener
WORKDIR /app

# Switch to non-root user
USER birdnet

# Default streaming port
EXPOSE 8001

# Entrypoint: run the listener main module
ENTRYPOINT ["python", "-m", "listener.main"]
CMD ["--config", "/config/listener-config.yaml"]
