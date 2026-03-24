# syntax=docker/dockerfile:1
# Dockerfile for BirdNET Web Frontend
# Multi-stage build: Node build + nginx serving
# Supports runtime environment variable injection
# Requirements: 6.1, 6.2, 6.6

# ---------------------------------------------------------------------------
# Stage 1: Build – install deps and build the React app
# ---------------------------------------------------------------------------
FROM node:20-slim AS builder

WORKDIR /app

# Install dependencies first (better layer caching)
COPY package.json package-lock.json* ./
RUN npm ci --ignore-scripts

# Copy source and build
COPY . .
RUN npm run build

# ---------------------------------------------------------------------------
# Stage 2: Runtime – serve with nginx
# ---------------------------------------------------------------------------
FROM nginx:alpine AS runtime

# Remove default nginx config and static files
RUN rm -rf /etc/nginx/conf.d/default.conf /usr/share/nginx/html/*

# Copy custom nginx config
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy built app from builder stage
COPY --from=builder /app/dist /usr/share/nginx/html

# Create entrypoint script for runtime environment variable injection.
# At container start this replaces __BIRDNET_ENV_*__ placeholders in the
# built JS/HTML with actual environment variable values, allowing the same
# image to be configured per-deployment without rebuilding.
RUN cat <<'SCRIPT' > /docker-entrypoint.d/40-inject-env.sh
#!/bin/sh
set -e

ENV_JS=/usr/share/nginx/html/env-config.js

# Generate a runtime env-config.js that the app can import
cat > "$ENV_JS" <<EOF
window.__BIRDNET_ENV__ = {
  API_BASE_URL: "${API_BASE_URL:-}",
  WS_BASE_URL: "${WS_BASE_URL:-}",
};
EOF

# Also replace any __BIRDNET_ENV_*__ placeholders baked into the JS bundle
for f in /usr/share/nginx/html/assets/*.js; do
  [ -f "$f" ] || continue
  sed -i "s|__BIRDNET_ENV_API_BASE_URL__|${API_BASE_URL:-}|g" "$f"
  sed -i "s|__BIRDNET_ENV_WS_BASE_URL__|${WS_BASE_URL:-}|g" "$f"
done

SCRIPT
RUN chmod +x /docker-entrypoint.d/40-inject-env.sh

EXPOSE 80

# nginx:alpine image already has an ENTRYPOINT that sources /docker-entrypoint.d/*
CMD ["nginx", "-g", "daemon off;"]
