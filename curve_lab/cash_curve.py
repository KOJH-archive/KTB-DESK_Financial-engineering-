"""Observed benchmark curve and conditional, funded single-bond carry/roll."""
from __future__ import annotations

from bisect import bisect_left
from datetime import timedelta
from pathlib import Path

from basis_engine import KST, MULT, age, day, dirty_from_yield, forward_dirty, load_master, n, prices, schedule, yield_from_dirty
from benchmark_roll import RollMonitor, date_cell
from curve_lab.foreign_flow import numeric
from curve_lab.master_pipeline import approved_bindings, mapped_table


TENORS = ("3y", "5y", "10y")


def observed_curve(row):
    yields = {tenor: numeric(row.get(f"cash_{tenor}_yield_pct")) for tenor in TENORS}
    y3, y5, y10 = yields.values()
    line = (5 * y3 + 2 * y10) / 7 if y3 is not None and y10 is not None else None
    return dict(yields=yields, fitted_5y=line,
                weighted_fly=(y5 - line) * 100 if y5 is not None and line is not None else None,
                equal_fly=(2 * y5 - y3 - y10) * 100 if None not in (y3, y5, y10) else None)


class CashInputs:
    def __init__(self, directory):
        self.monitor = RollMonitor(Path(directory) / "cash_curve" / "benchmark_status.json", load_master())

    def verify(self, tables, now):
        try:
            bindings = approved_bindings(tables.get("RTD_Registry"), now)
            rows = mapped_table(tables, "BenchmarkRTD", bindings)
        except (TypeError, ValueError) as error:
            self.monitor.block(error, now)
            return None
        _, quotes, refs = self.monitor.observe(rows, now)
        return (refs, quotes) if refs else None


def cash_node(ref, quote, now):
    age(now, quote["timestamp"], 3)
    if str(quote["firm"]).strip().lower() not in ("true", "1", "1.0"):
        raise ValueError("확정 현물 호가 미확인")
    if any(n(quote[key], 0) <= 0 for key in ("bid_face", "ask_face")):
        raise ValueError("현물 양방향 잔량 없음")
    bond = ref["bond"]
    spot = day(date_cell(quote["spot_settlement"]))
    local = now.astimezone(KST).date()
    if not 0 <= (spot - local).days <= 7:
        raise ValueError("현물 결제일 미확인")
    bid, ask = prices(bond, spot, quote)
    if bid >= ask:
        raise ValueError("현물 가격 호가 역전 또는 잠김")
    return dict(bond=bond, spot=spot, ask=ask,
                mid_yield=yield_from_dirty(bond, spot, (bid + ask) / 2),
                days=(day(bond["maturity"]) - spot).days)


def interpolate(curve, days):
    grid = [x[0] for x in curve]
    i = bisect_left(grid, days)
    if i < len(curve) and grid[i] == days:
        return curve[i][1]
    if i == 0 or i == len(curve):
        return None
    left, right = curve[i - 1], curve[i]
    return left[1] + (right[1] - left[1]) * (days - left[0]) / (right[0] - left[0])


def funded_hold(node, quote, horizon_days, now, curve):
    bond, spot, ask = node["bond"], node["spot"], node["ask"]
    horizon = spot + timedelta(days=horizon_days)
    if horizon >= day(bond["maturity"]):
        raise ValueError("보유 종료일이 만기 이후")
    age(now, quote["funding_timestamp"], 3600)
    if day(date_cell(quote["funding_through"])) < horizon:
        raise ValueError("보유 종료일까지의 RP 미확인")
    haircut = n(quote["haircut_fraction"], 0, 1)
    rate = n(quote["repo_pct"], -20, 100)
    if haircut:
        rate = (1 - haircut) * rate + haircut * n(quote["haircut_funding_pct"], -20, 100)
    _, coupon_dates = schedule(bond, spot)
    reinvest = n(quote["reinvest_pct"], -20, 100) if any(d < horizon for d in coupon_dates) else None
    if reinvest is None and horizon in coupon_dates:
        # A coupon paid at the horizon is a receipt, with zero days of reinvestment.
        reinvest = 0.0
    breakeven = forward_dirty(bond, spot, horizon, ask, rate, reinvest)
    base_yield = yield_from_dirty(bond, spot, ask)
    static_price = dirty_from_yield(bond, horizon, base_yield)
    carry = (static_price - breakeven) * MULT
    rolled_yield = interpolate(curve, node["days"] - horizon_days)
    if rolled_yield is None:
        return carry, None, None
    move = rolled_yield - node["mid_yield"]
    rolled_price = dirty_from_yield(bond, horizon, base_yield + move)
    roll = (rolled_price - static_price) * MULT
    return carry, roll, carry + roll


def carry_rows(verified, horizon_days, now):
    if horizon_days not in (7, 30, 90):
        raise ValueError("unsupported calendar-day horizon")
    if verified is None:
        return [(t, None, None, None, None, "검증 현물 호가·RP 대기") for t in TENORS]
    refs, quotes = verified
    nodes = {}
    for tenor, ref in refs.items():
        try:
            nodes[tenor] = cash_node(ref, quotes[tenor], now)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    common_spot = len({value["spot"] for value in nodes.values()}) == 1
    maturities = [nodes[t]["days"] for t in ("2y", *TENORS) if t in nodes]
    complete = len(maturities) == 4 and all(a < b for a, b in zip(maturities, maturities[1:]))
    curve = sorted((node["days"], node["mid_yield"]) for node in nodes.values()) if complete and common_spot else []
    out = []
    for tenor in TENORS:
        ref = refs.get(tenor, {})
        try:
            if tenor not in nodes:
                raise ValueError("검증 현물 호가 대기")
            quote = quotes[tenor]
            if any(quote.get(key) in (None, "") for key in ("repo_pct", "funding_timestamp", "funding_through", "haircut_fraction")):
                raise ValueError("검증 RP·조달 조건 대기")
            carry, roll, total = funded_hold(nodes[tenor], quote, horizon_days, now, curve)
            note = "동일 커브 가정" if roll is not None else "롤다운용 검증 커브 또는 보간 범위 대기"
            out.append((tenor, ref.get("code"), carry, roll, total, note))
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            out.append((tenor, ref.get("code"), None, None, None, str(error)))
    return out
