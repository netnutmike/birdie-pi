# API Documentation

The Modular BirdNET System provides a RESTful API for accessing detection data and managing the system.

## Interactive Documentation

Once the API service is running, you can access interactive API documentation at:

- Swagger UI: `http://localhost:8000/docs`
- OpenAPI JSON: `http://localhost:8000/openapi.json`

## Authentication

Most endpoints require authentication. The API supports:

- JWT tokens (for web interface)
- API keys (for programmatic access)

## Endpoints Overview

### Detections

- `GET /api/v1/detections` - List detections with filtering
- `GET /api/v1/detections/{id}` - Get detection details
- `GET /api/v1/detections/{id}/audio` - Download audio clip
- `DELETE /api/v1/detections/{id}` - Delete detection

### Listeners

- `GET /api/v1/listeners` - List registered listeners
- `POST /api/v1/listeners` - Register new listener
- `PUT /api/v1/listeners/{id}/heartbeat` - Update heartbeat

### Species

- `GET /api/v1/species` - List all species
- `GET /api/v1/species/{code}` - Get species details
- `GET /api/v1/species/{code}/images` - Get species images

### Statistics

- `GET /api/v1/stats/detections` - Detection statistics
- `GET /api/v1/stats/species-diversity` - Diversity metrics

### System

- `GET /api/v1/system/health` - System health status
- `GET /api/v1/system/config` - Get configuration

### Real-time

- `WS /api/v1/ws/detections` - WebSocket for real-time updates

Detailed endpoint documentation will be added as the API is implemented.
