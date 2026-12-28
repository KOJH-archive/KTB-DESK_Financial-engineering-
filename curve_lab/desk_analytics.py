"""Indicative KTB futures curve package risk and displayed-depth costs."""
from __future__ import annotations

from math import floor, isfinite
from types import SimpleNamespace

from basis_engine import MULT, TICK, standard_price
from curve_lab.execution import fill_price, ladder, roundtrip_cross
from curve_lab.foreign_flow import numeric


SCENARIOS = (
    ("평행 상승", 5, 5), ("평행 하락", -5, -5),
    ("스티프닝", -5, 5), ("플래트닝", 5, -5),
    ("장기 금리만 상승", 0, 5), ("단기 금리만 상승", 5, 0),
)


def observed_quote(row, tenor):
    if str(row.get(f"{tenor}_book_valid")).lower() != "true":
        return None
    top = [numeric(row.get(f"{tenor}_{field}"))
           for field in ("bid1_price", "ask1_price", "bid1_qty", "ask1_qty")]
    if any(value is None for value in top):
        return None
    bid, ask, bid_size, ask_size = top
    bids = ladder(row, tenor, "bid", bid, bid_size)
    asks = ladder(row, tenor, "ask", ask, ask_size)
    if not bids or not asks or not 0 < bid < ask:
        return None
    return SimpleNamespace(bid=bid, ask=ask, bid_size=bid_size, ask_size=ask_size,
                           bids=bids, asks=asks, unit=MULT)


def nonnegative_cost(value):
    return (float(value) if isinstance(value, (int, float)) and not isinstance(value, bool)
            and isfinite(value) and value >= 0 else None)


def curve_package(row, lots10, direction, costs):
    """Use standard-bond risk, then reprice scenarios from each leg's own mid yield."""
    if type(lots10) is not int or not 1 <= lots10 <= 30 or direction not in (1, -1):
        raise ValueError("invalid curve package size or direction")
    tenors = ("3y", "10y")
    bpvs = [numeric(row.get(f"{tenor}_standard_bpv_krw")) for tenor in tenors]
    yields = [numeric(row.get(f"{tenor}_standard_yield_pct")) for tenor in tenors]
    if any(value is None or value <= 0 for value in bpvs) or any(value is None for value in yields):
        return None
    ratio = bpvs[1] / bpvs[0]
    lots3 = max(1, floor(lots10 * ratio + 0.5))
    quantities = (direction * lots3, -direction * lots10)
    dv3, dv10 = (quantity * dv for quantity, dv in zip(quantities, bpvs))
    parallel = -(dv3 + dv10)
    slope = (dv3 - dv10) / 2

    base = [standard_price(tenor, rate) for tenor, rate in zip(tenors, yields)]
    scenarios = []
    for label, shock3, shock10 in SCENARIOS:
        linear = -dv3 * shock3 - dv10 * shock10
        repriced = sum(q * MULT * (standard_price(tenor, rate + shock / 100) - price)
                       for tenor, q, rate, price, shock in zip(tenors, quantities, yields, base, (shock3, shock10)))
        scenarios.append((label, shock3, shock10, linear, repriced, repriced - linear))

    quotes = [observed_quote(row, tenor) for tenor in tenors]
    fills, crossing, midpoint = [], None, None
    if all(q is not None for q in quotes):
        for q, quantity in zip(quotes, quantities):
            enter, unwind = fill_price(q, quantity), fill_price(q, -quantity)
            fills.append((enter, unwind, roundtrip_cross(q, quantity),
                          sum(size for _, size in (q.asks if quantity > 0 else q.bids))))
        if all(leg[2] is not None for leg in fills):
            crossing = sum(leg[2] for leg in fills)
            midpoint = sum(quantity * (fill[0] - (q.bid + q.ask) / 2) * MULT
                           for quantity, fill, q in zip(quantities, fills, quotes))

    commission, reserve, slip = [nonnegative_cost(costs.get(key)) for key in
                                  ("futures_roundtrip_fee_krw", "package_reserve_krw",
                                   "extra_slippage_ticks_per_future_side")]
    full = None
    if crossing is not None and all(x is not None for x in (commission, reserve, slip)):
        full = crossing + (lots3 + lots10) * (commission + 2 * slip * TICK * MULT) + reserve
    return dict(ratio=ratio, quantities=quantities, bpvs=bpvs, parallel=parallel, slope=slope,
                residual_dv01=dv3 + dv10, scenarios=scenarios, fills=fills,
                crossing=crossing, midpoint_cost=midpoint, full_cost=full,
                crossing_breakeven=crossing / abs(slope) if crossing is not None and slope else None,
                full_breakeven=full / abs(slope) if full is not None and slope else None)
