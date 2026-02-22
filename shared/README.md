# BirdNET Shared

Shared Python package containing common utilities and data models used across all BirdNET microservices.

## Contents

- **Data Models**: Pydantic models for Detection, AudioSegment, Listener, Species, etc.
- **Configuration**: YAML configuration parser with environment variable substitution
- **Logging**: Structured JSON logging utilities with correlation IDs
- **Message Queue**: Abstract interfaces for message publishers and consumers

## Installation

```bash
cd shared
poetry install
```

## Usage

```python
from birdnet_shared.models import Detection, AudioSegment
from birdnet_shared.config import load_config

# Load configuration
config = load_config("config.yaml")

# Create data models
detection = Detection(
    species_code="AMRO",
    common_name="American Robin",
    scientific_name="Turdus migratorius",
    confidence=0.95,
    start_time=1.5,
    end_time=3.2
)
```

## Development

Run tests:
```bash
poetry run pytest
```

Format code:
```bash
poetry run black .
poetry run isort .
```

Lint code:
```bash
poetry run ruff check .
```
