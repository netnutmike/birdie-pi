"""Tests for the cleanup service.

Covers:
- Delete oldest clips when disk usage exceeds critical threshold
- Apply retention policies (age, confidence)
- Preserve detection metadata after clip deletion
- Log all cleanup actions

Validates: Requirements 5.5, 10.2, 10.3, 10.4, 10.5
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from api.cleanup_service import CleanupResult, CleanupService, RetentionPolicy
from api.database import Base
from api.disk_monitor import DiskMonitor, DiskMonitorConfig, DiskStatus
from api.models import DetectionModel, ListenerModel


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
async def engine():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as sess:
        yield sess


@pytest.fixture
def clips_dir(tmp_path):
    d = tmp_path / "clips"
    d.mkdir()
    return d


def _make_listener(session: AsyncSession, lid: str = "listener-01") -> ListenerModel:
    listener = ListenerModel(
        id=lid,
        location="test",
        status="active",
    )
    session.add(listener)
    return listener


def _make_detection(
    session: AsyncSession,
    listener_id: str = "listener-01",
    confidence: float = 0.9,
    detected_at: datetime | None = None,
    audio_clip_path: str | None = "/clips/clip.wav",
    spectrogram_path: str | None = None,
) -> DetectionModel:
    det = DetectionModel(
        id=str(uuid.uuid4()),
        listener_id=listener_id,
        species_code="AMRO",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
        confidence=confidence,
        detected_at=detected_at or datetime.utcnow(),
        start_time=0.0,
        end_time=3.0,
        audio_clip_path=audio_clip_path,
        spectrogram_path=spectrogram_path,
    )
    session.add(det)
    return det


def _make_disk_status(status: str = "ok", usage_percent: float = 50.0) -> DiskStatus:
    return DiskStatus(
        status=status,
        total_bytes=1_000_000,
        used_bytes=int(1_000_000 * usage_percent / 100),
        free_bytes=int(1_000_000 * (100 - usage_percent) / 100),
        usage_percent=usage_percent,
        clips_bytes=0,
        clips_count=0,
        warning_threshold=80.0,
        critical_threshold=90.0,
    )


# ---------------------------------------------------------------------------
# RetentionPolicy validation
# ---------------------------------------------------------------------------


class TestRetentionPolicy:
    def test_defaults(self):
        p = RetentionPolicy()
        assert p.max_age_days is None
        assert p.min_confidence is None

    def test_custom_values(self):
        p = RetentionPolicy(max_age_days=30, min_confidence=0.5)
        assert p.max_age_days == 30
        assert p.min_confidence == 0.5

    def test_negative_age_rejected(self):
        with pytest.raises(ValueError, match="max_age_days must be >= 0"):
            RetentionPolicy(max_age_days=-1)

    def test_confidence_below_zero_rejected(self):
        with pytest.raises(ValueError, match="min_confidence must be between 0 and 1"):
            RetentionPolicy(min_confidence=-0.1)

    def test_confidence_above_one_rejected(self):
        with pytest.raises(ValueError, match="min_confidence must be between 0 and 1"):
            RetentionPolicy(min_confidence=1.1)

    def test_zero_age_allowed(self):
        p = RetentionPolicy(max_age_days=0)
        assert p.max_age_days == 0

    def test_boundary_confidence_allowed(self):
        p = RetentionPolicy(min_confidence=0.0)
        assert p.min_confidence == 0.0
        p2 = RetentionPolicy(min_confidence=1.0)
        assert p2.min_confidence == 1.0


# ---------------------------------------------------------------------------
# Threshold-based cleanup
# ---------------------------------------------------------------------------


class TestThresholdCleanup:
    async def test_no_cleanup_when_disk_ok(self, session, clips_dir):
        _make_listener(session)
        clip_file = clips_dir / "clip1.wav"
        clip_file.write_bytes(b"x" * 100)
        _make_detection(session, audio_clip_path=str(clip_file))
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        monitor.check.return_value = _make_disk_status("ok", 50.0)

        svc = CleanupService(monitor)
        result = await svc._cleanup_by_threshold(session)

        assert result.clips_deleted == 0
        assert clip_file.exists()

    async def test_deletes_oldest_clips_when_critical(self, session, clips_dir):
        _make_listener(session)

        old_clip = clips_dir / "old.wav"
        old_clip.write_bytes(b"x" * 500)
        new_clip = clips_dir / "new.wav"
        new_clip.write_bytes(b"y" * 500)

        old_det = _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=10),
            audio_clip_path=str(old_clip),
        )
        new_det = _make_detection(
            session,
            detected_at=datetime.utcnow(),
            audio_clip_path=str(new_clip),
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        # First check: critical, after deleting one clip: ok
        monitor.check.side_effect = [
            _make_disk_status("critical", 95.0),
            _make_disk_status("ok", 70.0),
        ]

        svc = CleanupService(monitor)
        result = await svc._cleanup_by_threshold(session)

        assert result.clips_deleted == 1
        assert result.bytes_freed == 500
        assert not old_clip.exists()
        assert new_clip.exists()

        # Metadata preserved
        await session.refresh(old_det)
        assert old_det.audio_clip_path is None
        assert old_det.common_name == "American Robin"

    async def test_deletes_multiple_clips_until_below_threshold(self, session, clips_dir):
        _make_listener(session)

        clips = []
        for i in range(3):
            f = clips_dir / f"clip{i}.wav"
            f.write_bytes(b"x" * 100)
            det = _make_detection(
                session,
                detected_at=datetime.utcnow() - timedelta(days=3 - i),
                audio_clip_path=str(f),
            )
            clips.append((f, det))
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        monitor.check.side_effect = [
            _make_disk_status("critical", 95.0),
            _make_disk_status("critical", 92.0),
            _make_disk_status("ok", 75.0),
        ]

        svc = CleanupService(monitor)
        result = await svc._cleanup_by_threshold(session)

        assert result.clips_deleted == 2
        assert not clips[0][0].exists()
        assert not clips[1][0].exists()
        assert clips[2][0].exists()


# ---------------------------------------------------------------------------
# Retention policy: age-based
# ---------------------------------------------------------------------------


class TestAgeRetention:
    async def test_deletes_old_clips(self, session, clips_dir):
        _make_listener(session)

        old_clip = clips_dir / "old.wav"
        old_clip.write_bytes(b"x" * 200)
        recent_clip = clips_dir / "recent.wav"
        recent_clip.write_bytes(b"y" * 200)

        old_det = _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=40),
            audio_clip_path=str(old_clip),
        )
        recent_det = _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=5),
            audio_clip_path=str(recent_clip),
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        monitor.check.return_value = _make_disk_status("ok", 50.0)

        policy = RetentionPolicy(max_age_days=30)
        svc = CleanupService(monitor, retention_policy=policy)
        result = await svc._apply_retention_policies(session)

        assert result.clips_deleted == 1
        assert result.bytes_freed == 200
        assert not old_clip.exists()
        assert recent_clip.exists()

        # Metadata preserved
        await session.refresh(old_det)
        assert old_det.audio_clip_path is None
        assert old_det.species_code == "AMRO"

    async def test_no_deletion_when_all_recent(self, session, clips_dir):
        _make_listener(session)

        clip = clips_dir / "recent.wav"
        clip.write_bytes(b"x" * 100)
        _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=1),
            audio_clip_path=str(clip),
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        policy = RetentionPolicy(max_age_days=30)
        svc = CleanupService(monitor, retention_policy=policy)
        result = await svc._apply_retention_policies(session)

        assert result.clips_deleted == 0
        assert clip.exists()


# ---------------------------------------------------------------------------
# Retention policy: confidence-based
# ---------------------------------------------------------------------------


class TestConfidenceRetention:
    async def test_deletes_low_confidence_clips(self, session, clips_dir):
        _make_listener(session)

        low_clip = clips_dir / "low.wav"
        low_clip.write_bytes(b"x" * 150)
        high_clip = clips_dir / "high.wav"
        high_clip.write_bytes(b"y" * 150)

        low_det = _make_detection(
            session, confidence=0.3, audio_clip_path=str(low_clip)
        )
        high_det = _make_detection(
            session, confidence=0.9, audio_clip_path=str(high_clip)
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        policy = RetentionPolicy(min_confidence=0.5)
        svc = CleanupService(monitor, retention_policy=policy)
        result = await svc._apply_retention_policies(session)

        assert result.clips_deleted == 1
        assert result.bytes_freed == 150
        assert not low_clip.exists()
        assert high_clip.exists()

        await session.refresh(low_det)
        assert low_det.audio_clip_path is None
        assert float(low_det.confidence) == pytest.approx(0.3, abs=0.001)  # metadata preserved

    async def test_no_deletion_when_all_above_threshold(self, session, clips_dir):
        _make_listener(session)

        clip = clips_dir / "good.wav"
        clip.write_bytes(b"x" * 100)
        _make_detection(session, confidence=0.8, audio_clip_path=str(clip))
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        policy = RetentionPolicy(min_confidence=0.5)
        svc = CleanupService(monitor, retention_policy=policy)
        result = await svc._apply_retention_policies(session)

        assert result.clips_deleted == 0
        assert clip.exists()


# ---------------------------------------------------------------------------
# Metadata preservation
# ---------------------------------------------------------------------------


class TestMetadataPreservation:
    async def test_detection_metadata_preserved_after_clip_deletion(self, session, clips_dir):
        _make_listener(session)

        clip = clips_dir / "clip.wav"
        clip.write_bytes(b"x" * 100)
        det = _make_detection(
            session,
            confidence=0.85,
            detected_at=datetime(2024, 1, 15, 10, 30),
            audio_clip_path=str(clip),
            spectrogram_path="/spectrograms/spec.png",
        )
        det_id = det.id
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        monitor.check.side_effect = [
            _make_disk_status("critical", 95.0),
            _make_disk_status("ok", 70.0),
        ]

        svc = CleanupService(monitor)
        await svc._cleanup_by_threshold(session)

        # Re-fetch from DB
        row = (
            await session.execute(
                select(DetectionModel).where(DetectionModel.id == det_id)
            )
        ).scalar_one()

        assert row.audio_clip_path is None
        assert row.species_code == "AMRO"
        assert row.common_name == "American Robin"
        assert row.scientific_name == "Turdus migratorius"
        assert float(row.confidence) == pytest.approx(0.85, abs=0.001)
        assert row.listener_id == "listener-01"
        # spectrogram_path is NOT cleared by cleanup
        assert row.spectrogram_path == "/spectrograms/spec.png"


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


class TestCleanupLogging:
    async def test_threshold_cleanup_logs_actions(self, session, clips_dir, caplog):
        _make_listener(session)

        clip = clips_dir / "clip.wav"
        clip.write_bytes(b"x" * 256)
        _make_detection(session, audio_clip_path=str(clip))
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        monitor.check.side_effect = [
            _make_disk_status("critical", 95.0),
            _make_disk_status("ok", 70.0),
        ]

        svc = CleanupService(monitor)
        with caplog.at_level("INFO", logger="api.cleanup_service"):
            await svc._cleanup_by_threshold(session)

        assert any("Deleted clip" in r.message for r in caplog.records)
        assert any("256 bytes" in r.message for r in caplog.records)
        assert any("Threshold cleanup" in r.message for r in caplog.records)

    async def test_retention_cleanup_logs_actions(self, session, clips_dir, caplog):
        _make_listener(session)

        clip = clips_dir / "old.wav"
        clip.write_bytes(b"x" * 128)
        _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=60),
            audio_clip_path=str(clip),
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        policy = RetentionPolicy(max_age_days=30)
        svc = CleanupService(monitor, retention_policy=policy)

        with caplog.at_level("INFO", logger="api.cleanup_service"):
            await svc._apply_retention_policies(session)

        assert any("Deleted clip" in r.message for r in caplog.records)
        assert any("Retention cleanup" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# run_cleanup integration
# ---------------------------------------------------------------------------


class TestRunCleanup:
    async def test_combines_retention_and_threshold(self, session, clips_dir):
        _make_listener(session)

        # Old clip (will be caught by retention)
        old_clip = clips_dir / "old.wav"
        old_clip.write_bytes(b"x" * 100)
        _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=60),
            audio_clip_path=str(old_clip),
        )

        # Recent clip (will be caught by threshold)
        recent_clip = clips_dir / "recent.wav"
        recent_clip.write_bytes(b"y" * 100)
        _make_detection(
            session,
            detected_at=datetime.utcnow(),
            audio_clip_path=str(recent_clip),
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        monitor.check.side_effect = [
            _make_disk_status("critical", 95.0),
            _make_disk_status("ok", 70.0),
        ]

        policy = RetentionPolicy(max_age_days=30)
        svc = CleanupService(monitor, retention_policy=policy)
        result = await svc.run_cleanup(session)

        assert result.clips_deleted == 2
        assert not old_clip.exists()
        assert not recent_clip.exists()

    async def test_no_cleanup_needed(self, session, clips_dir):
        _make_listener(session)

        clip = clips_dir / "clip.wav"
        clip.write_bytes(b"x" * 100)
        _make_detection(
            session,
            detected_at=datetime.utcnow(),
            confidence=0.9,
            audio_clip_path=str(clip),
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        monitor.check.return_value = _make_disk_status("ok", 50.0)

        svc = CleanupService(monitor)
        result = await svc.run_cleanup(session)

        assert result.clips_deleted == 0
        assert result.policy_applied == "no cleanup needed"
        assert clip.exists()


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    async def test_missing_clip_file_handled_gracefully(self, session):
        _make_listener(session)
        det = _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=60),
            audio_clip_path="/nonexistent/clip.wav",
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        policy = RetentionPolicy(max_age_days=30)
        svc = CleanupService(monitor, retention_policy=policy)
        result = await svc._apply_retention_policies(session)

        assert result.clips_deleted == 1
        assert result.bytes_freed == 0

        await session.refresh(det)
        assert det.audio_clip_path is None

    async def test_skips_detections_without_clip_path(self, session):
        _make_listener(session)
        _make_detection(
            session,
            detected_at=datetime.utcnow() - timedelta(days=60),
            audio_clip_path=None,
        )
        await session.commit()

        monitor = MagicMock(spec=DiskMonitor)
        policy = RetentionPolicy(max_age_days=30)
        svc = CleanupService(monitor, retention_policy=policy)
        result = await svc._apply_retention_policies(session)

        assert result.clips_deleted == 0

    def test_remove_clip_file_returns_zero_for_none(self):
        assert CleanupService._remove_clip_file(None) == 0

    def test_remove_clip_file_returns_zero_for_missing(self):
        assert CleanupService._remove_clip_file("/nonexistent/file.wav") == 0

    def test_remove_clip_file_deletes_and_returns_size(self, tmp_path):
        f = tmp_path / "clip.wav"
        f.write_bytes(b"x" * 512)
        freed = CleanupService._remove_clip_file(str(f))
        assert freed == 512
        assert not f.exists()

    async def test_properties_accessible(self):
        config = DiskMonitorConfig(clips_directory="/tmp/clips")
        monitor = DiskMonitor(config)
        policy = RetentionPolicy(max_age_days=7)
        svc = CleanupService(monitor, retention_policy=policy)

        assert svc.disk_monitor is monitor
        assert svc.retention_policy is policy
