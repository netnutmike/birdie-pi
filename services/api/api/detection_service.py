"""Detection service layer providing CRUD, filtering, pagination, and statistics.

Validates: Requirements 3.1
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.errors import NotFoundError, ValidationError
from api.models import DetectionModel, ListenerModel


class DetectionService:
    """Service for managing bird detections with async SQLAlchemy sessions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # -- Create --------------------------------------------------------------

    async def create_detection(self, data: Dict[str, Any]) -> DetectionModel:
        """Create a new detection record.

        Args:
            data: Dictionary with detection fields. Required keys:
                listener_id, species_code, common_name, scientific_name,
                confidence, detected_at, start_time, end_time.

        Returns:
            The persisted DetectionModel instance.

        Raises:
            ValidationError: If required fields are missing or invalid.
        """
        required = [
            "listener_id",
            "species_code",
            "common_name",
            "scientific_name",
            "confidence",
            "detected_at",
            "start_time",
            "end_time",
        ]
        missing = [f for f in required if f not in data]
        if missing:
            raise ValidationError(
                message=f"Missing required fields: {', '.join(missing)}",
                details={"missing_fields": missing},
            )

        confidence = data["confidence"]
        if not (0 <= confidence <= 1):
            raise ValidationError(
                message="Confidence must be between 0 and 1",
                details={"confidence": confidence},
            )

        detection = DetectionModel(**data)
        self._session.add(detection)
        await self._session.flush()
        return detection

    # -- Read ----------------------------------------------------------------

    async def get_detection(self, detection_id: str) -> DetectionModel:
        """Fetch a single detection by ID.

        Raises:
            NotFoundError: If no detection with the given ID exists.
        """
        result = await self._session.execute(
            select(DetectionModel).where(DetectionModel.id == detection_id)
        )
        detection = result.scalar_one_or_none()
        if detection is None:
            raise NotFoundError(
                message=f"Detection with ID {detection_id} not found",
                code="DETECTION_NOT_FOUND",
            )
        return detection

    async def list_detections(
        self,
        *,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        species_code: Optional[str] = None,
        listener_id: Optional[str] = None,
        min_confidence: Optional[float] = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Tuple[List[DetectionModel], int]:
        """List detections with optional filters and pagination.

        Args:
            start_time: Include detections at or after this time.
            end_time: Include detections before this time.
            species_code: Filter by species code.
            listener_id: Filter by listener ID.
            min_confidence: Minimum confidence threshold (inclusive).
            offset: Number of rows to skip.
            limit: Maximum rows to return (capped at 200).

        Returns:
            Tuple of (list of detections, total count matching filters).
        """
        limit = min(limit, 200)

        query = select(DetectionModel)
        count_query = select(func.count()).select_from(DetectionModel)

        filters = self._build_filters(
            start_time=start_time,
            end_time=end_time,
            species_code=species_code,
            listener_id=listener_id,
            min_confidence=min_confidence,
        )
        for f in filters:
            query = query.where(f)
            count_query = count_query.where(f)

        total_result = await self._session.execute(count_query)
        total = total_result.scalar()

        query = query.order_by(DetectionModel.detected_at.desc())
        query = query.offset(offset).limit(limit)

        result = await self._session.execute(query)
        items = list(result.scalars().all())

        return items, total

    # -- Delete --------------------------------------------------------------

    async def delete_detection(self, detection_id: str) -> None:
        """Delete a detection by ID.

        Raises:
            NotFoundError: If no detection with the given ID exists.
        """
        detection = await self.get_detection(detection_id)
        await self._session.delete(detection)
        await self._session.flush()

    # -- Statistics ----------------------------------------------------------

    async def get_statistics(
        self,
        *,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        listener_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Aggregate detection statistics.

        Returns a dict with:
            total_detections, unique_species, avg_confidence,
            species_counts (list of {species_code, common_name, count}),
            hourly_activity (list of {hour, count}).
        """
        filters = self._build_filters(
            start_time=start_time,
            end_time=end_time,
            listener_id=listener_id,
        )

        # Total count
        q_total = select(func.count()).select_from(DetectionModel)
        for f in filters:
            q_total = q_total.where(f)
        total = (await self._session.execute(q_total)).scalar()

        # Unique species
        q_species = select(func.count(func.distinct(DetectionModel.species_code))).select_from(
            DetectionModel
        )
        for f in filters:
            q_species = q_species.where(f)
        unique_species = (await self._session.execute(q_species)).scalar()

        # Average confidence
        q_avg = select(func.avg(DetectionModel.confidence)).select_from(DetectionModel)
        for f in filters:
            q_avg = q_avg.where(f)
        avg_conf_raw = (await self._session.execute(q_avg)).scalar()
        avg_confidence = round(float(avg_conf_raw), 3) if avg_conf_raw is not None else 0.0

        # Species counts
        q_sc = (
            select(
                DetectionModel.species_code,
                DetectionModel.common_name,
                func.count().label("count"),
            )
            .group_by(DetectionModel.species_code, DetectionModel.common_name)
            .order_by(func.count().desc())
        )
        for f in filters:
            q_sc = q_sc.where(f)
        sc_result = await self._session.execute(q_sc)
        species_counts = [
            {"species_code": row[0], "common_name": row[1], "count": row[2]}
            for row in sc_result.all()
        ]

        # Hourly activity – use strftime which works for SQLite;
        # for PostgreSQL you would use extract(hour from ...).
        hour_expr = func.strftime("%H", DetectionModel.detected_at)

        q_hourly = (
            select(
                hour_expr.label("hour"),
                func.count().label("count"),
            )
            .select_from(DetectionModel)
            .group_by(hour_expr)
            .order_by(hour_expr)
        )
        for f in filters:
            q_hourly = q_hourly.where(f)
        hourly_result = await self._session.execute(q_hourly)
        hourly_activity = [
            {"hour": int(row[0]) if row[0] is not None else 0, "count": row[1]}
            for row in hourly_result.all()
        ]

        return {
            "total_detections": total,
            "unique_species": unique_species,
            "avg_confidence": avg_confidence,
            "species_counts": species_counts,
            "hourly_activity": hourly_activity,
        }

    # -- Private helpers -----------------------------------------------------

    @staticmethod
    def _build_filters(
        *,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        species_code: Optional[str] = None,
        listener_id: Optional[str] = None,
        min_confidence: Optional[float] = None,
    ) -> list:
        """Build a list of SQLAlchemy filter clauses."""
        clauses = []
        if start_time is not None:
            clauses.append(DetectionModel.detected_at >= start_time)
        if end_time is not None:
            clauses.append(DetectionModel.detected_at < end_time)
        if species_code is not None:
            clauses.append(DetectionModel.species_code == species_code)
        if listener_id is not None:
            clauses.append(DetectionModel.listener_id == listener_id)
        if min_confidence is not None:
            clauses.append(DetectionModel.confidence >= min_confidence)
        return clauses
