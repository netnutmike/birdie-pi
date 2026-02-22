.PHONY: install test format lint clean help

help:
	@echo "Modular BirdNET System - Development Commands"
	@echo ""
	@echo "  make install    - Install all dependencies"
	@echo "  make test       - Run all tests"
	@echo "  make format     - Format code with black and isort"
	@echo "  make lint       - Lint code with ruff"
	@echo "  make clean      - Remove build artifacts and caches"
	@echo "  make pre-commit - Install pre-commit hooks"

install:
	@echo "Installing shared package..."
	cd shared && poetry install
	@echo "Installing listener service..."
	cd services/listener && poetry install
	@echo "Installing decoder service..."
	cd services/decoder && poetry install
	@echo "Installing API service..."
	cd services/api && poetry install
	@echo "All dependencies installed!"

test:
	@echo "Running tests for shared package..."
	cd shared && poetry run pytest
	@echo "Running tests for listener service..."
	cd services/listener && poetry run pytest
	@echo "Running tests for decoder service..."
	cd services/decoder && poetry run pytest
	@echo "Running tests for API service..."
	cd services/api && poetry run pytest

format:
	@echo "Formatting shared package..."
	cd shared && poetry run black . && poetry run isort .
	@echo "Formatting listener service..."
	cd services/listener && poetry run black . && poetry run isort .
	@echo "Formatting decoder service..."
	cd services/decoder && poetry run black . && poetry run isort .
	@echo "Formatting API service..."
	cd services/api && poetry run black . && poetry run isort .

lint:
	@echo "Linting shared package..."
	cd shared && poetry run ruff check .
	@echo "Linting listener service..."
	cd services/listener && poetry run ruff check .
	@echo "Linting decoder service..."
	cd services/decoder && poetry run ruff check .
	@echo "Linting API service..."
	cd services/api && poetry run ruff check .

clean:
	@echo "Cleaning build artifacts..."
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".hypothesis" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	@echo "Clean complete!"

pre-commit:
	@echo "Installing pre-commit hooks..."
	pre-commit install
	@echo "Pre-commit hooks installed!"
