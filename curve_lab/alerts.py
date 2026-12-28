"""Stateful, data-gated alerts for KTB basket basis and curve spreads.

Alerts are informational only. Missing/unverified values never trigger an alert.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite


@dataclass(frozen=True)
class AlertConfig:
    rich_ticks: float | None = None
    cheap_ticks: float | None = None
    spread_bp_abs: float | None = None
    cooldown_seconds: float = 30.0


class AlertEngine:
    def __init__(self, config: AlertConfig | None = None):
        self.config = config or AlertConfig()
        self._last: dict[str, datetime] = {}

    @staticmethod
    def _number(value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) else None

    def evaluate(self, *, timestamp, rich_ticks=None, cheap_ticks=None, spread_bp=None, verified=False):
        """Return threshold alerts subject to the configured repeat interval."""
        if not verified:
            return []
        now = timestamp if isinstance(timestamp, datetime) else datetime.now(timezone.utc)
        out = []
        rich, cheap = self._number(rich_ticks), self._number(cheap_ticks)
        if rich is not None and self.config.rich_ticks is not None and rich >= self.config.rich_ticks:
            out.append(self._make("basis_rich", now, rich, self.config.rich_ticks, "3선 고평 참고 틱"))
        if cheap is not None and self.config.cheap_ticks is not None and cheap <= self.config.cheap_ticks:
            out.append(self._make("basis_cheap", now, cheap, self.config.cheap_ticks, "3선 저평 참고 틱"))
        s = self._number(spread_bp)
        if s is not None and self.config.spread_bp_abs is not None and abs(s) >= self.config.spread_bp_abs:
            out.append(self._make("spread_10_3", now, s, self.config.spread_bp_abs, "10−3 참고 bp"))
        return [x for x in out if x is not None]

    def _make(self, key, now, value, threshold, label):
        previous = self._last.get(key)
        if previous is not None and (now - previous).total_seconds() < self.config.cooldown_seconds:
            return None
        self._last[key] = now
        return {"key": key, "label": label, "value": value, "threshold": threshold,
                "timestamp": now.isoformat()}
