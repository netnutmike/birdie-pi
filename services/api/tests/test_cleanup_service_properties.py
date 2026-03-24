"""Property-based tests for the cleanup service (disk management).

Feature: modular-birdnet
- Property 24: Automatic data cleanup
- Property 25: Metadata preservation after clip deletion
- Property 26: Retention policy enforcement
- Property 27: Cleanup action logging

Validates: Requirements 5.5, 10.2, 10.3, 10.4, 10.5

Uses Hypothesis to generate random sets of detections with varying ages,
confidence values, and clip sizes, then verifies cleanup invariants.
"""

from __future__ import annotations

import logging
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from api.cleanup_service import CleanupService, RetentionPolicy
from api.database import Base
from api.disk_monitor import DiskMonitor, DiskMonitorConfig, DiskStatus
from api.models import DetectionModel, ListenerModel

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
min_confidence_st = st.floats(min_value=0.01, max_value=0.99, allow_nan=False)
max_age_days_st = st.integers(min_value=1, max_value=365)
clip_size_st = st.integers(min_value=100, max_value=10000)
species_code_st = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=2, max_size=6,
)
common_name_st = st.text(min_size=3, max_size=30).filter(lambda s: s.strip())
scientific_name_st = st.text(min_size=3, max_size=30).filter(lambda s: s.strip())


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _fresh_session():
    """Create a fresh in-memory DB engine + session for each Hypothesis example."""
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    session = factory()
    return eng, session


def _make_listener(session: AsyncSession, lid: str = "listener-01") -> ListenerModel:
    listener = ListenerModel(id=lid, location="test", status="active")
    session.add(listener)
    return listener


def _make_detection(
    session: AsyncSession,
    listener_id: str = "listener-01",
    confidence: float = 0.9,
    detected_at: datetime | None = None,
    audio_clip_path: str | None = "/clips/clip.wav",
    species_code: str = "AMRO",
    common_name: str = "American Robin",
    scientific_name: str = "Turdus migratorius",
) -> DetectionModel:
    det = DetectionModel(
        id=str(uuid.uuid4()),
        listener_id=listener_id,
        species_code=species_code,
        common_name=common_name,
        scientific_name=scientific_name,
        confidence=confidence,
        detected_at=detected_at or datetime.utcnow(),
        start_time=0.0,
        end_time=3.0,
        audio_clip_path=audio_clip_path,
    )
    session.add(det)
    return det


def _make_disk_status(
    status: str = "ok",
    usage_percent: float = 50.0,
    critical_threshold: float = 90.0,
) -> DiskStatus:
    return DiskStatus(
        status=status,
        total_bytes=1_000_000,
        used_bytes=int(1_000_000 * usage_percent / 100),
        free_bytes=int(1_000_000 * (100 - usage_percent) / 100),
        usage_percent=usage_percent,
        clips_bytes=0,
        clips_count=0,
        warning_threshold=80.0,
        critical_threshold=critical_threshold,
    )


