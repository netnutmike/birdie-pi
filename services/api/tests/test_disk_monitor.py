"""Tests for the disk space monitor.

Covers:
- Disk status classification (ok, warning, critical)
- Audio clip space calculation
- Threshold configuration and validation
- Edge cases (empty directory, missing directory, zero-size disk)

Validates: Requirements 10.1
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from api.disk_monitor import DiskMonitor, DiskMonitorConfig, DiskStatus


# ---- Config Validation Tests ------------------------------------------------


class TestDiskMonitorConfig:
    def test_default_config(self):
        config = DiskMonitorConfig()
        assert config.clips_directory == "/data/clips"
        assert config.warning_threshold_percent == 80.0
        assert config.critical_threshold_percent == 90.0

    def test_custom_config(self):
        config = DiskMonitorConfig(
            clips_directory="/tmp/clips",
            warning_threshold_percent=70.0,
            critical_threshold_percent=85.0,
        )
        assert config.clips_directory == "/tmp/clips"
        assert config.warning_threshold_percent == 70.0
        assert config.critical_threshold_percent == 85.0

    def test_warning_must_be_less_than_critical(self):
        with pytest.raises(ValueError, match="must be less than"):
            DiskMonitorConfig(
                warning_threshold_percent=90.0,
                critical_threshold_percent=80.0,
            )

    def test_equal_thresholds_rejected(self):
        with pytest.raises(ValueError, match="must be less than"):
            DiskMonitorConfig(
                warning_threshold_percent=80.0,
                critical_threshold_percent=80.0,
            )

    def test_warning_below_zero_rejected(self):
        with pytest.raises(ValueError, match="warning_threshold_percent must be between"):
            DiskMonitorConfig(warning_threshold_percent=-1.0)

    def test_warning_above_100_rejected(self):
        with pytest.raises(ValueError, match="warning_threshold_percent must be between"):
            DiskMonitorConfig(warning_threshold_percent=101.0)

    def test_critical_below_zero_rejected(self):
        with pytest.raises(ValueError, match="critical_threshold_percent must be between"):
            DiskMonitorConfig(critical_threshold_percent=-1.0)

    def test_critical_above_100_rejected(self):
        with pytest.raises(ValueError, match="critical_threshold_percent must be between"):
            DiskMonitorConfig(
                warning_threshold_percent=0.0,
                critical_threshold_percent=101.0,
            )


# ---- Status Classification Tests -------------------------------------------


class TestStatusClassification:
    def setup_method(self):
        self.config = DiskMonitorConfig(
            clips_directory="/tmp/test_clips",
            warning_threshold_percent=80.0,
            critical_threshold_percent=90.0,
        )
        self.monitor = DiskMonitor(self.config)

    def test_ok_status(self):
        assert self.monitor._classify_status(50.0) == "ok"

    def test_ok_just_below_warning(self):
        assert self.monitor._classify_status(79.99) == "ok"

    def test_warning_at_threshold(self):
        assert self.monitor._classify_status(80.0) == "warning"

    def test_warning_between_thresholds(self):
        assert self.monitor._classify_status(85.0) == "warning"

    def test_warning_just_below_critical(self):
        assert self.monitor._classify_status(89.99) == "warning"

    def test_critical_at_threshold(self):
        assert self.monitor._classify_status(90.0) == "critical"

    def test_critical_above_threshold(self):
        assert self.monitor._classify_status(99.0) == "critical"

    def test_zero_usage(self):
        assert self.monitor._classify_status(0.0) == "ok"

    def test_full_disk(self):
        assert self.monitor._classify_status(100.0) == "critical"


# ---- Clips Usage Calculation Tests ------------------------------------------


class TestClipsUsageCalculation:
    def test_empty_directory(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()
        total, count = DiskMonitor._calculate_clips_usage(clips_dir)
        assert total == 0
        assert count == 0

    def test_nonexistent_directory(self, tmp_path):
        clips_dir = tmp_path / "nonexistent"
        total, count = DiskMonitor._calculate_clips_usage(clips_dir)
        assert total == 0
        assert count == 0

    def test_single_file(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()
        f = clips_dir / "clip1.wav"
        f.write_bytes(b"x" * 1000)

        total, count = DiskMonitor._calculate_clips_usage(clips_dir)
        assert total == 1000
        assert count == 1

    def test_multiple_files(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()
        (clips_dir / "clip1.wav").write_bytes(b"x" * 500)
        (clips_dir / "clip2.wav").write_bytes(b"y" * 300)
        (clips_dir / "clip3.mp3").write_bytes(b"z" * 200)

        total, count = DiskMonitor._calculate_clips_usage(clips_dir)
        assert total == 1000
        assert count == 3

    def test_nested_directories(self, tmp_path):
        clips_dir = tmp_path / "clips"
        sub = clips_dir / "2024" / "01"
        sub.mkdir(parents=True)
        (sub / "clip1.wav").write_bytes(b"a" * 400)
        (clips_dir / "clip2.wav").write_bytes(b"b" * 600)

        total, count = DiskMonitor._calculate_clips_usage(clips_dir)
        assert total == 1000
        assert count == 2


# ---- Full Check Tests -------------------------------------------------------


class TestDiskCheck:
    def _make_disk_usage(self, total, used, free):
        """Create a mock disk_usage result."""
        result = MagicMock()
        result.total = total
        result.used = used
        result.free = free
        return result

    def test_ok_status_check(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()
        (clips_dir / "clip.wav").write_bytes(b"x" * 100)

        config = DiskMonitorConfig(
            clips_directory=str(clips_dir),
            warning_threshold_percent=80.0,
            critical_threshold_percent=90.0,
        )
        monitor = DiskMonitor(config)

        # Mock disk_usage to return 50% usage
        mock_usage = self._make_disk_usage(total=1000000, used=500000, free=500000)
        with patch("shutil.disk_usage", return_value=mock_usage):
            status = monitor.check()

        assert status.status == "ok"
        assert status.total_bytes == 1000000
        assert status.used_bytes == 500000
        assert status.free_bytes == 500000
        assert status.usage_percent == 50.0
        assert status.clips_bytes == 100
        assert status.clips_count == 1
        assert status.warning_threshold == 80.0
        assert status.critical_threshold == 90.0

    def test_warning_status_check(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()

        config = DiskMonitorConfig(
            clips_directory=str(clips_dir),
            warning_threshold_percent=80.0,
            critical_threshold_percent=90.0,
        )
        monitor = DiskMonitor(config)

        mock_usage = self._make_disk_usage(total=1000000, used=850000, free=150000)
        with patch("shutil.disk_usage", return_value=mock_usage):
            status = monitor.check()

        assert status.status == "warning"
        assert status.usage_percent == 85.0

    def test_critical_status_check(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()

        config = DiskMonitorConfig(
            clips_directory=str(clips_dir),
            warning_threshold_percent=80.0,
            critical_threshold_percent=90.0,
        )
        monitor = DiskMonitor(config)

        mock_usage = self._make_disk_usage(total=1000000, used=950000, free=50000)
        with patch("shutil.disk_usage", return_value=mock_usage):
            status = monitor.check()

        assert status.status == "critical"
        assert status.usage_percent == 95.0

    def test_zero_total_disk(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()

        config = DiskMonitorConfig(
            clips_directory=str(clips_dir),
            warning_threshold_percent=80.0,
            critical_threshold_percent=90.0,
        )
        monitor = DiskMonitor(config)

        mock_usage = self._make_disk_usage(total=0, used=0, free=0)
        with patch("shutil.disk_usage", return_value=mock_usage):
            status = monitor.check()

        assert status.status == "ok"
        assert status.usage_percent == 0.0

    def test_disk_usage_os_error(self, tmp_path):
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()

        config = DiskMonitorConfig(
            clips_directory=str(clips_dir),
            warning_threshold_percent=80.0,
            critical_threshold_percent=90.0,
        )
        monitor = DiskMonitor(config)

        with patch("shutil.disk_usage", side_effect=OSError("disk error")):
            status = monitor.check()

        assert status.status == "ok"
        assert status.total_bytes == 0
        assert status.used_bytes == 0
        assert status.free_bytes == 0

    def test_config_property(self):
        config = DiskMonitorConfig(
            clips_directory="/tmp/clips",
            warning_threshold_percent=75.0,
            critical_threshold_percent=95.0,
        )
        monitor = DiskMonitor(config)
        assert monitor.config is config
