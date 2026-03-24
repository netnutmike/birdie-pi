"""Tests for the notification service.

Covers:
- Notification rule evaluation (species match, confidence threshold)
- Cooldown period enforcement per species per listener
- Per-listener notification enable/disable
- Apprise integration (mocked)
- Disabled service behavior

Validates: Requirements 9.1, 9.2, 9.3, 9.5, 9.6
"""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

import pytest

from api.notification_service import (
    AppriseNotifier,
    NotificationConfig,
    NotificationResult,
    NotificationRule,
    NotificationService,
)


# ---- Helpers ----------------------------------------------------------------


def _config(**overrides) -> NotificationConfig:
    defaults = dict(
        apprise_urls=["json://localhost"],
        rules=[
            NotificationRule(
                species=["AMRO", "NOCA"],
                min_confidence=0.8,
                cooldown_minutes=30.0,
            ),
        ],
        enabled=True,
    )
    defaults.update(overrides)
    return NotificationConfig(**defaults)


def _detection(**overrides) -> dict:
    defaults = dict(
        species_code="AMRO",
        common_name="American Robin",
        confidence=0.92,
        listener_id="listener-01",
        detected_at="2024-06-15T10:30:00Z",
    )
    defaults.update(overrides)
    return defaults


def _mock_notifier(success: bool = True) -> AppriseNotifier:
    """Create a mock notifier that records calls."""
    notifier = AppriseNotifier.__new__(AppriseNotifier)
    notifier._urls = []
    notifier._apprise = None
    notifier.send = AsyncMock(return_value=success)
    return notifier


# ---- Rule Evaluation Tests --------------------------------------------------


