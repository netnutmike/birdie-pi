"""Custom error classes and error response schema for the API.

All API errors follow a consistent JSON structure matching the design doc:

    {
      "error": {
        "code": "DETECTION_NOT_FOUND",
        "message": "Detection with ID abc-123 not found",
        "details": {},
        "timestamp": "2024-01-15T10:30:00Z",
        "request_id": "req-xyz-789"
      }
    }
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Inner error payload returned in every error response."""

    code: str = Field(..., description="Machine-readable error code", examples=["DETECTION_NOT_FOUND"])
    message: str = Field(..., description="Human-readable error message", examples=["Detection with ID abc-123 not found"])
    details: Dict[str, Any] = Field(default_factory=dict, description="Additional context")
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO-8601 timestamp",
        examples=["2024-06-15T10:30:00+00:00"],
    )
    request_id: Optional[str] = Field(None, description="Correlation / request ID", examples=["req-xyz-789"])


class ErrorResponse(BaseModel):
    """Top-level error envelope."""

    error: ErrorDetail


# ---------------------------------------------------------------------------
# Exception hierarchy
# ---------------------------------------------------------------------------


class AppError(Exception):
    """Base application error that maps to an HTTP error response."""

    def __init__(
        self,
        code: str = "INTERNAL_ERROR",
        message: str = "An unexpected error occurred",
        status_code: int = 500,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class NotFoundError(AppError):
    """Resource not found (404)."""

    def __init__(
        self,
        message: str = "Resource not found",
        code: str = "NOT_FOUND",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class ValidationError(AppError):
    """Request validation failed (422)."""

    def __init__(
        self,
        message: str = "Validation error",
        code: str = "VALIDATION_ERROR",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class AuthenticationError(AppError):
    """Authentication failed (401)."""

    def __init__(
        self,
        message: str = "Authentication required",
        code: str = "AUTHENTICATION_ERROR",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=401, details=details)


class AuthorizationError(AppError):
    """Insufficient permissions (403)."""

    def __init__(
        self,
        message: str = "Insufficient permissions",
        code: str = "AUTHORIZATION_ERROR",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=403, details=details)
