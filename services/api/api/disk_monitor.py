"""Disk space monitor for audio clip storage.

Monitors available disk space on the directory storing audio clips,
calculates space used by clips, and reports status based on configurable
warning and critical thresholds.

Validates: Requirements 10.1
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass
class DiskMonitorConfig:
    """Configuration for the disk space monitor.

    Attributes:
        clips_directory: Path to the directory storing audio clips.
        warning_threshold_percent: Disk usage % that triggers a warning status.
        critical_threshold_percent: Disk usage % that triggers a critical status.
    """

    clips_directory: str = "/data/clips"
    warning_threshold_percent: float = 80.0
    critical_threshold_percent: float = 90.0

    def __post_init__(self) -> None:
        if not (0.0 <= self.warning_threshold_percent <= 100.0):
            raise ValueError(
                f"warning_threshold_percent must be between 0 and 100, "
                f"got {self.warning_threshold_percent}"
            )
        if not (0.0 <= self.critical_threshold_percent <= 100.0):
            raise ValueError(
                f"critical_threshold_percent must be between 0 and 100, "
                f"got {self.critical_threshold_percent}"
            )
        if self.warning_threshold_percent >= self.critical_threshold_percent:
            raise ValueError(
                f"warning_threshold_percent ({self.warning_threshold_percent}) "
                f"must be less than critical_threshold_percent ({self.critical_threshold_percent})"
            )


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class DiskStatus:
    """Result of a disk space check.

    Attributes:
        status: One of "ok", "warning", or "critical".
        total_bytes: Total disk space in bytes.
        used_bytes: Used disk space in bytes.
        free_bytes: Free disk space in bytes.
        usage_percent: Disk usage as a percentage (0-100).
        clips_bytes: Total bytes used by audio clips in the monitored directory.
        clips_count: Number of audio clip files found.
        warning_threshold: The configured warning threshold percentage.
        critical_threshold: The configured critical threshold percentage.
    """

    status: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    usage_percent: float
    clips_bytes: int
    clips_count: int
    warning_threshold: float
    critical_threshold: float


# ---------------------------------------------------------------------------
# Disk Monitor
# ---------------------------------------------------------------------------


class DiskMonitor:
    """Monitors disk space usage for audio clip storage.

    Checks disk space on the configured directory and calculates
    space used by audio clips. Reports status as ok/warning/critical
    based on configurable thresholds.
    """

    def __init__(self, config: DiskMonitorConfig) -> None:
        self._config = config

    @property
    def config(self) -> DiskMonitorConfig:
        return self._config

    def check(self) -> DiskStatus:
        """Perform a disk space check.

        Uses shutil.disk_usage to get filesystem stats and walks the
        clips directory to calculate space used by audio clips.

        Returns:
            DiskStatus with current disk state and status classification.
        """
        import shutil

        clips_path = Path(self._config.clips_directory)

        # Get filesystem-level disk usage
        try:
            usage = shutil.disk_usage(str(clips_path))
            total_bytes = usage.total
            used_bytes = usage.used
            free_bytes = usage.free
        except OSError:
            logger.warning(
                "Cannot read disk usage for %s; reporting zeros", clips_path
            )
            total_bytes = 0
            used_bytes = 0
            free_bytes = 0

        # Calculate usage percentage
        if total_bytes > 0:
            usage_percent = (used_bytes / total_bytes) * 100.0
        else:
            usage_percent = 0.0

        # Calculate space used by audio clips
        clips_bytes, clips_count = self._calculate_clips_usage(clips_path)

        # Determine status
        status = self._classify_status(usage_percent)

        disk_status = DiskStatus(
            status=status,
            total_bytes=total_bytes,
            used_bytes=used_bytes,
            free_bytes=free_bytes,
            usage_percent=round(usage_percent, 2),
            clips_bytes=clips_bytes,
            clips_count=clips_count,
            warning_threshold=self._config.warning_threshold_percent,
            critical_threshold=self._config.critical_threshold_percent,
        )

        if status != "ok":
            logger.warning(
                "Disk status %s: %.1f%% used (%d clips, %d bytes)",
                status,
                usage_percent,
                clips_count,
                clips_bytes,
            )

        return disk_status

    def _classify_status(self, usage_percent: float) -> str:
        """Classify disk usage into ok/warning/critical."""
        if usage_percent >= self._config.critical_threshold_percent:
            return "critical"
        if usage_percent >= self._config.warning_threshold_percent:
            return "warning"
        return "ok"

    @staticmethod
    def _calculate_clips_usage(clips_path: Path) -> tuple[int, int]:
        """Walk the clips directory and sum file sizes.

        Returns:
            Tuple of (total_bytes, file_count).
        """
        total_bytes = 0
        file_count = 0

        if not clips_path.is_dir():
            return 0, 0

        try:
            for entry in clips_path.rglob("*"):
                if entry.is_file():
                    try:
                        total_bytes += entry.stat().st_size
                        file_count += 1
                    except OSError:
                        continue
        except OSError:
            logger.warning("Error scanning clips directory: %s", clips_path)

        return total_bytes, file_count
