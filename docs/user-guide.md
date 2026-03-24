# BirdNET Modular System — User Guide

This guide covers everything you need to install, configure, and use the BirdNET Modular System for automated bird detection.

---

## Table of Contents

1. [System Requirements](#system-requirements)
2. [Installation](#installation)
   - [Docker Compose (Recommended)](#docker-compose-recommended)
   - [Raspberry Pi Automated Install](#raspberry-pi-automated-install)
   - [Kubernetes](#kubernetes)
3. [Configuration](#configuration)
   - [Environment Variables (.env)](#environment-variables-env)
   - [Service YAML Configs](#service-yaml-configs)
   - [MQTT Broker Setup](#mqtt-broker-setup)
4. [Using the Web Dashboard](#using-the-web-dashboard)
   - [Dashboard Overview](#dashboard-overview)
   - [Browsing Detections](#browsing-detections)
   - [Live Audio Streams](#live-audio-streams)
   - [Analytics and Charts](#analytics-and-charts)
   - [System Status Monitoring](#system-status-monitoring)
   - [Settings and Preferences](#settings-and-preferences)
5. [Notifications Setup](#notifications-setup)
6. [BirdWeather Integration](#birdweather-integration)
7. [Troubleshooting](#troubleshooting)
   - [Common Issues and Solutions](#common-issues-and-solutions)
   - [Checking Logs](#checking-logs)
   - [Service Health Checks](#service-health-checks)
   - [Audio Device Issues on Raspberry Pi](#audio-device-issues-on-raspberry-pi)
8. [Uninstalling](#uninstalling)

---

## System Requirements

### Hardware

| Component | Minimum | Recommended |
|-----------|---------|-------------|
| CPU | 2 cores (ARMv7 / x86_64) | 4 cores (ARM64 / x86_64) |
| RAM | 2 GB | 4 GB+ |
| Storage | 16 GB | 64 GB+ (audio clips accumulate over time) |
| Microphone | Any USB microphone | Dedicated outdoor USB microphone |

### Supported Platforms

- Raspberry Pi 3B+ / 4 / 5 (Raspberry Pi OS, 64-bit recommended)
- Any Linux server (Ubuntu 20.04+, Debian 11+)
- macOS and Windows via Docker Desktop (for development / testing)

### Software Prerequisites

- **Docker** 20.10+ and **Docker Compose** v2 (plugin)
- For Kubernetes deployments: `kubectl` and access to a cluster

> The automated install script handles Docker installation on Raspberry Pi and Linux.

---

## Installation

### Docker Compose (Recommended)

This is the simplest way to run the full system on a single machine.

#### 1. Clone the repository

```bash
git clone <repository-url>
cd modular-birdnet
```

#### 2. Create your environment file

```bash
cp config/.env.example .env
```

Open `.env` in a text editor and set at minimum:

- `POSTGRES_PASSWORD` — a strong database password
- `JWT_SECRET` — a random string for signing auth tokens

Generate secure values with:

```bash
openssl rand -base64 24   # for POSTGRES_PASSWORD
openssl rand -hex 32      # for JWT_SECRET
```

#### 3. Start all services

```bash
docker compose up -d
```

This starts PostgreSQL, Redis, Mosquitto (MQTT), the API backend, decoder, listener, and web frontend.

#### 4. Open the dashboard

Navigate to `http://<your-ip>` (port 80 by default) in your browser.

API documentation (Swagger UI) is available at `http://<your-ip>/api/docs`.

---

### Raspberry Pi Automated Install

For Raspberry Pi and other Linux systems, the install script handles everything:

```bash
bash scripts/install.sh
```

The script will:

1. Verify you are running Linux and detect your architecture (ARM / x86_64)
2. Install Docker and Docker Compose if not already present
3. Add your user to the `docker` group
4. Prompt you for configuration values (database password, listener ID, sample rate, etc.)
5. Generate the `.env` file and copy example config files
6. Pull Docker images and build any local services
7. Start all containers

After installation, the script prints the URL for the web dashboard and useful management commands.

> You may need to log out and back in after the first run for Docker group permissions to take effect.

---

### Kubernetes

For distributed or high-availability deployments, Kubernetes manifests are provided in `deploy/k8s/`.

#### 1. Create the namespace

```bash
kubectl apply -f deploy/k8s/namespace.yaml
```

#### 2. Configure secrets

Edit `deploy/k8s/secrets.yaml` with base64-encoded values for your passwords and API keys:

```bash
echo -n "your-password" | base64
```

Apply the secrets:

```bash
kubectl apply -f deploy/k8s/secrets.yaml
```

#### 3. Apply the ConfigMap

Review and edit `deploy/k8s/configmap.yaml` for your environment, then apply:

```bash
kubectl apply -f deploy/k8s/configmap.yaml
```

#### 4. Deploy infrastructure and services

Apply the manifests in order:

```bash
kubectl apply -f deploy/k8s/postgres.yaml
kubectl apply -f deploy/k8s/redis.yaml
kubectl apply -f deploy/k8s/mosquitto.yaml
kubectl apply -f deploy/k8s/api.yaml
kubectl apply -f deploy/k8s/decoder.yaml
kubectl apply -f deploy/k8s/listener.yaml
kubectl apply -f deploy/k8s/web.yaml
```

#### 5. Verify the deployment

```bash
kubectl get pods -n birdnet
kubectl get services -n birdnet
```

All pods should reach `Running` status. The web service exposes the dashboard.

---

## Configuration

### Environment Variables (.env)

The `.env` file in the project root controls all services via Docker Compose. Key variables:

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `POSTGRES_PASSWORD` | Yes | — | PostgreSQL database password |
| `JWT_SECRET` | Yes | — | Secret for signing JWT auth tokens |
| `POSTGRES_DB` | No | `birdnet` | Database name |
| `POSTGRES_USER` | No | `birdnet` | Database user |
| `REDIS_PASSWORD` | No | *(empty)* | Redis password (empty disables auth) |
| `LISTENER_ID` | No | `listener-01` | Unique ID for this listener |
| `LISTENER_LOCATION` | No | `backyard` | Human-readable location name |
| `SAMPLE_RATE` | No | `48000` | Audio sample rate in Hz |
| `CHANNELS` | No | `1` | Audio channels (1 = mono) |
| `CHUNK_DURATION` | No | `3` | Audio segment duration in seconds |
| `CONFIDENCE_THRESHOLD` | No | `0.7` | Minimum detection confidence (0.0–1.0) |
| `DECODER_MAX_WORKERS` | No | `2` | Parallel decoder worker threads |
| `WEB_PORT` | No | `80` | Port for the web dashboard |
| `CORS_ORIGINS` | No | `http://localhost` | Allowed CORS origins |
| `BIRDWEATHER_API_KEY` | No | *(empty)* | BirdWeather API key |
| `BIRDWEATHER_STATION_ID` | No | *(empty)* | BirdWeather station ID |
| `EBIRD_API_KEY` | No | *(empty)* | eBird API key for species images |

### Service YAML Configs

Each service can be fine-tuned with a YAML configuration file in the `config/` directory. Copy the example files and remove the `.example` suffix:

```bash
cp config/listener-config.example.yaml config/listener-config.yaml
cp config/decoder-config.example.yaml  config/decoder-config.yaml
cp config/api-config.example.yaml      config/api-config.yaml
```

All YAML configs support environment variable substitution using `${VAR_NAME}` syntax, so you can reference secrets from `.env` without hardcoding them.

#### Listener config highlights (`listener-config.yaml`)

```yaml
listener:
  id: "listener-01"
  location: "backyard-north"
  audio:
    device_index: 0        # Audio input device (0 = system default)
    sample_rate: 48000     # Hz — 48000 recommended for BirdNET
    channels: 1            # 1 = mono (recommended)
    chunk_duration_seconds: 3
    format: "int16"

message_queue:
  type: "redis"            # "redis" or "mqtt"
  host: "localhost"
  port: 6379

streaming:
  enabled: true
  port: 8001
  format: "opus"
```

#### Decoder config highlights (`decoder-config.yaml`)

```yaml
decoder:
  detection:
    confidence_threshold: 0.7
    species_list_path: "/config/species_list.txt"  # optional filter

  storage:
    clips_path: "/data/clips"
    clip_padding_seconds: 2.0
    clip_format: "wav"       # wav, mp3, or flac

  processing:
    max_workers: 2
```

#### API config highlights (`api-config.yaml`)

```yaml
api:
  host: "0.0.0.0"
  port: 8000

database:
  type: "postgresql"       # or "sqlite"

integrations:
  birdweather:
    enabled: true
    api_key: "${BIRDWEATHER_API_KEY}"
    station_id: "${BIRDWEATHER_STATION_ID}"

  notifications:
    apprise_urls:
      - "discord://webhook_id/webhook_token"
      - "mailto://user:pass@gmail.com"

notifications:
  rules:
    - species: ["AMRO", "NOCA"]
      min_confidence: 0.8
      cooldown_minutes: 30
```

### MQTT Broker Setup

The system includes an Eclipse Mosquitto MQTT broker. Its configuration lives at `config/mosquitto.conf`. The default setup works out of the box for local deployments.

To enable authentication, add a password file:

```
# config/mosquitto.conf
listener 1883
allow_anonymous false
password_file /mosquitto/config/passwd
```

Generate the password file with:

```bash
docker exec -it <mosquitto-container> mosquitto_passwd -c /mosquitto/config/passwd <username>
```

Then set `MQTT_USERNAME` and `MQTT_PASSWORD` in your listener and decoder YAML configs.

---

## Using the Web Dashboard

The web dashboard is a React-based single-page application accessible at `http://<your-ip>:<WEB_PORT>` (default port 80). It requires authentication — log in with the credentials created during setup.

### Dashboard Overview

The main dashboard shows:

- **Recent Detections Feed** — A live-updating list of the latest bird detections across all listeners. Each entry shows the species name, confidence score, timestamp, and listener location. New detections appear automatically via WebSocket.
- **Active Listeners** — Status cards for each registered listener showing whether it is online, its location, and last heartbeat time.
- **Today's Statistics** — Summary cards with total detections today, number of unique species, and most-detected species.
- **Quick Filters** — Filter the feed by listener, species, or time range without leaving the dashboard.

### Browsing Detections

The Detections page provides a searchable, filterable table of all recorded detections:

- **Filters** — Narrow results by species name, listener, date range, and minimum confidence.
- **Audio Playback** — Each row includes an inline audio player to listen to the detection clip.
- **Species Images** — Thumbnail images of the detected species appear alongside each entry.
- **Pagination** — Results are paginated for performance.
- **CSV Export** — Download filtered results as a CSV file for external analysis.

Click any detection to open the **Detection Detail** view, which shows:

- Full species information and multiple images
- Audio player with waveform visualization
- Spectrogram of the audio clip with the detection time range highlighted
- Complete metadata (timestamp, confidence, listener, coordinates)
- Download and share options for the audio clip

### Live Audio Streams

The Live Streams page displays a grid of audio streams from all active listeners:

- Each listener card shows the listener name, location, and a real-time audio player.
- Volume controls let you adjust playback per stream.
- Offline listeners are clearly marked as unavailable.
- Audio is streamed using the Opus codec for low-latency, low-bandwidth playback.

### Analytics and Charts

The Analytics page provides interactive visualizations:

- **Species Diversity** — Pie and bar charts showing the distribution of detected species.
- **Detection Timeline** — Line chart of detection counts over time (hourly, daily, or monthly).
- **Activity Heatmap** — Heatmap showing detection frequency by time of day and day of week.
- **Listener Comparison** — Side-by-side charts comparing detection counts across listeners.
- **Interactive Filtering** — Click chart elements to filter data. Select custom date ranges.

### System Status Monitoring

The System Status page gives an operational overview:

- **Service Health** — Green/yellow/red indicators for each service (API, decoder, listener, database, message queue).
- **Listener Map** — Listener locations displayed on an interactive map.
- **Queue Metrics** — Current message queue depth and processing rate.
- **Disk Usage** — Storage consumption for audio clips, spectrograms, and the database.
- **Uptime** — How long each service has been running.

### Settings and Preferences

The Settings page lets you customize the system:

- **Theme** — Toggle between light and dark mode.
- **Language** — Select your preferred UI language (English by default; community translations supported).
- **Notification Preferences** — Enable/disable browser notifications for new detections.
- **Notification Rules** (admin) — Configure which species and confidence levels trigger notifications.
- **Species Lists** (admin) — Manage custom species filter lists for the decoder.
- **System Configuration** (admin) — Adjust system-wide settings like retention policies and integration credentials.

---

## Notifications Setup

BirdNET uses [Apprise](https://github.com/caronc/apprise) for multi-platform notifications. Supported channels include email, Discord, Slack, Pushover, Telegram, SMS, and many more.

### Configuring notification URLs

Add Apprise URLs to your API config (`config/api-config.yaml`):

```yaml
integrations:
  notifications:
    apprise_urls:
      - "discord://webhook_id/webhook_token"
      - "slack://token_a/token_b/token_c/#channel"
      - "pover://user_key@api_token"
      - "mailto://user:password@gmail.com"
      - "tgram://bot_token/chat_id"
```

See the [Apprise wiki](https://github.com/caronc/apprise/wiki) for the full list of supported services and URL formats.

### Configuring notification rules

Rules determine which detections trigger notifications:

```yaml
notifications:
  rules:
    - species: ["AMRO", "NOCA", "BLJA"]   # Species codes
      min_confidence: 0.8                   # Minimum confidence
      cooldown_minutes: 30                  # Prevent spam per species
    - species: ["BALD"]                     # Bald Eagle
      min_confidence: 0.6
      cooldown_minutes: 60
```

- **species** — List of BirdNET species codes to watch for.
- **min_confidence** — Only notify when confidence is at or above this value.
- **cooldown_minutes** — After sending a notification for a species, suppress further notifications for that species for this many minutes.

Notifications can also be enabled or disabled per listener from the Settings page.

---

## BirdWeather Integration

[BirdWeather](https://www.birdweather.com/) is a citizen science platform for sharing bird detections. To enable integration:

1. Create an account at [birdweather.com](https://www.birdweather.com/) and register a station.
2. Copy your **API key** and **station ID**.
3. Set them in your `.env` file:

```
BIRDWEATHER_API_KEY=your-api-key-here
BIRDWEATHER_STATION_ID=your-station-id
```

Or in `config/api-config.yaml`:

```yaml
integrations:
  birdweather:
    enabled: true
    api_key: "${BIRDWEATHER_API_KEY}"
    station_id: "${BIRDWEATHER_STATION_ID}"
```

Once enabled, detections are automatically uploaded to BirdWeather with location, timestamp, and confidence metadata. Failed uploads are retried with exponential backoff, and rate limits are respected automatically.

---

## Troubleshooting

### Common Issues and Solutions

#### Services fail to start

- Verify `POSTGRES_PASSWORD` and `JWT_SECRET` are set in `.env`. Docker Compose will refuse to start without them.
- Run `docker compose config` to validate your compose file and variable substitution.

#### Web dashboard shows "connection refused"

- Confirm the `web` container is running: `docker compose ps`
- Check that `WEB_PORT` in `.env` matches the port you are accessing.
- If running behind a firewall, ensure the port is open.

#### No detections appearing

- Check that the listener is registered: visit the System Status page or call `GET /api/v1/listeners`.
- Verify the message queue is healthy: `docker compose logs redis` or `docker compose logs mosquitto`.
- Check the decoder logs for processing errors: `docker compose logs decoder`.
- Ensure `CONFIDENCE_THRESHOLD` is not set too high (try `0.5` for testing).

#### Database connection errors

- Ensure the `postgres` container is healthy: `docker compose ps`
- Verify credentials match between `.env` and the running container.
- Check PostgreSQL logs: `docker compose logs postgres`

#### BirdWeather uploads failing

- Confirm your API key and station ID are correct.
- Check API logs for error details: `docker compose logs api | grep -i birdweather`
- The system retries failed uploads automatically with exponential backoff.

### Checking Logs

View logs for all services:

```bash
docker compose logs -f
```

View logs for a specific service:

```bash
docker compose logs -f api
docker compose logs -f decoder
docker compose logs -f listener
docker compose logs -f web
docker compose logs -f postgres
docker compose logs -f redis
docker compose logs -f mosquitto
```

Filter logs by time:

```bash
docker compose logs --since 1h api
docker compose logs --since "2024-01-15T10:00:00" decoder
```

### Service Health Checks

Each service exposes a health check endpoint. Docker Compose monitors these automatically, but you can also check manually:

| Service | Health Check |
|---------|-------------|
| API | `curl http://localhost:8000/api/v1/system/health` |
| Listener | `curl http://localhost:8001/health` |
| PostgreSQL | `docker compose exec postgres pg_isready` |
| Redis | `docker compose exec redis redis-cli ping` |
| Mosquitto | `docker compose exec mosquitto mosquitto_sub -t '$SYS/#' -C 1 -W 3` |

Check overall container status:

```bash
docker compose ps
```

Healthy containers show `(healthy)` in the status column. If a container is `(unhealthy)` or restarting, check its logs.

### Audio Device Issues on Raspberry Pi

#### Microphone not detected

1. List available audio devices:

```bash
arecord -l
```

2. If your USB microphone does not appear, try a different USB port or check `dmesg` for errors:

```bash
dmesg | tail -20
```

3. Ensure the `snd` device is passed to the container. The `docker-compose.yml` maps `/dev/snd:/dev/snd` by default.

#### Wrong audio device selected

Set `device_index` in `config/listener-config.yaml` to match your microphone. Use `arecord -l` to find the correct card/device number, then set the index accordingly (typically `0` for the default device).

#### Permission denied on audio device

Add your user to the `audio` group:

```bash
sudo usermod -aG audio $USER
```

Then log out and back in. If running inside Docker, the container needs access to `/dev/snd` (already configured in the default compose file).

#### Poor audio quality or no detections

- Use a sample rate of 48000 Hz — this is what BirdNET expects.
- Use mono (1 channel) to reduce bandwidth without affecting detection quality.
- Position the microphone outdoors or near an open window, away from noise sources.
- Check that the microphone gain is not too low or too high. Adjust via `alsamixer`:

```bash
alsamixer
```

---

## Uninstalling

To remove the BirdNET system, use the provided uninstall script:

```bash
bash scripts/uninstall.sh
```

The script will:

1. Stop all running containers and remove them.
2. Optionally remove data volumes (database, audio clips, etc.) — this is destructive and cannot be undone.
3. Optionally remove Docker images to free disk space.
4. Optionally remove generated configuration files (`.env`, YAML configs).

Docker and Docker Compose themselves are not removed.

To reinstall later, run `bash scripts/install.sh` again.
