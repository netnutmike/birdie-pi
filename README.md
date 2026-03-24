# Modular BirdNET System

![Build Status](https://github.com/<owner>/<repo>/actions/workflows/test.yml/badge.svg)
![Docker Build](https://github.com/<owner>/<repo>/actions/workflows/docker.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

A distributed, microservices-based bird detection platform built on [BirdNET](https://birdnet.cornell.edu/) AI. Deploy multiple audio listeners across different locations, centralize species identification processing, and explore detections through a modern web interface — all running on Raspberry Pis and standard hardware.

## Key Features

- **Distributed Audio Capture** — Run multiple listeners on Raspberry Pis across your property
- **BirdNET AI Detection** — Identify 6,000+ bird species using the BirdNET machine learning model
- **Real-time Notifications** — Get alerts via email, Discord, Slack, Pushover, and more (via Apprise)
- **Modern Web Dashboard** — Browse detections, spectrograms, analytics, and live audio streams
- **BirdWeather Integration** — Contribute detections to the BirdWeather citizen science platform
- **Bird Species Images** — View species photos sourced from eBird / Macaulay Library
- **Flexible Deployment** — Single-host Docker Compose or distributed Kubernetes
- **Multi-Architecture** — Docker images for both arm64 (Raspberry Pi) and amd64

## Architecture

```mermaid
graph LR
    subgraph Edge["Edge Devices"]
        L1[Listener 1]
        L2[Listener N]
    end

    subgraph MQ["Message Queue"]
        Q[Redis / MQTT]
    end

    subgraph Processing["Processing"]
        D[Decoder Service]
    end

    subgraph Backend["Application"]
        API[API Backend]
        DB[(PostgreSQL / SQLite)]
    end

    subgraph Frontend["Presentation"]
        WEB[Web Frontend]
    end

    L1 -->|Audio Segments| Q
    L2 -->|Audio Segments| Q
    Q -->|Consume| D
    D -->|Detections| API
    API <--> DB
    WEB <-->|HTTP / WebSocket| API
```

Each service runs in its own container and communicates asynchronously through the message queue. Listeners capture audio on edge devices, the decoder identifies species with BirdNET, the API stores results and handles integrations, and the web frontend provides visualization.

## Quick Start

### Prerequisites

- [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/)

### 1. Clone and configure

```bash
git clone <repository-url>
cd modular-birdnet
cp config/.env.example .env
```

Edit `.env` with your settings (database credentials, API keys, etc.).

### 2. Start all services

```bash
docker-compose up -d
```

### 3. Open the dashboard

Visit [http://localhost:3000](http://localhost:3000) in your browser.

> For Raspberry Pi and detailed installation instructions, see [SETUP.md](SETUP.md) and the [Deployment Guide](docs/deployment-guide.md).

### Automated Install (Raspberry Pi)

```bash
bash scripts/install.sh
```

The install script checks dependencies, prompts for configuration, and starts all services. See [SETUP.md](SETUP.md) for full details.

## Configuration

Example configuration files live in [`config/`](config/):

| File | Service |
|------|---------|
| `listener-config.example.yaml` | Audio capture settings (sample rate, device, segment duration) |
| `decoder-config.example.yaml` | BirdNET model parameters (confidence threshold, species list) |
| `api-config.example.yaml` | Database, auth, CORS, integrations |
| `.env.example` | Environment variables for Docker Compose |
| `mosquitto.conf` | MQTT broker configuration |

Copy the examples, remove the `.example` suffix, and adjust values for your environment. All YAML configs support `${ENV_VAR}` substitution for secrets.

## Development Setup

### Prerequisites

- Python 3.11+
- [Poetry](https://python-poetry.org/docs/#installation)
- Node.js 18+ (for the web frontend)
- Docker and Docker Compose (for infrastructure services)

### Install dependencies

```bash
make install
```

### Start development infrastructure

```bash
docker-compose -f docker-compose.dev.yml up -d
```

This starts Redis, PostgreSQL, and the MQTT broker for local development.

### Run tests

```bash
make test
```

### Other useful commands

```bash
make format    # Format code (black + isort)
make lint      # Lint with ruff
make clean     # Remove build artifacts
make help      # Show all available commands
```

See [SETUP.md](SETUP.md) for the full development environment walkthrough.

## Project Structure

```
├── services/
│   ├── listener/       # Audio capture service (Python)
│   ├── decoder/        # BirdNET processing service (Python)
│   ├── api/            # REST API backend (Python / FastAPI)
│   └── web/            # Web frontend (React / TypeScript)
├── shared/             # Shared Python package (models, config, MQ)
├── config/             # Example configuration files
├── deploy/
│   └── k8s/            # Kubernetes manifests
├── docs/               # Documentation
├── scripts/            # Install / uninstall scripts
├── docker-compose.yml      # Production compose
├── docker-compose.dev.yml  # Development compose
└── Makefile
```

## Documentation

| Guide | Description |
|-------|-------------|
| [User Guide](docs/user-guide.md) | Installation, configuration, and daily usage |
| [Developer Guide](docs/developer-guide.md) | Architecture deep-dive, local dev setup, testing |
| [API Documentation](docs/api-documentation.md) | REST endpoints, WebSocket, authentication |
| [Deployment Guide](docs/deployment-guide.md) | Docker Compose, Kubernetes, Raspberry Pi |
| [SETUP.md](SETUP.md) | Quick project setup reference |

Interactive API docs (Swagger UI) are available at `/docs` when the API service is running.

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on submitting issues and pull requests.

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- [BirdNET](https://birdnet.cornell.edu/) AI model by the K. Lisa Yang Center for Conservation Bioacoustics at the Cornell Lab of Ornithology
- [BirdWeather](https://www.birdweather.com/) community citizen science platform
- [Apprise](https://github.com/caronc/apprise) multi-platform notification library
