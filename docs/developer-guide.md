# Developer Guide

This guide will help you set up a development environment and contribute to the project.

## Development Setup

### Prerequisites

- Python 3.11 or higher
- Poetry (Python dependency management)
- Git
- Docker (optional, for integration testing)

### Setting Up the Development Environment

1. Clone the repository:
```bash
git clone <repository-url>
cd modular-birdnet
```

2. Install Poetry:
```bash
curl -sSL https://install.python-poetry.org | python3 -
```

3. Install dependencies:
```bash
make install
```

4. Install pre-commit hooks:
```bash
make pre-commit
```

## Project Structure

```
modular-birdnet/
├── services/           # Microservices
│   ├── listener/      # Audio capture service
│   ├── decoder/       # BirdNET processing service
│   ├── api/           # REST API backend
│   └── frontend/      # Web interface
├── shared/            # Shared Python package
├── docs/              # Documentation
├── config/            # Configuration examples
└── tests/             # Integration tests
```

## Running Tests

Run all tests:
```bash
make test
```

Run tests for a specific service:
```bash
cd services/listener
poetry run pytest
```

Run tests with coverage:
```bash
poetry run pytest --cov
```

## Code Style

We use:
- **black** for code formatting
- **isort** for import sorting
- **ruff** for linting

Format code:
```bash
make format
```

Lint code:
```bash
make lint
```

Pre-commit hooks will automatically format and lint your code before commits.

## Contributing

Please read [CONTRIBUTING.md](../CONTRIBUTING.md) for details on our code of conduct and the process for submitting pull requests.
