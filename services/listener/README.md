# Listener Service

Captures audio from microphones on edge devices (Raspberry Pi) and transmits to the message queue for processing.

## Features

- Continuous audio capture with configurable parameters
- Automatic registration with API backend
- Message queue publishing (Redis Streams or MQTT)
- Local buffering during network outages
- Live audio streaming endpoint
- Health check endpoint

## Configuration

See `config/listener-config.yaml` for configuration options.

## Development

```bash
cd services/listener
poetry install
poetry run pytest
```
