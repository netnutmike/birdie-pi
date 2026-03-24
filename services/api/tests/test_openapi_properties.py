"""Property-based tests for OpenAPI specification validity.

Feature: modular-birdnet, Property 18: OpenAPI specification validity
Validates: Requirements 25.2

Verifies that the auto-generated OpenAPI spec from FastAPI is structurally valid:
1. The spec is valid JSON (dict)
2. It has required OpenAPI fields (openapi version, info, paths)
3. All paths have at least one operation
4. All operations have responses defined
5. All referenced schemas exist in components
6. The spec version is 3.x
"""

from __future__ import annotations

import re

import pytest

from api.app import create_app

VALID_HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


@pytest.fixture()
def openapi_spec() -> dict:
    """Return the OpenAPI spec dict from a fresh app instance."""
    app = create_app()
    spec = app.openapi()
    return spec


class TestOpenAPISpecValidity:
    """Property 18: OpenAPI specification validity.

    **Validates: Requirements 25.2**
    """

    @pytest.mark.property_test
    def test_spec_is_valid_dict(self, openapi_spec: dict):
        """The OpenAPI spec must be a valid JSON-serialisable dict."""
        assert isinstance(openapi_spec, dict), "OpenAPI spec must be a dict"

    @pytest.mark.property_test
    def test_spec_has_required_top_level_fields(self, openapi_spec: dict):
        """The spec must contain 'openapi', 'info', and 'paths' keys."""
        for key in ("openapi", "info", "paths"):
            assert key in openapi_spec, f"Missing required top-level key: {key}"

    @pytest.mark.property_test
    def test_openapi_version_is_3x(self, openapi_spec: dict):
        """The openapi version string must start with '3.'."""
        version = openapi_spec["openapi"]
        assert isinstance(version, str), "openapi version must be a string"
        assert re.match(r"^3\.\d+\.\d+$", version), (
            f"OpenAPI version must be 3.x.x, got '{version}'"
        )

    @pytest.mark.property_test
    def test_info_has_required_fields(self, openapi_spec: dict):
        """The info object must contain 'title' and 'version'."""
        info = openapi_spec["info"]
        assert isinstance(info, dict), "info must be a dict"
        assert "title" in info, "info must have 'title'"
        assert "version" in info, "info must have 'version'"
        assert isinstance(info["title"], str) and len(info["title"]) > 0

    @pytest.mark.property_test
    def test_paths_is_non_empty(self, openapi_spec: dict):
        """The spec must define at least one path."""
        paths = openapi_spec["paths"]
        assert isinstance(paths, dict), "paths must be a dict"
        assert len(paths) > 0, "paths must not be empty"

    @pytest.mark.property_test
    def test_every_path_has_at_least_one_operation(self, openapi_spec: dict):
        """Every path must define at least one HTTP method operation."""
        for path, path_item in openapi_spec["paths"].items():
            operations = [m for m in path_item if m in VALID_HTTP_METHODS]
            assert len(operations) > 0, (
                f"Path '{path}' has no HTTP method operations"
            )

    @pytest.mark.property_test
    def test_every_operation_has_responses(self, openapi_spec: dict):
        """Every operation must define a 'responses' object."""
        for path, path_item in openapi_spec["paths"].items():
            for method in VALID_HTTP_METHODS:
                if method not in path_item:
                    continue
                operation = path_item[method]
                assert "responses" in operation, (
                    f"{method.upper()} {path} is missing 'responses'"
                )
                assert len(operation["responses"]) > 0, (
                    f"{method.upper()} {path} has empty 'responses'"
                )

    @pytest.mark.property_test
    def test_all_schema_refs_resolve(self, openapi_spec: dict):
        """Every $ref pointing to #/components/schemas/X must have a matching schema."""
        component_schemas = set(
            openapi_spec.get("components", {}).get("schemas", {}).keys()
        )

        ref_prefix = "#/components/schemas/"
        unresolved: list[str] = []

        def _walk(obj, context: str = ""):
            if isinstance(obj, dict):
                if "$ref" in obj:
                    ref = obj["$ref"]
                    if ref.startswith(ref_prefix):
                        schema_name = ref[len(ref_prefix):]
                        if schema_name not in component_schemas:
                            unresolved.append(f"{context} -> {ref}")
                for key, value in obj.items():
                    _walk(value, context=f"{context}/{key}")
            elif isinstance(obj, list):
                for i, item in enumerate(obj):
                    _walk(item, context=f"{context}[{i}]")

        _walk(openapi_spec)
        assert not unresolved, (
            f"Unresolved $ref(s): {unresolved}"
        )
