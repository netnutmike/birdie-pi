"""Notification service for bird detection alerts.

Integrates with Apprise for multi-platform notifications (email, Slack, Discord, etc.).
Implements notification rule evaluation, cooldown enforcement, and per-listener settings.

Validates: Requirements 9.1, 9.2, 9.3, 9.5, 9.6
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass
class NotificationRule:
    """A rule that determines when to send a notification.

    Attributes:
        species: List of species codes to match. Empty list matches all species.
        min_confidence: Minimum confidence threshold (0.0-1.0).
        cooldown_minutes: Minimum minutes between notifications for the same species.
        channels: Optional list of Apprise URLs for this rule. If empty, uses global URLs.
    """

    species: List[str] = field(default_factory=list)
    min_confidence: float = 0.0
    cooldown_minutes: float = 30.0
    channels: List[str] = field(default_factory=list)


@dataclass
class NotificationConfig:
    """Configuration for the notification service."""

    apprise_urls: List[str] = field(default_factory=list)
    rules: List[NotificationRule] = field(default_factory=list)
    enabled: bool = True


@dataclass
class NotificationResult:
    """Result of a notification attempt."""

    sent: bool
    matched_rules: int = 0
    skipped_cooldown: int = 0
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Apprise abstraction
# ---------------------------------------------------------------------------


class AppriseNotifier:
    """Thin wrapper around Apprise for sending notifications.

    Falls back to a no-op if Apprise is not installed.
    """

    def __init__(self, urls: Optional[List[str]] = None) -> None:
        self._urls = list(urls or [])
        self._apprise = None
        try:
            import apprise

            self._apprise = apprise.Apprise()
            for url in self._urls:
                self._apprise.add(url)
        except ImportError:
            logger.warning("Apprise not installed; notifications will be logged only.")

    @property
    def available(self) -> bool:
        return self._apprise is not None

    async def send(self, title: str, body: str, urls: Optional[List[str]] = None) -> bool:
        """Send a notification.

        Args:
            title: Notification title.
            body: Notification body.
            urls: Optional override URLs. If provided, sends to these instead of default.

        Returns:
            True if notification was sent (or logged), False on error.
        """
        if urls:
            try:
                import apprise

                ap = apprise.Apprise()
                for url in urls:
                    ap.add(url)
                result = await self._send_via(ap, title, body)
                return result
            except ImportError:
                logger.info("Notification (no apprise): %s - %s", title, body)
                return True

        if self._apprise is None:
            logger.info("Notification (no apprise): %s - %s", title, body)
            return True

        return await self._send_via(self._apprise, title, body)

    async def _send_via(self, ap: Any, title: str, body: str) -> bool:
        """Send via an Apprise instance, handling sync/async."""
        try:
            result = ap.notify(title=title, body=body)
            return bool(result)
        except Exception as exc:
            logger.error("Apprise notification failed: %s", exc)
            return False


# ---------------------------------------------------------------------------
# Notification Service
# ---------------------------------------------------------------------------


class NotificationService:
    """Evaluates detection events against notification rules and sends alerts.

    Supports:
    - Configurable rules (species match, confidence threshold)
    - Cooldown periods per species per listener
    - Per-listener notification enable/disable
    """

    def __init__(
        self,
        config: NotificationConfig,
        notifier: Optional[AppriseNotifier] = None,
    ) -> None:
        self._config = config
        self._notifier = notifier or AppriseNotifier(config.apprise_urls)
        # Cooldown tracking: key = (listener_id, species_code), value = timestamp
        self._cooldowns: Dict[tuple, float] = {}

    @property
    def config(self) -> NotificationConfig:
        return self._config

    async def process_detection(
        self,
        detection: Dict[str, Any],
        listener_config: Optional[Dict[str, Any]] = None,
    ) -> NotificationResult:
        """Evaluate a detection against notification rules and send if matched.

        Args:
            detection: Detection data with keys:
                - species_code (str)
                - common_name (str)
                - confidence (float, 0-1)
                - listener_id (str)
                - detected_at (str, optional)
            listener_config: Optional per-listener config dict. If it contains
                ``notifications_enabled: false``, no notifications are sent.

        Returns:
            NotificationResult with send status.
        """
        if not self._config.enabled:
            return NotificationResult(sent=False, error="Notifications disabled")

        # Per-listener opt-out (Requirement 9.6)
        if listener_config and not listener_config.get("notifications_enabled", True):
            return NotificationResult(sent=False, error="Notifications disabled for listener")

        species_code = detection.get("species_code", "")
        confidence = detection.get("confidence", 0.0)
        listener_id = detection.get("listener_id", "")

        matched_rules: List[NotificationRule] = []
        skipped_cooldown = 0

        for rule in self._config.rules:
            if not self._matches_rule(rule, species_code, confidence):
                continue

            # Check cooldown (Requirement 9.5)
            cooldown_key = (listener_id, species_code, id(rule))
            now = time.monotonic()
            last_sent = self._cooldowns.get(cooldown_key)
            if last_sent is not None:
                elapsed_minutes = (now - last_sent) / 60.0
                if elapsed_minutes < rule.cooldown_minutes:
                    skipped_cooldown += 1
                    continue

            matched_rules.append(rule)

        if not matched_rules:
            return NotificationResult(
                sent=False,
                matched_rules=0,
                skipped_cooldown=skipped_cooldown,
            )

        # Build notification message
        common_name = detection.get("common_name", species_code)
        title = f"Bird Detected: {common_name}"
        body = (
            f"{common_name} ({species_code}) detected with "
            f"{confidence:.0%} confidence at listener {listener_id}."
        )

        sent_any = False
        now = time.monotonic()
        for rule in matched_rules:
            urls = rule.channels if rule.channels else None
            success = await self._notifier.send(title, body, urls=urls)
            if success:
                sent_any = True
                cooldown_key = (listener_id, species_code, id(rule))
                self._cooldowns[cooldown_key] = now

        return NotificationResult(
            sent=sent_any,
            matched_rules=len(matched_rules),
            skipped_cooldown=skipped_cooldown,
        )

    def clear_cooldowns(self) -> None:
        """Clear all cooldown tracking data."""
        self._cooldowns.clear()

    @staticmethod
    def _matches_rule(rule: NotificationRule, species_code: str, confidence: float) -> bool:
        """Check if a detection matches a notification rule.

        A rule matches if:
        - The species list is empty (matches all) OR species_code is in the list
        - The confidence meets or exceeds the rule's min_confidence
        """
        if rule.species and species_code not in rule.species:
            return False
        if confidence < rule.min_confidence:
            return False
        return True
