"""Stateful, data-gated alerts for KTB basket basis and curve spreads.

Alerts are informational only. Missing/unverified values never trigger an alert.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone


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
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    def evaluate(self, *, timestamp, basis=None, spread_bp=None, verified=False):
        """Return newly crossed alert dictionaries; never infer unavailable data."""
        if not verified:
            return []
        now = timestamp if isinstance(timestamp, datetime) else datetime.now(timezone.utc)
        out = []
        b = self._number(basis)
        if b is not None:
            if self.config.rich_ticks is not None and b >= self.config.rich_ticks:
                out.append(self._make("basis_rich", now, b, self.config.rich_ticks, "고평_basis_ticks"))
            if self.config.cheap_ticks is not None and b <= self.config.cheap_ticks:
                out.append(self._make("basis_cheap", now, b, self.config.cheap_ticks, "저평_basis_ticks"))
        s = self._number(spread_bp)
        if s is not None and self.config.spread_bp_abs is not None and abs(s) >= self.config.spread_bp_abs:
            out.append(self._make("spread_10_3", now, s, self.config.spread_bp_abs, "10-3_spread_bp"))
        return [x for x in out if x is not None]

    def _make(self, key, now, value, threshold, label):
        previous = self._last.get(key)
        if previous is not None and (now - previous).total_seconds() < self.config.cooldown_seconds:
            return None
        self._last[key] = now
        return {"key": key, "label": label, "value": value, "threshold": threshold,
                "timestamp": now.isoformat()}


def select_active_3y_contract(master, as_of):
    """Select the latest listed, not-yet-fixed 3Y contract with exactly 3 bonds.

    The caller must still pass the live contract identity/ISIN validation before use.
    """
    candidates = []
    for code, contract in master.get("contracts", {}).items():
        if contract.get("tenor") != "3y" or len(contract.get("bonds", [])) != 3:
            continue
        listed, fixing = contract.get("listed"), contract.get("fixing_date")
        if listed and fixing and listed <= str(as_of) < fixing:
            candidates.append((listed, code, contract))
    if not candidates:
        return None
    return max(candidates, key=lambda x: x[0])[1:]
