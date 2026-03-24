# syntax=docker/dockerfile:1
# Dockerfile for BirdNET Decoder Service
# Supports arm64 (Raspberry Pi) and amd64 architectures
# Requirements: 6.1, 6.2, 6.6

# ---------------------------------------------------------------------------
# Stage 1: Builder – install Python deps in a venv
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libsndfile1-dev \
    && rm -rf /var/lib/apt/lists/*

# Create a virtual-env so we can copy it cleanly into the runtime stage
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install the shared package first (changes less often → better layer cache)
COPY shared /tmp/shared
RUN pip install --no-cache-dir /tmp/shared

# Install decoder service dependencies
COPY services/decoder/pyproject.toml /tmp/decoder/pyproject.toml
COPY services/decoder/decoder /tmp/decoder/decoder
COPY services/decoder/README.md /tmp/decoder/README.md
RUN pip install --no-cache-dir /tmp/decoder

# Install tflite-runtime (lightweight alternative to full TensorFlow)
RUN pip install --no-cache-dir tflite-runtime

# ---------------------------------------------------------------------------
# Stage 2: Runtime – minimal image with only what we need
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

# Install only the runtime library for audio processing (no -dev headers)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

# Copy the pre-built virtual-env from the builder stage
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Create a non-root user for security
RUN groupadd --gid 1000 birdnet \
    && useradd --uid 1000 --gid birdnet --create-home birdnet

# Create directories for models, data/clips, and config
RUN mkdir -p /models /data/clips /config \
    && chown -R birdnet:birdnet /models /data /config

# Copy application code
COPY services/decoder/decoder /app/decoder
WORKDIR /app

# Switch to non-root user
USER birdnet

# Entrypoint: run the decoder main module
ENTRYPOINT ["python", "-m", "decoder.main"]
CMD ["--config", "/config/decoder-config.yaml"]