class TestRuleEvaluation:
    async def test_matching_species_and_confidence_sends(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(_detection(species_code="AMRO", confidence=0.9))

        assert result.sent is True
        assert result.matched_rules == 1
        notifier.send.assert_called_once()

    async def test_non_matching_species_does_not_send(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(_detection(species_code="BLJA", confidence=0.95))

        assert result.sent is False
        assert result.matched_rules == 0
        notifier.send.assert_not_called()

    async def test_below_confidence_does_not_send(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(_detection(species_code="AMRO", confidence=0.5))

        assert result.sent is False
        assert result.matched_rules == 0
        notifier.send.assert_not_called()

    async def test_exact_confidence_threshold_sends(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(_detection(species_code="AMRO", confidence=0.8))

        assert result.sent is True
        assert result.matched_rules == 1

    async def test_empty_species_list_matches_all(self):
        """A rule with empty species list should match any species."""
        config = _config(rules=[
            NotificationRule(species=[], min_confidence=0.7, cooldown_minutes=30.0),
        ])
        notifier = _mock_notifier()
        svc = NotificationService(config, notifier=notifier)
        result = await svc.process_detection(_detection(species_code="ANYTHING", confidence=0.8))

        assert result.sent is True
        assert result.matched_rules == 1

    async def test_multiple_rules_can_match(self):
        config = _config(rules=[
            NotificationRule(species=["AMRO"], min_confidence=0.7, cooldown_minutes=30.0),
            NotificationRule(species=[], min_confidence=0.9, cooldown_minutes=30.0),
        ])
        notifier = _mock_notifier()
        svc = NotificationService(config, notifier=notifier)
        result = await svc.process_detection(_detection(species_code="AMRO", confidence=0.95))

        assert result.sent is True
        assert result.matched_rules == 2
        assert notifier.send.call_count == 2

    async def test_no_rules_means_no_notifications(self):
        config = _config(rules=[])
        notifier = _mock_notifier()
        svc = NotificationService(config, notifier=notifier)
        result = await svc.process_detection(_detection())

        assert result.sent is False
        assert result.matched_rules == 0


# ---- Cooldown Enforcement Tests ---------------------------------------------


class TestCooldownEnforcement:
    async def test_first_detection_always_sends(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(_detection())

        assert result.sent is True
        assert result.skipped_cooldown == 0

    async def test_second_detection_within_cooldown_blocked(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)

        # First detection sends
        result1 = await svc.process_detection(_detection())
        assert result1.sent is True

        # Second detection within cooldown is blocked
        result2 = await svc.process_detection(_detection())
        assert result2.sent is False
        assert result2.skipped_cooldown == 1

    async def test_detection_after_cooldown_sends(self):
        config = _config(rules=[
            NotificationRule(species=["AMRO"], min_confidence=0.8, cooldown_minutes=0.001),
        ])
        notifier = _mock_notifier()
        svc = NotificationService(config, notifier=notifier)

        result1 = await svc.process_detection(_detection())
        assert result1.sent is True

        # Manually expire the cooldown
        for key in svc._cooldowns:
            svc._cooldowns[key] = time.monotonic() - 120.0

        result2 = await svc.process_detection(_detection())
        assert result2.sent is True

    async def test_cooldown_is_per_species(self):
        """Cooldown for AMRO should not block NOCA."""
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)

        result1 = await svc.process_detection(_detection(species_code="AMRO"))
        assert result1.sent is True

        result2 = await svc.process_detection(_detection(species_code="NOCA"))
        assert result2.sent is True

    async def test_cooldown_is_per_listener(self):
        """Cooldown for listener-01 should not block listener-02."""
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)

        result1 = await svc.process_detection(_detection(listener_id="listener-01"))
        assert result1.sent is True

        result2 = await svc.process_detection(_detection(listener_id="listener-02"))
        assert result2.sent is True

    async def test_clear_cooldowns(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)

        await svc.process_detection(_detection())
        svc.clear_cooldowns()

        result = await svc.process_detection(_detection())
        assert result.sent is True


# ---- Per-Listener Settings Tests --------------------------------------------


class TestPerListenerSettings:
    async def test_listener_notifications_disabled(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(
            _detection(),
            listener_config={"notifications_enabled": False},
        )

        assert result.sent is False
        assert "disabled for listener" in result.error
        notifier.send.assert_not_called()

    async def test_listener_notifications_enabled(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(
            _detection(),
            listener_config={"notifications_enabled": True},
        )

        assert result.sent is True

    async def test_no_listener_config_defaults_to_enabled(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(_detection(), listener_config=None)

        assert result.sent is True

    async def test_listener_config_without_key_defaults_to_enabled(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(
            _detection(),
            listener_config={"some_other_setting": "value"},
        )

        assert result.sent is True


# ---- Service Disabled Tests -------------------------------------------------


class TestServiceDisabled:
    async def test_disabled_service_does_not_send(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(enabled=False), notifier=notifier)
        result = await svc.process_detection(_detection())

        assert result.sent is False
        assert "disabled" in result.error
        notifier.send.assert_not_called()


# ---- Notifier Send Failure Tests --------------------------------------------


class TestNotifierFailure:
    async def test_send_failure_returns_not_sent(self):
        notifier = _mock_notifier(success=False)
        svc = NotificationService(_config(), notifier=notifier)
        result = await svc.process_detection(_detection())

        assert result.sent is False
        assert result.matched_rules == 1


# ---- Rule Channel Override Tests --------------------------------------------


class TestRuleChannels:
    async def test_rule_specific_channels_passed_to_notifier(self):
        config = _config(rules=[
            NotificationRule(
                species=["AMRO"],
                min_confidence=0.8,
                cooldown_minutes=30.0,
                channels=["slack://token/channel"],
            ),
        ])
        notifier = _mock_notifier()
        svc = NotificationService(config, notifier=notifier)
        await svc.process_detection(_detection())

        notifier.send.assert_called_once()
        call_kwargs = notifier.send.call_args
        assert call_kwargs.kwargs.get("urls") == ["slack://token/channel"]

    async def test_empty_channels_uses_global(self):
        config = _config(rules=[
            NotificationRule(
                species=["AMRO"],
                min_confidence=0.8,
                cooldown_minutes=30.0,
                channels=[],
            ),
        ])
        notifier = _mock_notifier()
        svc = NotificationService(config, notifier=notifier)
        await svc.process_detection(_detection())

        notifier.send.assert_called_once()
        call_kwargs = notifier.send.call_args
        assert call_kwargs.kwargs.get("urls") is None


# ---- Notification Message Content Tests -------------------------------------


class TestMessageContent:
    async def test_notification_includes_species_name(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        await svc.process_detection(_detection(common_name="American Robin"))

        call_args = notifier.send.call_args
        title = call_args.args[0] if call_args.args else call_args.kwargs.get("title", "")
        body = call_args.args[1] if len(call_args.args) > 1 else call_args.kwargs.get("body", "")
        assert "American Robin" in title
        assert "American Robin" in body

    async def test_notification_includes_confidence(self):
        notifier = _mock_notifier()
        svc = NotificationService(_config(), notifier=notifier)
        await svc.process_detection(_detection(confidence=0.92))

        call_args = notifier.send.call_args
        body = call_args.args[1] if len(call_args.args) > 1 else call_args.kwargs.get("body", "")
        assert "92%" in body


# ---- AppriseNotifier Tests -------------------------------------------------


class TestAppriseNotifier:
    async def test_notifier_without_apprise_logs(self):
        """When Apprise is not available, send should still return True (logged)."""
        with patch.dict("sys.modules", {"apprise": None}):
            notifier = AppriseNotifier.__new__(AppriseNotifier)
            notifier._urls = []
            notifier._apprise = None
            result = await notifier.send("Test", "Body")
            assert result is True

    def test_available_false_without_apprise(self):
        notifier = AppriseNotifier.__new__(AppriseNotifier)
        notifier._apprise = None
        assert notifier.available is False


# ---- Matches Rule Static Method Tests ---------------------------------------


class TestMatchesRule:
    def test_matches_species_and_confidence(self):
        rule = NotificationRule(species=["AMRO"], min_confidence=0.8)
        assert NotificationService._matches_rule(rule, "AMRO", 0.9) is True

    def test_no_match_wrong_species(self):
        rule = NotificationRule(species=["AMRO"], min_confidence=0.8)
        assert NotificationService._matches_rule(rule, "BLJA", 0.9) is False

    def test_no_match_low_confidence(self):
        rule = NotificationRule(species=["AMRO"], min_confidence=0.8)
        assert NotificationService._matches_rule(rule, "AMRO", 0.5) is False

    def test_empty_species_matches_all(self):
        rule = NotificationRule(species=[], min_confidence=0.5)
        assert NotificationService._matches_rule(rule, "ANYTHING", 0.6) is True

    def test_exact_confidence_matches(self):
        rule = NotificationRule(species=["AMRO"], min_confidence=0.8)
        assert NotificationService._matches_rule(rule, "AMRO", 0.8) is True

    def test_just_below_confidence_no_match(self):
        rule = NotificationRule(species=["AMRO"], min_confidence=0.8)
        assert NotificationService._matches_rule(rule, "AMRO", 0.7999) is False
