# Contributing to BirdNET Modular System

Thank you for your interest in contributing! This guide explains how to get involved.

## Reporting Bugs

1. Check [existing issues](../../issues) to avoid duplicates.
2. Open a new issue with:
   - A clear, descriptive title
   - Steps to reproduce the problem
   - Expected vs actual behavior
   - System info (OS, Docker version, hardware)
   - Relevant logs or screenshots

## Suggesting Features

Open an issue with the **feature request** label. Include:

- A description of the problem the feature solves
- Your proposed solution
- Any alternatives you considered

## Development Setup

See the [Developer Guide](docs/developer-guide.md) for full instructions on setting up a local development environment.

Quick start:

```bash
git clone <repo-url>
cd birdnet-modular
docker compose -f docker-compose.dev.yml up
```

## Pull Request Process

1. Fork the repository and create a branch from `main`.
2. Make your changes in small, focused commits.
3. Add or update tests for any changed functionality.
4. Ensure all tests pass (`pytest` for backend, `npm test` for frontend).
5. Update documentation if your change affects user-facing behavior.
6. Open a pull request with a clear description of the change.
7. A maintainer will review your PR. Address any feedback promptly.

## Code Style

- **Python**: Format with [Black](https://github.com/psf/black), sort imports with [isort](https://pycqa.github.io/isort/), lint with [Ruff](https://github.com/astral-sh/ruff).
- **TypeScript/React**: Follow the project ESLint and Prettier configuration.
- Run pre-commit hooks before pushing: `pre-commit run --all-files`

## Testing Requirements

- Write unit tests for all new functionality.
- Write property-based tests (using Hypothesis) for core logic where applicable.
- Maintain or improve existing test coverage.
- Tests must pass in CI before a PR can be merged.

## Commit Message Conventions

Use [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <short summary>

<optional body>
```

Types: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore`, `ci`

Examples:

```
feat(decoder): add support for custom species lists
fix(listener): handle audio device disconnection gracefully
docs(readme): update quick start instructions
```

## Code of Conduct

All contributors must follow our [Code of Conduct](CODE_OF_CONDUCT.md).

## Questions?

Open a discussion or issue — we're happy to help.
