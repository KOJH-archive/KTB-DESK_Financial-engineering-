"""Intraday lead/lag study on observed flow and futures yield spread changes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import StatisticsError, correlation

from curve_lab.foreign_flow import BOOK_FIELDS, RECONNECT_WARMUP_SECONDS, TENORS, numeric


MINUTE = timedelta(minutes=1)
MAX_STEP_SECONDS = 5
MIN_COVERAGE_SECONDS = 48
FREEZE_SECONDS = 30
MIN_PAIRS = 12


def minute(stamp):
    return stamp.replace(second=0, microsecond=0)


@dataclass(frozen=True)
class Sample:
    stamp: datetime
    spread: float | None
    counters: tuple[int, ...] | None
    books: tuple[tuple, ...]

    @classmethod
    def read(cls, row, stamp):
        legs = [numeric(row.get(f"{tenor}_futures_yield_pct")) for tenor in TENORS]
        spread = (legs[1] - legs[0]) * 100 if all(x is not None for x in legs) else None
        counts = [numeric(row.get(f"{tenor}_foreign_{side}")) for tenor in TENORS for side in ("buy", "sell")]
        valid = all(x is not None and x >= 0 and x.is_integer() for x in counts)
        books_valid = all(str(row.get(f"{tenor}_book_valid")).lower() == "true" for tenor in TENORS)
        books = tuple(tuple(row.get(f"{tenor}_{field}") for field in BOOK_FIELDS) for tenor in TENORS)
        return cls(stamp, spread, tuple(map(int, counts)) if valid and books_valid else None, books)


@dataclass
class MinuteBar:
    stamp: datetime
    segment: int
    close: float
    last: datetime
    seconds: float = 0.0
    net3: int = 0
    net10: int = 0
    change: float | None = None


def frozen_rows(samples):
    """Mark the full flat run of either book, including its first observation."""
    frozen = set()
    for leg in range(len(TENORS)):
        start = 0
        for end in range(1, len(samples) + 1):
            if end < len(samples):
                before, after = samples[end - 1], samples[end]
                step = (after.stamp - before.stamp).total_seconds()
                if before.books[leg] == after.books[leg] and 0 < step <= MAX_STEP_SECONDS:
                    continue
            if (samples[end - 1].stamp - samples[start].stamp).total_seconds() >= FREEZE_SECONDS:
                frozen.update(range(start, end))
            start = end
    return frozen


def completed_bars(samples, now):
    frozen = frozen_rows(samples)
    bars, tainted = {}, set()
    previous = None
    ready_at = None
    segment = 0
    gaps = resets = invalid = 0
    for index, current in enumerate(samples):
        slot = minute(current.stamp)
        if index in frozen or current.spread is None or current.counters is None:
            invalid += index not in frozen
            tainted.add(slot)
            previous = None
            ready_at = None
            segment += 1
            continue
        if previous is not None:
            dt = (current.stamp - previous.stamp).total_seconds()
            counts = tuple(a - b for a, b in zip(current.counters, previous.counters))
            if not 0 < dt <= MAX_STEP_SECONDS or min(counts) < 0:
                gaps += not 0 < dt <= MAX_STEP_SECONDS
                resets += min(counts) < 0
                tainted.update((slot, minute(previous.stamp)))
                previous = None
                segment += 1
        if previous is None:
            ready_at = current.stamp + timedelta(seconds=RECONNECT_WARMUP_SECONDS)
        if previous is None or previous.stamp < ready_at:
            tainted.add(slot)
            previous = current
            continue
        if previous is not None:
            bar = bars.setdefault(slot, MinuteBar(slot, segment, current.spread, current.stamp))
            bar.close, bar.last = current.spread, current.stamp
            bar.seconds += (current.stamp - max(previous.stamp, slot)).total_seconds()
            bar.net3 += counts[0] - counts[1]
            bar.net10 += counts[2] - counts[3]
        previous = current
    finished = {slot: bar for slot, bar in bars.items() if slot not in tainted and slot + MINUTE <= now
                and bar.seconds >= MIN_COVERAGE_SECONDS
                and (slot + MINUTE - bar.last).total_seconds() <= MAX_STEP_SECONDS}
    for slot, bar in finished.items():
        prior = finished.get(slot - MINUTE)
        if prior and prior.segment == bar.segment:
            bar.change = bar.close - prior.close
    return finished, {"frozen_rows": len(frozen), "invalid_rows": invalid, "gaps": gaps,
                      "resets": resets, "excluded_minutes": len({slot for slot in (set(bars) | tainted)
                                                                  if slot + MINUTE <= now and slot not in finished})}


def lead_lag(bars, lags=range(-5, 6)):
    result = []
    for lag in lags:
        buy3, buy10, spread_changes = [], [], []
        for slot, flow in bars.items():
            target_time = slot + lag * MINUTE
            change = bars.get(target_time)
            if change is None or change.change is None:
                continue
            start, end = min(slot, target_time - MINUTE), max(slot, target_time)
            # Every minute between the flow and both spread endpoints must be eligible.
            path = (bars.get(start + i * MINUTE) for i in range((end - start) // MINUTE + 1))
            if any(b is None or b.segment != flow.segment for b in path):
                continue
            buy3.append(flow.net3)
            buy10.append(flow.net10)
            spread_changes.append(change.change)
        count = len(spread_changes)
        coefficients = []
        for series in (buy3, buy10):
            value = None
            if count >= MIN_PAIRS:
                try:
                    value = correlation(series, spread_changes)
                except StatisticsError:
                    pass
            coefficients.append(value)
        result.append((lag, count, *coefficients))
    return result
