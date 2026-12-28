"""Foreign investor flow derived from the master RTD observation log."""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import floor, isfinite
from pathlib import Path

from basis_engine import KST, MULT


TENORS = ("3y", "10y")
PRICE_STEP = 0.02
MAX_GAP_SECONDS = 10
UNCHANGED_SECONDS = 30
RECONNECT_WARMUP_SECONDS = 5
AMOUNT_BANDS = (0, 5, 10, 25, 50, 100)
BOOK_FIELDS = tuple(f"{side}{level}_{field}" for side in ("bid", "ask")
                    for level in range(1, 6) for field in ("price", "qty", "count"))


def numeric(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if isfinite(result) else None


@dataclass
class FlowBucket:
    buy: int = 0
    sell: int = 0
    priced_buy: int = 0
    priced_sell: int = 0
    buy_points: float = 0.0
    sell_points: float = 0.0
    samples: int = 0

    def add(self, buy, sell, price):
        self.buy += buy
        self.sell += sell
        self.samples += 1
        if price is not None:
            self.priced_buy += buy
            self.priced_sell += sell
            self.buy_points += buy * price
            self.sell_points += sell * price

    def values(self):
        gross = self.buy + self.sell
        return {
            "buy": self.buy, "sell": self.sell, "net": self.buy - self.sell,
            "imbalance": (self.buy - self.sell) / gross if gross else None,
            "buy_vwap_proxy": self.buy_points / self.priced_buy if self.priced_buy else None,
            "sell_vwap_proxy": self.sell_points / self.priced_sell if self.priced_sell else None,
            "buy_notional_proxy_krw": self.buy_points * MULT if self.priced_buy else None,
            "sell_notional_proxy_krw": self.sell_points * MULT if self.priced_sell else None,
            "priced_buy": self.priced_buy, "priced_sell": self.priced_sell, "samples": self.samples,
        }


class TenorFlow:
    def __init__(self, tenor):
        self.tenor = tenor
        self.previous = None
        self.fingerprint = None
        self.changed_at = None
        self.stamp = self.price = self.cumulative = None
        self.prices = defaultdict(FlowBucket)
        self.amounts = defaultdict(FlowBucket)
        self.time = {size: defaultdict(FlowBucket) for size in (5, 15, 30)}
        self.skipped = 0
        self.frozen = False
        self.ready_at = None

    def update(self, row, stamp):
        if self.stamp is not None and stamp <= self.stamp:
            return
        self.stamp = stamp
        prefix = self.tenor + "_"
        counts = [numeric(row.get(prefix + key)) for key in ("foreign_buy", "foreign_sell")]
        price = numeric(row.get(prefix + "trade_price"))
        self.price = price if price is not None and price > 0 else None
        valid_counts = all(x is not None and x >= 0 and x.is_integer() for x in counts)
        self.cumulative = tuple(map(int, counts)) if valid_counts else None
        if not valid_counts or str(row.get(prefix + "book_valid")).lower() != "true":
            self.previous = None
            self.ready_at = None
            self.skipped += 1
            return
        state = (*counts, self.price, *(row.get(prefix + k) for k in BOOK_FIELDS))
        if state != self.fingerprint:
            self.changed_at, self.fingerprint = stamp, state
        self.frozen = (stamp - self.changed_at).total_seconds() >= UNCHANGED_SECONDS
        previous = self.previous
        self.previous = None if self.frozen else (stamp, *map(int, counts))
        if self.frozen:
            self.ready_at = None
            self.skipped += 1
            return
        if previous is None:
            self.ready_at = stamp + timedelta(seconds=RECONNECT_WARMUP_SECONDS)
            self.skipped += 1
            return
        prior_stamp, prior_buy, prior_sell = previous
        buy, sell = int(counts[0]) - prior_buy, int(counts[1]) - prior_sell
        if (stamp - prior_stamp).total_seconds() > MAX_GAP_SECONDS or min(buy, sell) < 0:
            self.ready_at = stamp + timedelta(seconds=RECONNECT_WARMUP_SECONDS)
            self.skipped += 1
            return
        if stamp < self.ready_at or prior_stamp < self.ready_at:
            self.skipped += 1
            return
        for width, windows in self.time.items():
            windows[stamp.replace(minute=stamp.minute // width * width, second=0, microsecond=0)].add(
                buy, sell, self.price)
        if self.price is None or not (buy or sell):
            return
        price_bin = floor(self.price / PRICE_STEP + 1e-9)
        self.prices[price_bin].add(buy, sell, self.price)
        for qty, side in ((buy, "buy"), (sell, "sell")):
            if qty:
                amount_eok = qty * self.price * MULT / 100_000_000
                band = max(edge for edge in AMOUNT_BANDS if edge <= amount_eok)
                self.amounts[band].add(qty if side == "buy" else 0, qty if side == "sell" else 0, self.price)

    def profile(self):
        return {"bin_size": PRICE_STEP,
                "bins": [(i * PRICE_STEP, b.buy, b.sell) for i, b in sorted(self.prices.items())],
                "buy_volume": sum(b.buy for b in self.prices.values())}


def amount_label(low):
    index = AMOUNT_BANDS.index(low)
    if index == len(AMOUNT_BANDS) - 1:
        return f"{low}억 이상"
    return f"{low}억 ~ {AMOUNT_BANDS[index + 1]}억 미만"


class MasterFlowLog:
    """Tail complete CSV records and rebuild on date changes or file replacement."""

    def __init__(self, directory):
        from curve_lab.flow_spread import Sample
        self.directory = Path(directory)
        self.sample_type = Sample
        self.samples = []
        self.key = None
        self.offset = 0
        self.header = []
        self.tenors = {tenor: TenorFlow(tenor) for tenor in TENORS}

    def refresh(self, now):
        day = now.astimezone(KST).date()
        path = self.directory / f"master_rtd_{day:%Y%m%d}.csv"
        try:
            stat = path.stat()
        except FileNotFoundError:
            if self.key is None or self.key[0] != path:
                self.__init__(self.directory)
            return False
        key = (path, stat.st_ino, stat.st_dev)
        if self.key != key or stat.st_size < self.offset:
            self.__init__(self.directory)
            self.key = key
        with path.open("rb") as stream:
            stream.seek(self.offset)
            while line := stream.readline():
                if not line.endswith(b"\n"):
                    break
                fields = next(csv.reader([line.decode("utf-8-sig")]))
                self.offset = stream.tell()
                if not self.header:
                    self.header = fields
                    continue
                if len(fields) != len(self.header):
                    continue
                row = dict(zip(self.header, fields))
                try:
                    stamp = datetime.fromisoformat(row.get("timestamp_utc", ""))
                except ValueError:
                    continue
                if stamp.utcoffset() is None or stamp.astimezone(KST).date() != day:
                    continue
                stamp = stamp.astimezone(KST)
                self.samples.append(self.sample_type.read(row, stamp))
                for flow in self.tenors.values():
                    flow.update(row, stamp)
        return True
