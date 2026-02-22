# Modular BirdNET System

A distributed, microservices-based bird detection platform that separates audio capture, processing, and visualization into independent, scalable services.

## Architecture Overview

The system consists of four main microservices:

- **Listener Service**: Captures audio from microphones on edge devices (Raspberry Pi)
- **Decoder Service**: Processes audio using BirdNET AI models to identify bird species
- **API Backend**: Provides RESTful API for data access and business logic
- **Web Frontend**: Modern web interface for visualization and system management

## Features

- Distributed audio capture across multiple locations
- Centralized bird detection processing with BirdNET AI
- Real-time detection notifications via WebSocket
- Modern web interface with spectrograms and analytics
- BirdWeather integration for citizen science
- Multi-platform notifications (email, SMS, Discord, Slack)
- Docker-based deployment with multi-architecture support
- Kubernetes-ready for distributed deployments

## Quick Start

### Prerequisites

- Python 3.11+
- Docker and Docker Compose (for containerized deployment)
- Poetry (for dependency management)

### Development Setup

1. Clone the repository:
```bash
git clone <repository-url>
cd modular-birdnet
```

2. Install dependencies:
```bash
# Install Poetry if not already installed
curl -sSL https://install.python-poetry.org | python3 -

# Install dependencies for all services
make install
```

3. Run tests:
```bash
make test
```

4. Start services with Docker Compose:
```bash
docker-compose up
```

## Project Structure

```
modular-birdnet/
├── services/
│   ├── listener/          # Listener Service
│   ├── decoder/           # Decoder Service
│   ├── api/               # API Backend
│   └── frontend/          # Web Frontend
├── shared/                # Shared Python utilities and models
├── docs/                  # Documentation
├── config/                # Example configuration files
├── deploy/                # Deployment configurations
│   ├── docker/            # Docker configurations
│   └── kubernetes/        # Kubernetes manifests
└── tests/                 # Integration tests

```

## Documentation

- [User Guide](docs/user-guide.md)
- [Developer Guide](docs/developer-guide.md)
- [API Documentation](docs/api-documentation.md)
- [Deployment Guide](docs/deployment-guide.md)

## Contributing

Please read [CONTRIBUTING.md](CONTRIBUTING.md) for details on our code of conduct and the process for submitting pull requests.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- BirdNET AI model by the K. Lisa Yang Center for Conservation Bioacoustics at the Cornell Lab of Ornithology
- BirdWeather community for citizen science platform
