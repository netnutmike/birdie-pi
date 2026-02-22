# API Backend

RESTful API backend providing data access, business logic, and external integrations.

## Features

- RESTful API with OpenAPI/Swagger documentation
- JWT authentication and role-based access control
- WebSocket support for real-time detection updates
- BirdWeather integration
- Bird image service (eBird/Macaulay Library)
- Multi-platform notifications via Apprise
- PostgreSQL and SQLite support

## Configuration

See `config/api-config.yaml` for configuration options.

## Development

```bash
cd services/api
poetry install
poetry run pytest
```

## API Documentation

Once running, visit `http://localhost:8000/docs` for interactive API documentation.
