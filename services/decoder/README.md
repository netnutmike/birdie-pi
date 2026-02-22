# Decoder Service

Processes audio segments using BirdNET AI models to identify bird species.

## Features

- BirdNET TFLite model integration
- Message queue consumption (Redis Streams or MQTT)
- Audio clip extraction with configurable padding
- Confidence threshold filtering
- Species list filtering
- Multiple worker support for parallel processing

## Configuration

See `config/decoder-config.yaml` for configuration options.

## Development

```bash
cd services/decoder
poetry install
poetry run pytest
```
