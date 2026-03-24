"""Property-based tests for the notification service.

Feature: modular-birdnet
- Property 35: Notification rule evaluation
- Property 36: Notification cooldown enforcement
- Property 37: Per-listener notification settings

Validates: Requirements 9.1, 9.3, 9.5, 9.6

Uses Hypothesis to generate random species codes, confidence values,
cooldown periods, and listener configurations, then verifies rule matching,
cooldown enforcement, and per-listener opt-out invariants.
"""

from __future__ import annotations

import time
from unittest.mock import AsyncMock

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from api.notification_service import (
    AppriseNotifier,
    NotificationConfig,
    NotificationRule,
    NotificationService,
)

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Species codes: short uppercase strings
species_code_st = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    min_size=2,
    max_size=6,
)

# Confidence values in valid range [0, 1]
confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

# Min confidence thresholds
min_confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

# Cooldown minutes (positive)
cooldown_st = st.floats(min_value=0.1, max_value=120.0, allow_nan=False, allow_infinity=False)

# Listener IDs
listener_id_st = st.text(min_size=1, max_size=30).filter(lambda s: s.strip())

# Species lists (possibly empty to match all)
species_list_st = st.lists(species_code_st, min_size=0, max_size=10)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_notifier(success: bool = True) -> AppriseNotifier:
    """Create a mock notifier that records calls."""
    notifier = AppriseNotifier.__new__(AppriseNotifier)
    notifier._urls = []
    notifier._apprise = None
    notifier.send = AsyncMock(return_value=success)
    return notifier


def _detection(
    species_code: str = "AMRO",
    confidence: float = 0.9,
    listener_id: str = "listener-01",
) -> dict:
    return dict(
        species_code=species_code,
        common_name=f"Bird {species_code}",
        confidence=confidence,
        listener_id=listener_id,
        detected_at="2024-06-15T10:30:00Z",
    )


# ---------------------------------------------------------------------------
# Property 35: Notification rule evaluation
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=50, deadline=None)
@given(
    species_code=species_code_st,
    confidence=confidence_st,
    rule_species=species_list_st,
    min_confidence=min_confidence_st,
)
@pytest.mark.asyncio
async def test_rule_matches_iff_species_and_confidence_criteria_met(
    species_code,
    confidence,
    rule_species,
    min_confidence,
):
    """Property 35: Notification rule evaluation.

    For any species code and confidence, a detection should match a rule
    if and only if:
    - The species is in the rule's species list (or the list is empty), AND
    - The confidence >= min_confidence.

    **Validates: Requirements 9.1, 9.3**
    """
    species_matches = len(rule_species) == 0 or species_code in rule_species
    confidence_meets = confidence >= min_confidence
    should_match = species_matches and confidence_meets

    rule = NotificationRule(
        species=rule_species,
        min_confidence=min_confidence,
        cooldown_minutes=9999.0,  # large cooldown so only first detection matters
    )
    config = NotificationConfig(
        apprise_urls=["json://localhost"],
        rules=[rule],
        enabled=True,
    )
    notifier = _mock_notifier()
    svc = NotificationService(config, notifier=notifier)

    result = await svc.process_detection(
        _detection(species_code=species_code, confidence=confidence)
    )

    if should_match:
        assert result.sent is True, (
            f"Expected notification sent for species={species_code!r}, "
            f"confidence={confidence}, rule_species={rule_species}, "
            f"min_confidence={min_confidence}"
        )
        assert result.matched_rules >= 1
    else:
        assert result.sent is False, (
            f"Expected no notification for species={species_code!r}, "
            f"confidence={confidence}, rule_species={rule_species}, "
            f"min_confidence={min_confidence}"
        )
        assert result.matched_rules == 0


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_code=species_code_st,
    confidence=confidence_st,
    num_rules=st.integers(min_value=1, max_value=5),
)
@pytest.mark.asyncio
async def test_multiple_matching_rules_all_trigger(
    species_code,
    confidence,
    num_rules,
):
    """Property 35: Notification rule evaluation – multiple rules.

    When multiple rules match a detection (empty species list, confidence=0),
    all matching rules should trigger notifications.

    **Validates: Requirements 9.1, 9.3**
    """
    rules = [
        NotificationRule(species=[], min_confidence=0.0, cooldown_minutes=9999.0)
        for _ in range(num_rules)
    ]
    config = NotificationConfig(
        apprise_urls=["json://localhost"],
        rules=rules,
        enabled=True,
    )
    notifier = _mock_notifier()
    svc = NotificationService(config, notifier=notifier)

    result = await svc.process_detection(
        _detection(species_code=species_code, confidence=confidence)
    )

    assert result.sent is True
    assert result.matched_rules == num_rules
    assert notifier.send.call_count == num_rules