# ---------------------------------------------------------------------------
# Property 24: Automatic data cleanup
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    num_clips=st.integers(min_value=2, max_value=8),
    clip_size=clip_size_st,
)
@pytest.mark.asyncio
async def test_cleanup_deletes_until_not_critical(num_clips, clip_size):
    """Property 24: Automatic data cleanup.

    For any set of clips with disk in critical state, cleanup should delete
    clips until disk is no longer critical. After cleanup, the disk monitor
    should report a non-critical status.

    **Validates: Requirements 5.5, 10.2**
    """
    eng, session = await _fresh_session()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            clips_dir = Path(tmpdir) / "clips"
            clips_dir.mkdir()

            _make_listener(session)
            clip_files = []
            for i in range(num_clips):
                f = clips_dir / f"clip_{i}.wav"
                f.write_bytes(b"x" * clip_size)
                _make_detection(
                    session,
                    detected_at=datetime.utcnow() - timedelta(days=num_clips - i),
                    audio_clip_path=str(f),
                )
                clip_files.append(f)
            await session.commit()

            monitor = MagicMock(spec=DiskMonitor)
            # First call: critical. After deleting one clip: ok.
            monitor.check.side_effect = [
                _make_disk_status("critical", 95.0),
                _make_disk_status("ok", 70.0),
            ] + [_make_disk_status("ok", 70.0)] * num_clips

            svc = CleanupService(monitor)
            result = await svc._cleanup_by_threshold(session)

            assert result.clips_deleted >= 1
            assert result.bytes_freed >= clip_size
            # Oldest clip should be deleted first
            assert not clip_files[0].exists(), "Oldest clip should be deleted first"
    finally:
        await session.close()
        await eng.dispose()


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    num_clips=st.integers(min_value=1, max_value=6),
    clip_size=clip_size_st,
)
@pytest.mark.asyncio
async def test_no_cleanup_when_disk_not_critical(num_clips, clip_size):
    """Property 24: Automatic data cleanup – no action when disk is ok.

    When disk is not in critical state, no clips should be deleted.

    **Validates: Requirements 5.5, 10.2**
    """
    eng, session = await _fresh_session()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            clips_dir = Path(tmpdir) / "clips"
            clips_dir.mkdir()

            _make_listener(session)
            clip_files = []
            for i in range(num_clips):
                f = clips_dir / f"clip_{i}.wav"
                f.write_bytes(b"x" * clip_size)
                _make_detection(session, audio_clip_path=str(f))
                clip_files.append(f)
            await session.commit()

            monitor = MagicMock(spec=DiskMonitor)
            monitor.check.return_value = _make_disk_status("ok", 50.0)

            svc = CleanupService(monitor)
            result = await svc._cleanup_by_threshold(session)

            assert result.clips_deleted == 0
            for f in clip_files:
                assert f.exists(), "No clips should be deleted when disk is ok"
    finally:
        await session.close()
        await eng.dispose()


# ---------------------------------------------------------------------------
# Property 25: Metadata preservation after clip deletion
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_code=species_code_st,
    common_name=common_name_st,
    scientific_name=scientific_name_st,
    confidence=st.floats(min_value=0.001, max_value=0.999, allow_nan=False),
    age_days=st.integers(min_value=1, max_value=100),
)
@pytest.mark.asyncio
async def test_metadata_preserved_after_clip_deletion(
    species_code, common_name, scientific_name, confidence, age_days,
):
    """Property 25: Metadata preservation after clip deletion.

    For any detection whose clip is deleted, all detection metadata
    (species, confidence, timestamps) must be preserved in the database
    with audio_clip_path set to null.

    **Validates: Requirements 10.3**
    """
    eng, session = await _fresh_session()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            clips_dir = Path(tmpdir) / "clips"
            clips_dir.mkdir()

            _make_listener(session)

            clip_file = clips_dir / f"clip_{uuid.uuid4().hex[:8]}.wav"
            clip_file.write_bytes(b"x" * 500)

            detected_at = datetime.utcnow() - timedelta(days=age_days)
            det = _make_detection(
                session,
                confidence=confidence,
                detected_at=detected_at,
                audio_clip_path=str(clip_file),
                species_code=species_code,
                common_name=common_name,
                scientific_name=scientific_name,
            )
            det_id = det.id
            await session.commit()

            # Force cleanup via threshold
            monitor = MagicMock(spec=DiskMonitor)
            monitor.check.side_effect = [
                _make_disk_status("critical", 95.0),
                _make_disk_status("ok", 70.0),
            ]

            svc = CleanupService(monitor)
            result = await svc._cleanup_by_threshold(session)

            assert result.clips_deleted == 1

            # Re-fetch from DB and verify all metadata is preserved
            row = (
                await session.execute(
                    select(DetectionModel).where(DetectionModel.id == det_id)
                )
            ).scalar_one()

            assert row.audio_clip_path is None, "audio_clip_path should be nulled"
            assert row.species_code == species_code
            assert row.common_name == common_name
            assert row.scientific_name == scientific_name
            assert float(row.confidence) == pytest.approx(confidence, abs=0.002)
            assert row.listener_id == "listener-01"
            assert row.start_time is not None
            assert row.end_time is not None
            assert row.detected_at is not None
    finally:
        await session.close()
        await eng.dispose()


