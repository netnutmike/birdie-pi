"""Listener service layer providing registration, heartbeat, and status management.

Validates: Requirements 3.3
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.errors import NotFoundError, ValidationError
from api.models import ListenerModel


class ListenerService:
    """Service for managing listener registration and status with async SQLAlchemy sessions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # -- Register ------------------------------------------------------------

    async def register_listener(self, data: Dict[str, Any]) -> ListenerModel:
        """Register a new listener.

        Args:
            data: Dictionary with listener fields. Required keys:
                id, location.
                Optional keys: latitude, longitude, config.

        Returns:
            The persisted ListenerModel instance.

        Raises:
            ValidationError: If required fields are missing or invalid.
        """
        required = ["id", "location"]
        missing = [f for f in required if f not in data]
        if missing:
            raise ValidationError(
                message=f"Missing required fields: {', '.join(missing)}",
                details={"missing_fields": missing},
            )

        # Validate latitude/longitude ranges if provided
        lat = data.get("latitude")
        lon = data.get("longitude")
        if lat is not None and not (-90 <= lat <= 90):
            raise ValidationError(
                message="Latitude must be between -90 and 90",
                details={"latitude": lat},
            )
        if lon is not None and not (-180 <= lon <= 180):
            raise ValidationError(
                message="Longitude must be between -180 and 180",
                details={"longitude": lon},
            )

        now = datetime.now(timezone.utc)
        listener = ListenerModel(
            id=data["id"],
            location=data["location"],
            latitude=data.get("latitude"),
            longitude=data.get("longitude"),
            registered_at=now,
            last_seen=now,
            status="active",
            config=data.get("config"),
        )
        self._session.add(listener)
        await self._session.flush()
        return listener

    # -- Read ----------------------------------------------------------------

    async def get_listener(self, listener_id: str) -> ListenerModel:
        """Fetch a single listener by ID.

        Raises:
            NotFoundError: If no listener with the given ID exists.
        """
        result = await self._session.execute(
            select(ListenerModel).where(ListenerModel.id == listener_id)
        )
        listener = result.scalar_one_or_none()
        if listener is None:
            raise NotFoundError(
                message=f"Listener with ID {listener_id} not found",
                code="LISTENER_NOT_FOUND",
            )
        return listener

    async def list_listeners(
        self,
        *,
        status: Optional[str] = None,
    ) -> List[ListenerModel]:
        """List all listeners with optional status filter.

        Args:
            status: Filter by status ('active', 'inactive').

        Returns:
            List of matching listeners.
        """
        query = select(ListenerModel)
        if status is not None:
            query = query.where(ListenerModel.status == status)
        query = query.order_by(ListenerModel.registered_at.desc())

        result = await self._session.execute(query)
        return list(result.scalars().all())

    # -- Heartbeat -----------------------------------------------------------

    async def update_heartbeat(self, listener_id: str) -> ListenerModel:
        """Update a listener's last_seen timestamp and set status to active.

        Args:
            listener_id: The listener ID to update.

        Returns:
            The updated ListenerModel instance.

        Raises:
            NotFoundError: If no listener with the given ID exists.
        """
        listener = await self.get_listener(listener_id)
        now = datetime.now(timezone.utc)
        listener.last_seen = now
        listener.status = "active"
        await self._session.flush()
        return listener

    # -- Delete / Unregister -------------------------------------------------

    async def unregister_listener(self, listener_id: str) -> None:
        """Unregister (delete) a listener by ID.

        Raises:
            NotFoundError: If no listener with the given ID exists.
        """
        listener = await self.get_listener(listener_id)
        await self._session.delete(listener)
        await self._session.flush()

    # -- Mark inactive -------------------------------------------------------

    async def mark_inactive(self, threshold: timedelta = timedelta(minutes=5)) -> int:
        """Mark listeners as inactive if last_seen is older than threshold.

        Args:
            threshold: Duration of inactivity before marking inactive.

        Returns:
            Number of listeners marked inactive.
        """
        cutoff = datetime.now(timezone.utc) - threshold
        stmt = (
            update(ListenerModel)
            .where(ListenerModel.status == "active")
            .where(ListenerModel.last_seen < cutoff)
            .values(status="inactive")
        )
        result = await self._session.execute(stmt)
        await self._session.flush()
        return result.rowcount
