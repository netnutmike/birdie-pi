"""Cleanup service for automatic disk space management.

Deletes oldest audio clips when disk usage exceeds the critical threshold,
applies retention policies (age, confidence), preserves detection metadata
in the database after clip deletion, and logs all cleanup actions.

Validates: Requirements 5.5, 10.2, 10.3, 10.4, 10.5
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.disk_monitor import DiskMonitor
from api.models import DetectionModel

logger = logging.getLogger(__name__)


@dataclass
class RetentionPolicy:
    """Retention policy configuration.

    Attributes:
        max_age_days: Delete clips older than this many days. None to disable.
        min_confidence: Delete clips below this confidence. None to disable.
    """

    max_age_days: Optional[int] = None
    min_confidence: Optional[float] = None

    def __post_init__(self) -> None:
        if self.max_age_days is not None and self.max_age_days < 0:
            raise ValueError(f"max_age_days must be >= 0, got {self.max_age_days}")
        if self.min_confidence is not None and not (0.0 <= self.min_confidence <= 1.0):
            raise ValueError(
                f"min_confidence must be between 0 and 1, got {self.min_confidence}"
            )


@dataclass
class CleanupResult:
    """Result of a cleanup operation.

    Attributes:
        clips_deleted: Number of audio clips deleted.
        bytes_freed: Total bytes freed by deletion.
        policy_applied: Description of the policy that triggered cleanup.
    """

    clips_deleted: int = 0
    bytes_freed: int = 0
    policy_applied: str = ""


class CleanupService:
    """Manages automatic cleanup of audio clips.

    Accepts a DiskMonitor to check current disk status and an async
    database session to update detection metadata after clip deletion.
    """

    def __init__(
        self,
        disk_monitor: DiskMonitor,
        retention_policy: Optional[RetentionPolicy] = None,
    ) -> None:
        self._disk_monitor = disk_monitor
        self._retention_policy = retention_policy or RetentionPolicy()

    @property
    def disk_monitor(self) -> DiskMonitor:
        return self._disk_monitor

    @property
    def retention_policy(self) -> RetentionPolicy:
        return self._retention_policy

    async def run_cleanup(self, session: AsyncSession) -> CleanupResult:
        """Run all cleanup steps and return combined result.

        1. Apply retention policies (age, confidence).
        2. If disk is still critical, delete oldest clips until below threshold.
        """
        total = CleanupResult()

        # Step 1: retention policies
        retention_result = await self._apply_retention_policies(session)
        total.clips_deleted += retention_result.clips_deleted
        total.bytes_freed += retention_result.bytes_freed

        # Step 2: disk threshold cleanup
        threshold_result = await self._cleanup_by_threshold(session)
        total.clips_deleted += threshold_result.clips_deleted
        total.bytes_freed += threshold_result.bytes_freed

        if total.clips_deleted > 0:
            parts = []
            if retention_result.clips_deleted > 0:
                parts.append(retention_result.policy_applied)
            if threshold_result.clips_deleted > 0:
                parts.append(threshold_result.policy_applied)
            total.policy_applied = "; ".join(parts)
        else:
            total.policy_applied = "no cleanup needed"

        return total

    async def _apply_retention_policies(self, session: AsyncSession) -> CleanupResult:
        """Delete clips that violate retention policies."""
        result = CleanupResult()
        policy = self._retention_policy

        # Age-based retention
        if policy.max_age_days is not None:
            age_result = await self._delete_clips_older_than(session, policy.max_age_days)
            result.clips_deleted += age_result.clips_deleted
            result.bytes_freed += age_result.bytes_freed

        # Confidence-based retention
        if policy.min_confidence is not None:
            conf_result = await self._delete_clips_below_confidence(
                session, policy.min_confidence
            )
            result.clips_deleted += conf_result.clips_deleted
            result.bytes_freed += conf_result.bytes_freed

        if result.clips_deleted > 0:
            parts = []
            if policy.max_age_days is not None:
                parts.append(f"max_age_days={policy.max_age_days}")
            if policy.min_confidence is not None:
                parts.append(f"min_confidence={policy.min_confidence}")
            result.policy_applied = f"retention({', '.join(parts)})"
            logger.info(
                "Retention cleanup: deleted %d clips, freed %d bytes (%s)",
                result.clips_deleted,
                result.bytes_freed,
                result.policy_applied,
            )

        return result

    async def _delete_clips_older_than(
        self, session: AsyncSession, max_age_days: int
    ) -> CleanupResult:
        """Delete audio clips older than max_age_days."""
        cutoff = datetime.utcnow() - timedelta(days=max_age_days)
        stmt = (
            select(DetectionModel)
            .where(DetectionModel.detected_at < cutoff)
            .where(DetectionModel.audio_clip_path.isnot(None))
            .order_by(DetectionModel.detected_at.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        return await self._delete_clips_for_detections(session, rows)

    async def _delete_clips_below_confidence(
        self, session: AsyncSession, min_confidence: float
    ) -> CleanupResult:
        """Delete audio clips with confidence below min_confidence."""
        stmt = (
            select(DetectionModel)
            .where(DetectionModel.confidence < min_confidence)
            .where(DetectionModel.audio_clip_path.isnot(None))
            .order_by(DetectionModel.confidence.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        return await self._delete_clips_for_detections(session, rows)

    async def _cleanup_by_threshold(self, session: AsyncSession) -> CleanupResult:
        """Delete oldest clips until disk usage is below critical threshold."""
        status = self._disk_monitor.check()
        if status.status != "critical":
            return CleanupResult(policy_applied="disk_ok")

        # Fetch all detections with clips, oldest first
        stmt = (
            select(DetectionModel)
            .where(DetectionModel.audio_clip_path.isnot(None))
            .order_by(DetectionModel.detected_at.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()

        clips_deleted = 0
        bytes_freed = 0

        for detection in rows:
            freed = self._remove_clip_file(detection.audio_clip_path)
            detection.audio_clip_path = None
            bytes_freed += freed
            clips_deleted += 1

            await session.flush()

            # Re-check disk status
            new_status = self._disk_monitor.check()
            if new_status.status != "critical":
                break

        if clips_deleted > 0:
            await session.commit()
            logger.info(
                "Threshold cleanup: deleted %d clips, freed %d bytes",
                clips_deleted,
                bytes_freed,
            )

        return CleanupResult(
            clips_deleted=clips_deleted,
            bytes_freed=bytes_freed,
            policy_applied=f"threshold(critical={status.critical_threshold}%)",
        )

    async def _delete_clips_for_detections(
        self, session: AsyncSession, detections: list[DetectionModel]
    ) -> CleanupResult:
        """Delete clip files and null out paths for a list of detections."""
        clips_deleted = 0
        bytes_freed = 0

        for detection in detections:
            freed = self._remove_clip_file(detection.audio_clip_path)
            detection.audio_clip_path = None
            bytes_freed += freed
            clips_deleted += 1

        if clips_deleted > 0:
            await session.commit()

        return CleanupResult(clips_deleted=clips_deleted, bytes_freed=bytes_freed)

    @staticmethod
    def _remove_clip_file(clip_path: Optional[str]) -> int:
        """Remove a clip file from disk and return bytes freed.

        Returns 0 if the file doesn't exist or path is None.
        """
        if not clip_path:
            return 0
        path = Path(clip_path)
        if not path.is_file():
            return 0
        try:
            size = path.stat().st_size
            path.unlink()
            logger.info("Deleted clip: %s (%d bytes)", clip_path, size)
            return size
        except OSError as exc:
            logger.warning("Failed to delete clip %s: %s", clip_path, exc)
            return 0