# ---------------------------------------------------------------------------
# Property 26: Retention policy enforcement
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    max_age_days=max_age_days_st,
    data=st.data(),
)
@pytest.mark.asyncio
async def test_age_retention_only_deletes_old_clips(max_age_days, data):
    """Property 26: Retention policy enforcement – age-based.

    For any retention policy with max_age_days, only clips older than
    max_age_days should be deleted. Recent clips must be preserved.

    **Validates: Requirements 10.5**
    """
    eng, session = await _fresh_session()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            clips_dir = Path(tmpdir) / "clips"
            clips_dir.mkdir()

            _make_listener(session)

            num_old = data.draw(st.integers(min_value=1, max_value=5), label="num_old")
            num_recent = data.draw(st.integers(min_value=1, max_value=5), label="num_recent")

            old_files = []
            recent_files = []

            for i in range(num_old):
                f = clips_dir / f"old_{i}.wav"
                f.write_bytes(b"x" * 200)
                age = data.draw(
                    st.integers(min_value=max_age_days + 1, max_value=max_age_days + 100),
                    label=f"old_age_{i}",
                )
                _make_detection(
                    session,
                    detected_at=datetime.utcnow() - timedelta(days=age),
                    audio_clip_path=str(f),
                )
                old_files.append(f)

            for i in range(num_recent):
                f = clips_dir / f"recent_{i}.wav"
                f.write_bytes(b"x" * 200)
                age = data.draw(
                    st.integers(min_value=0, max_value=max(0, max_age_days - 1)),
                    label=f"recent_age_{i}",
                )
                _make_detection(
                    session,
                    detected_at=datetime.utcnow() - timedelta(days=age),
                    audio_clip_path=str(f),
                )
                recent_files.append(f)

            await session.commit()

            monitor = MagicMock(spec=DiskMonitor)
            policy = RetentionPolicy(max_age_days=max_age_days)
            svc = CleanupService(monitor, retention_policy=policy)
            result = await svc._apply_retention_policies(session)

            assert result.clips_deleted == num_old, (
                f"Expected {num_old} old clips deleted, got {result.clips_deleted}"
            )
            for f in old_files:
                assert not f.exists(), f"Old clip {f.name} should be deleted"
            for f in recent_files:
                assert f.exists(), f"Recent clip {f.name} should be preserved"
    finally:
        await session.close()
        await eng.dispose()


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    min_confidence=min_confidence_st,
    data=st.data(),
)
@pytest.mark.asyncio
async def test_confidence_retention_only_deletes_low_confidence(min_confidence, data):
    """Property 26: Retention policy enforcement – confidence-based.

    For any retention policy with min_confidence, only clips with confidence
    below min_confidence should be deleted. High-confidence clips must be
    preserved.

    **Validates: Requirements 10.5**
    """
    eng, session = await _fresh_session()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            clips_dir = Path(tmpdir) / "clips"
            clips_dir.mkdir()

            _make_listener(session)

            num_low = data.draw(st.integers(min_value=1, max_value=5), label="num_low")
            num_high = data.draw(st.integers(min_value=1, max_value=5), label="num_high")

            low_files = []
            high_files = []

            for i in range(num_low):
                f = clips_dir / f"low_{i}.wav"
                f.write_bytes(b"x" * 200)
                conf = data.draw(
                    st.floats(
                        min_value=0.0,
                        max_value=min_confidence - 0.001,
                        allow_nan=False,
                    ),
                    label=f"low_conf_{i}",
                )
                _make_detection(session, confidence=conf, audio_clip_path=str(f))
                low_files.append(f)

            for i in range(num_high):
                f = clips_dir / f"high_{i}.wav"
                f.write_bytes(b"x" * 200)
                conf = data.draw(
                    st.floats(
                        min_value=min_confidence,
                        max_value=1.0,
                        allow_nan=False,
                    ),
                    label=f"high_conf_{i}",
                )
                _make_detection(session, confidence=conf, audio_clip_path=str(f))
                high_files.append(f)

            await session.commit()

            monitor = MagicMock(spec=DiskMonitor)
            policy = RetentionPolicy(min_confidence=min_confidence)
            svc = CleanupService(monitor, retention_policy=policy)
            result = await svc._apply_retention_policies(session)

            assert result.clips_deleted == num_low, (
                f"Expected {num_low} low-confidence clips deleted, got {result.clips_deleted}"
            )
            for f in low_files:
                assert not f.exists(), f"Low-confidence clip {f.name} should be deleted"
            for f in high_files:
                assert f.exists(), f"High-confidence clip {f.name} should be preserved"
    finally:
        await session.close()
        await eng.dispose()


