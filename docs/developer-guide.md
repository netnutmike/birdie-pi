# BirdNET Modular System — Developer Guide

This guide covers the architecture, local development setup, API surface, testing practices, and contribution workflow for the BirdNET Modular System.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
   - [Service Responsibilities](#service-responsibilities)
   - [Communication Patterns](#communication-patterns)
   - [Data Flow](#data-flow)
2. [Development Environment Setup](#development-environment-setup)
   - [Prerequisites](#prerequisites)
   - [Installing Dependencies](#installing-dependencies)
   - [Running Services Locally](#running-services-locally)
   - [Using docker-compose.dev.yml](#using-docker-composedevyml)
3. [Project Structure](#project-structure)
4. [API Documentation](#api-documentation)
   - [REST Endpoints](#rest-endpoints)
   - [Authentication](#authentication)
   - [WebSocket Protocol](#websocket-protocol)
   - [Error Response Format](#error-response-format)
5. [Testing](#testing)
   - [Running Unit Tests](#running-unit-tests)
   - [Running Property-Based Tests](#running-property-based-tests)
   - [Writing New Tests](#writing-new-tests)
   - [Test Conventions and Markers](#test-conventions-and-markers)
6. [Code Style and Conventions](#code-style-and-conventions)
7. [Adding New Features](#adding-new-features)
   - [Adding a New API Endpoint](#adding-a-new-api-endpoint)
   - [Adding a New Frontend Page](#adding-a-new-frontend-page)
   - [Adding a New Integration](#adding-a-new-integration)

---

## Architecture Overview

The system is a distributed microservices platform with four main services, a message queue, and a database. Each service runs in its own Docker container and can be scaled independently.

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│  Listener 1  │     │  Listener 2  │     │  Listener N  │
│  (Edge/RPi)  │     │  (Edge/RPi)  │     │  (Edge/RPi)  │
└──────┬───────┘     └──────┬───────┘     └──────┬───────┘
       │                    │                    │
       └────────────┬───────┴────────────────────┘
                    ▼
          ┌─────────────────┐
          │  Message Queue  │
          │  Redis / MQTT   │
          └────────┬────────┘
                   ▼
          ┌─────────────────┐
          │ Decoder Service │  ← BirdNET AI model
          └────────┬────────┘
                   ▼
          ┌─────────────────┐     ┌──────────────┐
          │   API Backend   │────▶│  PostgreSQL   │
          │   (FastAPI)     │     │  / SQLite     │
          └────────┬────────┘     └──────────────┘
                   ▲
                   │ HTTP / WebSocket
                   ▼
          ┌─────────────────┐
          │  Web Frontend   │
          │  (React / TS)   │
          └─────────────────┘
```

### Service Responsibilities

| Service | Language | Role |
|---------|----------|------|
| **Listener** | Python 3.11+ | Captures audio from microphones, publishes segments to the message queue, provides live audio streaming |
| **Decoder** | Python 3.11+ | Consumes audio segments, runs BirdNET inference, extracts clips, publishes detections to the API |
| **API** | Python 3.11+ (FastAPI) | REST/WebSocket API, database access, external integrations (BirdWeather, notifications, bird images) |
| **Web** | TypeScript (React 18+, Vite) | Dashboard, detection browsing, analytics, live streams, settings |
| **Shared** | Python 3.11+ | Common package with data models (Pydantic), config parsing, logging, and message queue adapters |

### Communication Patterns

The system uses three communication patterns:

**Message Queue (async, Listener → Decoder)**
- Audio segments flow from listeners to decoders via Redis Streams or Mosquitto MQTT.
- Consumer groups enable load balancing across multiple decoder instances.
- Messages are acknowledged after successful processing to prevent reprocessing.
- Failed messages are retried and eventually moved to a dead letter queue.

**HTTP REST (sync, Decoder → API, Web → API)**
- The decoder publishes detections to the API via `POST /api/v1/detections`.
- The web frontend fetches data from the API using standard REST calls.
- All protected endpoints require JWT bearer tokens or API keys.

**WebSocket (real-time, API → Web)**
- The API broadcasts new detections to connected WebSocket clients at `/api/v1/ws/detections`.
- System status updates are pushed via `/api/v1/ws/system-status`.
- Clients reconnect automatically on connection loss.

### Data Flow

End-to-end flow from audio capture to web display:

1. **Listener** captures audio in configurable segments (default 3 seconds).
2. Listener publishes the segment (with metadata: listener ID, timestamp, sample rate) to the **message queue**.
3. **Decoder** consumes the segment, runs it through the BirdNET TFLite model.
4. If a species is detected above the confidence threshold, the decoder extracts an audio clip with padding.
5. Decoder sends the detection (species, confidence, timestamps, clip) to the **API** via HTTP POST.
6. API stores the detection in **PostgreSQL**, triggers integrations (BirdWeather, notifications), and broadcasts via **WebSocket**.
7. **Web frontend** receives the WebSocket event and updates the UI in real time.

---

## Development Environment Setup

### Prerequisites

| Tool | Version | Purpose |
|------|---------|---------|
| Python | 3.11+ | Backend services and shared package |
| [Poetry](https://python-poetry.org/) | Latest | Python dependency management |
| Node.js | 18+ | Web frontend |
| npm | 9+ | Frontend package management |
| Docker | 20.10+ | Infrastructure services (Postgres, Redis, MQTT) |
| Docker Compose | v2 | Orchestrating dev infrastructure |
| pre-commit | Latest | Git hooks for formatting and linting |

### Installing Dependencies

From the repository root:

```bash
# Install all Python dependencies (shared + listener + decoder + api)
make install

# Install pre-commit hooks
make pre-commit

# Install frontend dependencies
cd services/web && npm install
```

Each Python service uses Poetry with its own `pyproject.toml`. The `make install` target runs `poetry install` in each service directory.

### Running Services Locally

**Option A: Full stack with Docker Compose (recommended)**

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up
```

This starts everything with hot-reload enabled:
- API at `http://localhost:8000` (with `--reload`)
- Web frontend at `http://localhost:3000` (Vite dev server)
- Listener at `http://localhost:8001`
- PostgreSQL at `localhost:5432`
- Redis at `localhost:6379`
- Mosquitto MQTT at `localhost:1883`
- API debug port at `localhost:5678`

Source code is bind-mounted into containers, so changes are picked up automatically.

**Option B: Infrastructure only + local processes**

Start just the infrastructure:

```bash
docker compose -f docker-compose.dev.yml up postgres redis mosquitto
```

Then run services individually:

```bash
# API (in services/api/)
cd services/api
poetry run uvicorn api.app:app --host 0.0.0.0 --port 8000 --reload

# Decoder (in services/decoder/)
cd services/decoder
poetry run python -m decoder.main --config ../../config/decoder-config.yaml

# Listener (in services/listener/)
cd services/listener
poetry run python -m listener.main --config ../../config/listener-config.yaml

# Web frontend (in services/web/)
cd services/web
npm run dev
```

### Using docker-compose.dev.yml

The dev compose file overrides production settings with:

- **Exposed ports** for all infrastructure (Postgres 5432, Redis 6379, MQTT 1883)
- **Source-code bind mounts** for hot-reload on all services
- **Relaxed security** — default dev passwords, no auth required on Redis
- **Verbose logging** — `LOG_LEVEL: DEBUG` on all services
- **Dev JWT secret** — `dev-secret-not-for-production`
- **CORS** configured for `localhost:3000` and `localhost:5173`

Environment variables used in dev mode:

```
DATABASE_URL=postgresql://birdnet:birdnet_dev@postgres:5432/birdnet
REDIS_URL=redis://redis:6379/0
MQTT_BROKER_HOST=mosquitto
JWT_SECRET=dev-secret-not-for-production
CONFIDENCE_THRESHOLD=0.5
```

---

## Project Structure

```
modular-birdnet/
├── services/
│   ├── listener/                # Audio capture service
│   │   ├── listener/
│   │   │   ├── audio_capture.py     # PyAudio capture, buffering
│   │   │   ├── publisher.py         # Message queue publishing
│   │   │   ├── registration.py      # API registration + heartbeat
│   │   │   ├── streaming.py         # Live audio WebSocket/HTTP stream
│   │   │   └── main.py             # Entrypoint, wires components
│   │   ├── tests/
│   │   ├── Dockerfile
│   │   └── pyproject.toml
│   │
│   ├── decoder/                 # BirdNET processing service
│   │   ├── decoder/
│   │   │   ├── model.py             # TFLite model wrapper, inference
│   │   │   ├── clip_extractor.py    # Audio clip extraction with padding
│   │   │   ├── detection_publisher.py # HTTP client → API backend
│   │   │   ├── processor.py         # Message consumer + processing pipeline
│   │   │   └── main.py             # Entrypoint
│   │   ├── tests/
│   │   ├── Dockerfile
│   │   └── pyproject.toml
│   │
│   ├── api/                     # REST API backend
│   │   ├── api/
│   │   │   ├── app.py              # FastAPI app, middleware, error handlers
│   │   │   ├── auth.py             # JWT, bcrypt, API keys, RBAC
│   │   │   ├── models.py           # SQLAlchemy ORM models
│   │   │   ├── database.py         # DB connection, session factory
│   │   │   ├── errors.py           # Error classes and response schema
│   │   │   ├── websocket.py        # WebSocket connection manager
│   │   │   ├── detection_service.py # Detection CRUD + filtering
│   │   │   ├── listener_service.py  # Listener registration + status
│   │   │   ├── notification_service.py # Apprise notifications + rules
│   │   │   ├── birdweather.py      # BirdWeather API integration
│   │   │   ├── bird_image_service.py # eBird image fetching + caching
│   │   │   ├── cleanup_service.py   # Retention policies, clip cleanup
│   │   │   ├── disk_monitor.py      # Disk space monitoring
│   │   │   └── routes/
│   │   │       ├── detections.py    # /api/v1/detections/*
│   │   │       ├── listeners.py     # /api/v1/listeners/*
│   │   │       ├── species.py       # /api/v1/species/*
│   │   │       ├── stats.py         # /api/v1/stats/*
│   │   │       └── system.py        # /api/v1/system/*
│   │   ├── alembic/                 # Database migrations
│   │   ├── tests/
│   │   ├── Dockerfile
│   │   └── pyproject.toml
│   │
│   └── web/                     # React frontend
│       ├── src/
│       │   ├── api/client.ts        # Axios API client
│       │   ├── components/          # Shared UI components
│       │   ├── hooks/               # useWebSocket, useNotifications
│       │   ├── i18n/                # Internationalization (react-i18next)
│       │   ├── pages/               # Route pages (Dashboard, Detections, etc.)
│       │   ├── store/index.ts       # Zustand state management
│       │   ├── App.tsx              # Router + layout
│       │   └── main.tsx             # Entry point
│       ├── Dockerfile
│       ├── vite.config.ts
│       ├── tailwind.config.js
│       └── package.json
│
├── shared/                      # Shared Python package
│   ├── birdnet_shared/
│   │   ├── models.py               # Pydantic data models (AudioSegment, Detection, etc.)
│   │   ├── config.py               # YAML config parser with env var substitution
│   │   ├── logging.py              # Structured JSON logging
│   │   └── mq/
│   │       ├── redis_adapter.py     # Redis Streams publisher/consumer
│   │       └── mqtt_adapter.py      # MQTT publisher/consumer
│   ├── tests/
│   └── pyproject.toml
│
├── config/                      # Example configuration files
│   ├── .env.example
│   ├── listener-config.example.yaml
│   ├── decoder-config.example.yaml
│   ├── api-config.example.yaml
│   └── mosquitto.conf
│
├── deploy/
│   └── k8s/                     # Kubernetes manifests
│
├── scripts/
│   ├── install.sh               # Automated install for Raspberry Pi / Linux
│   └── uninstall.sh             # Clean removal
│
├── docs/                        # Documentation
├── .github/                     # CI/CD workflows
├── docker-compose.yml           # Production compose
├── docker-compose.dev.yml       # Development compose (hot-reload, debug ports)
├── Makefile                     # Dev commands (install, test, format, lint)
├── .pre-commit-config.yaml      # Pre-commit hooks
├── CONTRIBUTING.md              # Contribution guidelines
└── renovate.json                # Automated dependency updates
```

---

## API Documentation

Interactive Swagger UI is available at `/docs` when the API is running. The OpenAPI 3.0 spec is served at `/openapi.json`.

### REST Endpoints

**Detections**

| Method | Path | Description | Auth |
|--------|------|-------------|------|
| `GET` | `/api/v1/detections` | List detections with filters (species, time range, listener, confidence) | Required |
| `GET` | `/api/v1/detections/{id}` | Get detection details | Required |
| `GET` | `/api/v1/detections/{id}/audio` | Download audio clip | Required |
| `GET` | `/api/v1/detections/{id}/spectrogram` | Get spectrogram image | Required |
| `POST` | `/api/v1/detections` | Create detection (internal, used by decoder) | Required |
| `DELETE` | `/api/v1/detections/{id}` | Delete detection | Admin |

**Listeners**

| Method | Path | Description | Auth |
|--------|------|-------------|------|
| `GET` | `/api/v1/listeners` | List registered listeners | Required |
| `GET` | `/api/v1/listeners/{id}` | Get listener details | Required |
| `POST` | `/api/v1/listeners` | Register new listener | Required |
| `PUT` | `/api/v1/listeners/{id}/heartbeat` | Update heartbeat | Required |
| `DELETE` | `/api/v1/listeners/{id}` | Unregister listener | Admin |

**Species & Statistics**

| Method | Path | Description | Auth |
|--------|------|-------------|------|
| `GET` | `/api/v1/species` | List all species | Required |
| `GET` | `/api/v1/species/{code}` | Get species details | Required |
| `GET` | `/api/v1/species/{code}/images` | Get species images | Required |
| `GET` | `/api/v1/stats/detections` | Detection statistics | Required |
| `GET` | `/api/v1/stats/species-diversity` | Species diversity metrics | Required |
| `GET` | `/api/v1/stats/hourly-activity` | Hourly detection patterns | Required |

**System**

| Method | Path | Description | Auth |
|--------|------|-------------|------|
| `GET` | `/api/v1/system/health` | System health status | None |
| `GET` | `/api/v1/system/config` | Get system configuration | Admin |
| `PUT` | `/api/v1/system/config` | Update system configuration | Admin |

### Authentication

The API supports two authentication methods:

**1. JWT Bearer Token**

Obtain a token by authenticating with username/password, then include it in requests:

```
Authorization: Bearer <jwt-token>
```

Tokens are signed with HS256 and expire after 24 hours (configurable). The payload contains `sub` (user ID), `role`, `iat`, and `exp` claims.

**2. API Key**

Pass a raw API key in the `X-API-Key` header:

```
X-API-Key: <raw-api-key>
```

API keys are stored as SHA-256 hashes. They can have optional expiration dates.

**Roles**

| Role | Permissions |
|------|-------------|
| `admin` | Full access — read, write, delete, system configuration |
| `user` | Read and write — create detections, manage own listeners |
| `readonly` | Read only — view detections, species, statistics |

Use the `require_role()` dependency to protect endpoints:

```python
from api.auth import require_role

@router.delete("/{id}", dependencies=[Depends(require_role("admin"))])
async def delete_detection(id: str): ...
```

### WebSocket Protocol

**Detection stream** — `ws://host:8000/api/v1/ws/detections`

After connecting, the server pushes JSON messages for each new detection:

```json
{
  "type": "new_detection",
  "data": {
    "id": "uuid",
    "species_code": "AMRO",
    "common_name": "American Robin",
    "confidence": 0.92,
    "detected_at": "2024-06-15T08:30:00Z",
    "listener_id": "listener-01"
  }
}
```

**System status** — `ws://host:8000/api/v1/ws/system-status`

Pushes periodic health updates for all services and listeners.

Clients should implement reconnection with backoff on connection loss.

### Error Response Format

All API errors return a consistent JSON envelope:

```json
{
  "error": {
    "code": "DETECTION_NOT_FOUND",
    "message": "Detection with ID abc-123 not found",
    "details": {
      "detection_id": "abc-123"
    },
    "timestamp": "2024-06-15T10:30:00+00:00",
    "request_id": "req-xyz-789"
  }
}
```

Standard error codes:

| HTTP Status | Code | Meaning |
|-------------|------|---------|
| 401 | `AUTHENTICATION_REQUIRED` | No credentials provided |
| 401 | `INVALID_TOKEN` | JWT is expired or malformed |
| 401 | `INVALID_API_KEY` | API key not recognized |
| 403 | `INSUFFICIENT_ROLE` | User role lacks permission |
| 404 | `NOT_FOUND` | Resource does not exist |
| 422 | `VALIDATION_ERROR` | Request body failed validation |
| 500 | `INTERNAL_ERROR` | Unexpected server error |

---

## Testing

The project uses a dual testing approach: **unit tests** for specific examples and edge cases, and **property-based tests** (Hypothesis) for verifying universal correctness properties across randomized inputs.

### Running Unit Tests

```bash
# Run all tests across all services
make test

# Run tests for a specific service
cd services/api && poetry run pytest
cd services/decoder && poetry run pytest
cd services/listener && poetry run pytest
cd shared && poetry run pytest

# Run a specific test file
cd services/api && poetry run pytest tests/test_auth.py

# Run with verbose output
cd services/api && poetry run pytest -v

# Run with coverage
cd services/api && poetry run pytest --cov=api --cov-report=term-missing
```

### Running Property-Based Tests

Property tests use [Hypothesis](https://hypothesis.readthedocs.io/) and are marked with `@pytest.mark.property_test`. They run a minimum of 100 iterations with random inputs.

```bash
# Run only property tests
cd services/api && poetry run pytest -m property_test

# Run property tests with verbose Hypothesis output
cd services/api && poetry run pytest -m property_test --hypothesis-show-statistics

# Run a specific property test
cd shared && poetry run pytest tests/test_config_properties.py -v
```

Property tests are seed-based and reproducible. When a test fails, Hypothesis saves the failing example in `.hypothesis/examples/` so it is replayed on subsequent runs.

### Writing New Tests

**Unit test example** (`services/api/tests/test_detection_service.py`):

```python
import pytest

@pytest.mark.asyncio
async def test_get_detections_filters_by_species(detection_service, sample_detections):
    """Detections filtered by species should only return matching species."""
    results = await detection_service.get_detections(species=["AMRO"])
    assert all(d.species_code == "AMRO" for d in results)
```

**Property test example** (`services/api/tests/test_auth_properties.py`):

```python
from hypothesis import given, strategies as st
import pytest

@given(password=st.text(min_size=1, max_size=100))
@pytest.mark.property_test
def test_password_hash_roundtrip(password):
    """
    Feature: modular-birdnet, Property 15: Authentication enforcement
    Validates: Requirements 3.5
    Any password hashed with bcrypt should verify correctly.
    """
    from api.auth import hash_password, verify_password
    hashed = hash_password(password)
    assert verify_password(password, hashed)
```

**Key rules for property tests:**
- Tag with `@pytest.mark.property_test`
- Include a docstring with `Feature: modular-birdnet, Property N: <name>` and `Validates: Requirements X.Y`
- Write smart generators that constrain to the valid input space
- Avoid mocking — test real logic

### Test Conventions and Markers

- Test files live in `tests/` within each service directory.
- File naming: `test_<module>.py` for unit tests, `test_<module>_properties.py` for property tests.
- Fixtures go in `conftest.py` at the service test root.
- Markers:
  - `@pytest.mark.property_test` — property-based tests (Hypothesis)
  - `@pytest.mark.asyncio` — async tests (pytest-asyncio)
- Property tests must run at least 100 examples (`@settings(max_examples=100)` or higher).
- Tests should not depend on external services — use in-memory SQLite and mock HTTP calls where needed.

---

## Code Style and Conventions

### Formatting

The project uses [black](https://black.readthedocs.io/) for code formatting and [isort](https://pycqa.github.io/isort/) for import sorting. Both are configured with a line length of 100.

```bash
# Format all services
make format

# Format a single service
cd services/api && poetry run black . && poetry run isort .
```

### Linting

[Ruff](https://docs.astral.sh/ruff/) is used for linting with auto-fix enabled.

```bash
# Lint all services
make lint

# Lint a single service
cd services/api && poetry run ruff check .

# Lint with auto-fix
cd services/api && poetry run ruff check --fix .
```

### Pre-commit Hooks

Pre-commit hooks run automatically on `git commit` and enforce:

- Trailing whitespace removal
- End-of-file newline
- YAML syntax validation
- Large file detection
- Merge conflict markers
- black formatting
- isort import ordering
- ruff linting with auto-fix

Install hooks once:

```bash
make pre-commit
```

### Type Hints

All Python code uses type hints. Key conventions:

- Use `from __future__ import annotations` for modern syntax.
- Pydantic models for data validation (shared package).
- SQLAlchemy models with typed columns (API service).
- FastAPI dependencies are fully typed.
- The frontend uses TypeScript with strict mode.

### Frontend Conventions

- React functional components with hooks.
- Zustand for state management (`services/web/src/store/`).
- Tailwind CSS for styling.
- Pages in `src/pages/`, shared components in `src/components/`.
- API calls through the centralized client (`src/api/client.ts`).
- Internationalization via react-i18next (`src/i18n/`).

---

## Adding New Features

### Adding a New API Endpoint

1. **Create or update the route file** in `services/api/api/routes/`. Group related endpoints in the same file.

```python
# services/api/api/routes/my_feature.py
from fastapi import APIRouter, Depends
from api.auth import get_current_user

router = APIRouter(prefix="/api/v1/my-feature", tags=["My Feature"])

@router.get("/")
async def list_items(user=Depends(get_current_user)):
    """List all items."""
    return {"items": []}
```

2. **Register the router** in `services/api/api/app.py`:

```python
from api.routes.my_feature import router as my_feature_router
app.include_router(my_feature_router)
```

3. **Add OpenAPI annotations** — FastAPI generates docs from type hints and docstrings. Add `response_model`, `summary`, `description`, and `responses` for error codes.

4. **Write tests** — Create `services/api/tests/test_my_feature.py` with unit tests and optionally `test_my_feature_properties.py` for property tests.

5. **Run and verify**:

```bash
cd services/api && poetry run pytest tests/test_my_feature.py -v
```

### Adding a New Frontend Page

1. **Create the page component** in `services/web/src/pages/MyPage.tsx`:

```tsx
export default function MyPage() {
  return (
    <div className="p-6">
      <h1 className="text-2xl font-bold">My Page</h1>
    </div>
  );
}
```

2. **Add a route** in `services/web/src/App.tsx`:

```tsx
import MyPage from './pages/MyPage';

// Inside the router:
<Route path="/my-page" element={<MyPage />} />
```

3. **Add translations** if using i18n — update `services/web/src/i18n/locales/en.json`.

4. **Use the API client** for data fetching:

```tsx
import { apiClient } from '../api/client';

const { data } = await apiClient.get('/api/v1/my-feature');
```

5. **Use Zustand** if the page needs shared state — add a slice in `services/web/src/store/index.ts`.

### Adding a New Integration

External integrations (like BirdWeather, notifications, bird images) follow a consistent pattern:

1. **Create a service module** in `services/api/api/my_integration.py`:

```python
class MyIntegrationClient:
    def __init__(self, api_key: str, enabled: bool = False):
        self.api_key = api_key
        self.enabled = enabled

    async def send(self, data: dict) -> bool:
        if not self.enabled:
            return False
        # HTTP call to external API
        ...
```

2. **Add configuration** to `config/api-config.example.yaml`:

```yaml
integrations:
  my_integration:
    enabled: false
    api_key: "${MY_INTEGRATION_API_KEY}"
```

3. **Wire it into the app** — instantiate the client in `app.py` and call it from the relevant service (e.g., after a detection is created).

4. **Handle failures gracefully** — use retry with exponential backoff for transient errors. Log failures but don't block the main flow.

5. **Write tests** — test the integration logic with mocked HTTP responses. Write a property test if the integration has rules or filtering logic.

---

## Make Targets Reference

| Command | Description |
|---------|-------------|
| `make install` | Install Poetry dependencies for all Python services |
| `make test` | Run pytest across all services |
| `make format` | Format code with black + isort |
| `make lint` | Lint with ruff |
| `make clean` | Remove `__pycache__`, `.pytest_cache`, `.hypothesis` |
| `make pre-commit` | Install pre-commit git hooks |
| `make help` | Show all available targets |