# ---------------------------------------------------------------------------
# Property 36: Notification cooldown enforcement
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_code=species_code_st,
    listener_id=listener_id_st,
    cooldown_minutes=cooldown_st,
    num_detections=st.integers(min_value=2, max_value=8),
)
@pytest.mark.asyncio
async def test_cooldown_blocks_repeat_notifications(
    species_code,
    listener_id,
    cooldown_minutes,
    num_detections,
):
    """Property 36: Notification cooldown enforcement.

    For any sequence of detections for the same species+listener, only the
    first should trigger a notification within the cooldown period. All
    subsequent detections should be skipped.

    **Validates: Requirements 9.5**
    """
    rule = NotificationRule(
        species=[],
        min_confidence=0.0,
        cooldown_minutes=cooldown_minutes,
    )
    config = NotificationConfig(
        apprise_urls=["json://localhost"],
        rules=[rule],
        enabled=True,
    )
    notifier = _mock_notifier()
    svc = NotificationService(config, notifier=notifier)

    detection = _detection(
        species_code=species_code,
        confidence=0.95,
        listener_id=listener_id,
    )

    # First detection should always send
    result_first = await svc.process_detection(detection)
    assert result_first.sent is True, "First detection should always send"
    assert result_first.skipped_cooldown == 0

    # All subsequent detections within cooldown should be blocked
    for i in range(1, num_detections):
        result = await svc.process_detection(detection)
        assert result.sent is False, (
            f"Detection {i+1} should be blocked by cooldown "
            f"(cooldown_minutes={cooldown_minutes})"
        )
        assert result.skipped_cooldown == 1


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_a=species_code_st,
    species_b=species_code_st,
    listener_id=listener_id_st,
)
@pytest.mark.asyncio
async def test_cooldown_is_per_species(
    species_a,
    species_b,
    listener_id,
):
    """Property 36: Notification cooldown enforcement – per-species isolation.

    Cooldown for one species should not block notifications for a different
    species on the same listener.

    **Validates: Requirements 9.5**
    """
    assume(species_a != species_b)

    rule = NotificationRule(
        species=[],
        min_confidence=0.0,
        cooldown_minutes=9999.0,
    )
    config = NotificationConfig(
        apprise_urls=["json://localhost"],
        rules=[rule],
        enabled=True,
    )
    notifier = _mock_notifier()
    svc = NotificationService(config, notifier=notifier)

    result_a = await svc.process_detection(
        _detection(species_code=species_a, listener_id=listener_id)
    )
    assert result_a.sent is True

    # Different species should not be blocked
    result_b = await svc.process_detection(
        _detection(species_code=species_b, listener_id=listener_id)
    )
    assert result_b.sent is True, (
        f"Species {species_b!r} should not be blocked by cooldown for {species_a!r}"
    )


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_code=species_code_st,
    listener_a=listener_id_st,
    listener_b=listener_id_st,
)
@pytest.mark.asyncio
async def test_cooldown_is_per_listener(
    species_code,
    listener_a,
    listener_b,
):
    """Property 36: Notification cooldown enforcement – per-listener isolation.

    Cooldown for one listener should not block notifications for the same
    species on a different listener.

    **Validates: Requirements 9.5**
    """
    assume(listener_a != listener_b)

    rule = NotificationRule(
        species=[],
        min_confidence=0.0,
        cooldown_minutes=9999.0,
    )
    config = NotificationConfig(
        apprise_urls=["json://localhost"],
        rules=[rule],
        enabled=True,
    )
    notifier = _mock_notifier()
    svc = NotificationService(config, notifier=notifier)

    result_a = await svc.process_detection(
        _detection(species_code=species_code, listener_id=listener_a)
    )
    assert result_a.sent is True

    # Different listener should not be blocked
    result_b = await svc.process_detection(
        _detection(species_code=species_code, listener_id=listener_b)
    )
    assert result_b.sent is True, (
        f"Listener {listener_b!r} should not be blocked by cooldown for {listener_a!r}"
    )


# ---------------------------------------------------------------------------
# Property 37: Per-listener notification settings
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=50, deadline=None)
@given(
    species_code=species_code_st,
    confidence=confidence_st,
    listener_id=listener_id_st,
)
@pytest.mark.asyncio
async def test_disabled_listener_never_sends(
    species_code,
    confidence,
    listener_id,
):
    """Property 37: Per-listener notification settings.

    For any detection, if per-listener config has notifications_enabled=False,
    no notification should be sent regardless of rules.

    **Validates: Requirements 9.6**
    """
    # Use a rule that matches everything
    rule = NotificationRule(species=[], min_confidence=0.0, cooldown_minutes=0.0)
    config = NotificationConfig(
        apprise_urls=["json://localhost"],
        rules=[rule],
        enabled=True,
    )
    notifier = _mock_notifier()
    svc = NotificationService(config, notifier=notifier)

    result = await svc.process_detection(
        _detection(
            species_code=species_code,
            confidence=confidence,
            listener_id=listener_id,
        ),
        listener_config={"notifications_enabled": False},
    )

    assert result.sent is False, (
        f"No notification should be sent when listener notifications are disabled "
        f"(species={species_code!r}, confidence={confidence})"
    )
    assert result.error is not None
    assert "disabled" in result.error.lower()
    notifier.send.assert_not_called()


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_code=species_code_st,
    confidence=confidence_st,
    listener_id=listener_id_st,
)
@pytest.mark.asyncio
async def test_enabled_listener_respects_rules(
    species_code,
    confidence,
    listener_id,
):
    """Property 37: Per-listener notification settings – enabled listener.

    When per-listener config has notifications_enabled=True, the detection
    should be evaluated against rules normally (same as no listener config).

    **Validates: Requirements 9.6**
    """
    rule = NotificationRule(species=[], min_confidence=0.0, cooldown_minutes=9999.0)
    config = NotificationConfig(
        apprise_urls=["json://localhost"],
        rules=[rule],
        enabled=True,
    )

    notifier_enabled = _mock_notifier()
    svc_enabled = NotificationService(config, notifier=notifier_enabled)
    result_enabled = await svc_enabled.process_detection(
        _detection(species_code=species_code, confidence=confidence, listener_id=listener_id),
        listener_config={"notifications_enabled": True},
    )

    notifier_default = _mock_notifier()
    svc_default = NotificationService(config, notifier=notifier_default)
    result_default = await svc_default.process_detection(
        _detection(species_code=species_code, confidence=confidence, listener_id=listener_id),
        listener_config=None,
    )

    # Both should behave identically
    assert result_enabled.sent == result_default.sent
    assert result_enabled.matched_rules == result_default.matched_rules