# ---------------------------------------------------------------------------
# Property 27: Cleanup action logging
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    num_clips=st.integers(min_value=1, max_value=5),
    clip_size=clip_size_st,
)
@pytest.mark.asyncio
async def test_threshold_cleanup_logs_deletion_actions(caplog, num_clips, clip_size):
    """Property 27: Cleanup action logging – threshold cleanup.

    For any cleanup operation that deletes clips via threshold, log entries
    should be produced recording the deletion and summary.

    **Validates: Requirements 10.4**
    """
    eng, session = await _fresh_session()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            clips_dir = Path(tmpdir) / "clips"
            clips_dir.mkdir()

            _make_listener(session)
            for i in range(num_clips):
                f = clips_dir / f"clip_{i}.wav"
                f.write_bytes(b"x" * clip_size)
                _make_detection(
                    session,
                    detected_at=datetime.utcnow() - timedelta(days=num_clips - i),
                    audio_clip_path=str(f),
                )
            await session.commit()

            monitor = MagicMock(spec=DiskMonitor)
            monitor.check.side_effect = [
                _make_disk_status("critical", 95.0),
                _make_disk_status("ok", 70.0),
            ] + [_make_disk_status("ok", 70.0)] * num_clips

            svc = CleanupService(monitor)
            caplog.clear()
            with caplog.at_level(logging.INFO, logger="api.cleanup_service"):
                result = await svc._cleanup_by_threshold(session)

            assert result.clips_deleted >= 1

            # Verify per-clip deletion log
            deleted_logs = [r for r in caplog.records if "Deleted clip" in r.message]
            assert len(deleted_logs) >= 1, "Should log each clip deletion"

            # Verify summary log
            summary_logs = [r for r in caplog.records if "Threshold cleanup" in r.message]
            assert len(summary_logs) == 1, "Should log a threshold cleanup summary"
    finally:
        await session.close()
        await eng.dispose()


@pytest.mark.property_test
@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    max_age_days=st.integers(min_value=1, max_value=30),
    num_old_clips=st.integers(min_value=1, max_value=5),
)
@pytest.mark.asyncio
async def test_retention_cleanup_logs_deletion_actions(caplog, max_age_days, num_old_clips):
    """Property 27: Cleanup action logging – retention cleanup.

    For any retention-based cleanup that deletes clips, log entries should
    be produced recording each deletion and a summary.

    **Validates: Requirements 10.4**
    """
    eng, session = await _fresh_session()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            clips_dir = Path(tmpdir) / "clips"
            clips_dir.mkdir()

            _make_listener(session)
            for i in range(num_old_clips):
                f = clips_dir / f"old_{i}.wav"
                f.write_bytes(b"x" * 300)
                _make_detection(
                    session,
                    detected_at=datetime.utcnow() - timedelta(days=max_age_days + 10 + i),
                    audio_clip_path=str(f),
                )
            await session.commit()

            monitor = MagicMock(spec=DiskMonitor)
            policy = RetentionPolicy(max_age_days=max_age_days)
            svc = CleanupService(monitor, retention_policy=policy)

            caplog.clear()
            with caplog.at_level(logging.INFO, logger="api.cleanup_service"):
                result = await svc._apply_retention_policies(session)

            assert result.clips_deleted == num_old_clips

            # Verify per-clip deletion log
            deleted_logs = [r for r in caplog.records if "Deleted clip" in r.message]
            assert len(deleted_logs) == num_old_clips, (
                f"Expected {num_old_clips} 'Deleted clip' logs, got {len(deleted_logs)}"
            )

            # Verify summary log
            summary_logs = [r for r in caplog.records if "Retention cleanup" in r.message]
            assert len(summary_logs) == 1, "Should log a retention cleanup summary"
    finally:
        await session.close()
        await eng.dispose()
