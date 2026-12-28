"""Normalize one read-only Excel cycle and publish compatible Curve Lab inputs."""
from __future__ import annotations

import argparse
import csv
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from math import isclose
from pathlib import Path
from uuid import uuid4

from basis_engine import KST, MULT, TICK, age, day, dt, load_master, n, prices
from basis_rtd_collector import combine_benchmark_rows, excel_date, normalize_hedges
from benchmark_roll import RollMonitor, atomic_json, fingerprint
from curve_lab.carry import basket_metrics
from curve_lab.feed import MASTER_EXTENDED_SOURCE as SOURCE, contract_master_version
from curve_lab.master_rtd import ALIASES, MasterLog, MasterReader, number
from curve_lab.master_schema import INPUT_FIELDS, REGISTRY_FIELDS, column_name, registry_key

SOURCE_TIMES = {"reference_timestamp", "timestamp", "funding_timestamp"}
INDICATIVE_FIELDS = ("trade_price", "standard_yield_pct", "standard_bpv_krw", "book_valid",
                     "mid", "spread", "obi", "weighted_obi", "count_imbalance", "microprice")
EXPECTED_UNITS = {"coupon_pct": "%", "repo_pct": "%", "haircut_funding_pct": "%",
                  "short_proceeds_pct": "%", "borrow_fee_pct": "%", "reinvest_pct": "%",
                  "haircut_fraction": "fraction", "bid_face": "KRW_face", "ask_face": "KRW_face",
                  "borrow_face": "KRW_face", "tick_size": "price_pt", "multiplier": "KRW_per_pt",
                  "bid": "quote_kind", "ask": "quote_kind"}


def present(value):
    return value is not None and str(value).strip() != ""


def table_rows(table, fields):
    if not table or tuple(table[0]) != fields:
        raise ValueError("sheet header mismatch")
    rows = [row for row in table[1:] if any(present(value) for value in row)]
    if any(len(row) != len(fields) for row in rows):
        raise ValueError("row width mismatch")
    return rows


def approved_bindings(table, observed):
    bindings = {}
    seen = set()
    for values in table_rows(table, REGISTRY_FIELDS):
        record = dict(zip(REGISTRY_FIELDS, values))
        key = record["logical_key"]
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError("missing or duplicate registry key")
        seen.add(key)
        if record["validation_status"] != "VERIFIED":
            continue
        sheet = record["sheet"]
        fields = INPUT_FIELDS.get(sheet, ())
        matches = [i for i, field in enumerate(fields, 1) if registry_key(sheet, field) == key]
        if not matches or record["cell"] != f"{column_name(matches[0])}2":
            raise ValueError(f"verified cell mismatch: {key}")
        if not all(present(record[k]) for k in ("vendor", "field_id", "symbol_or_alias", "unit", "last_verified_at")):
            raise ValueError(f"incomplete verified mapping: {key}")
        field = fields[matches[0] - 1]
        unit = EXPECTED_UNITS.get(field)
        if field in SOURCE_TIMES:
            unit = "ISO8601_TZ"
        elif field.endswith("_price"):
            unit = "price_pt"
        elif field.endswith("_qty"):
            unit = "contracts"
        elif field.endswith("_count"):
            unit = "orders"
        if unit and record["unit"] != unit:
            raise ValueError(f"invalid mapping unit: {key}; expected {unit}")
        if dt(record["last_verified_at"]) > observed:
            raise ValueError(f"future registry verification: {key}")
        bindings[key] = record
    return bindings


def mapped_table(tables, name, bindings):
    fields = INPUT_FIELDS[name]
    if name not in tables:
        return [fields]
    rows = table_rows(tables[name], fields)
    allowed = [key in {"tenor", "alias"} or registry_key(name, key) in bindings for key in fields]
    # A tenor/alias template row by itself never becomes a market observation.
    normalized = [fields]
    for row in rows:
        if not any(present(value) and key not in {"tenor", "alias"} for key, value in zip(fields, row)):
            continue
        values = [value if approved else None for value, approved in zip(row, allowed)]
        for index, key in enumerate(fields):
            if key in SOURCE_TIMES and present(values[index]):
                try:
                    values[index] = dt(values[index]).isoformat()
                except (ValueError, TypeError):
                    values[index] = None
        normalized.append(values)
    return normalized


def official_contract(row, master, observed):
    tenor = row["tenor"]
    code = row["contract"]
    contract = master["contracts"][code]
    local = observed.astimezone(KST).date()
    if (contract["tenor"] != tenor or row["alias"] != ALIASES[tenor]
            or not day(contract["listed"]) <= local < day(contract["fixing_date"])
            or excel_date(row["fixing_date"]) != contract["fixing_date"]
            or excel_date(row["settlement_date"]) != contract["settlement_date"]):
        raise ValueError("contract, tenor, alias or official dates mismatch")
    if (not present(contract["official_source"]) or dt(contract["verified_at"]) > observed
            or not local <= day(contract["verified_through"])
            or not contract["bonds"] or len(set(contract["bonds"])) != len(contract["bonds"])
            or any(bond not in master["bonds"] for bond in contract["bonds"])):
        raise ValueError("official contract/basket review missing or expired")
    if n(row["tick_size"]) != n(contract["tick_size"]) or n(row["multiplier"]) != n(contract["multiplier"]):
        raise ValueError("official contract tick or multiplier mismatch")
    if n(row["tick_size"]) != TICK or n(row["multiplier"]) != MULT:
        raise ValueError("contract units unsupported by the research engine")
    return code


def futures_book(row, master, observed):
    contract = official_contract(row, master, observed)
    stamp = dt(row["timestamp"])
    age(observed, stamp, 3)
    if row["session"] != "OPEN" or str(row["firm"]).lower() not in {"true", "1", "1.0"}:
        raise ValueError("market session or firm book unavailable")
    out = {"contract": contract, "book_time": stamp.isoformat(), "book_firm": True}
    for side in ("bid", "ask"):
        levels = []
        for level in range(1, 6):
            key = f"{side}{level}"
            price = n(row[f"{key}_price"], TICK)
            qty = number(row[f"{key}_qty"], integer=True)
            count = number(row[f"{key}_count"], integer=True)
            if qty is None or count is None or not isclose(price / TICK, round(price / TICK), abs_tol=1e-7, rel_tol=0):
                raise ValueError("invalid depth, count or price grid")
            levels.append(price)
            out.update({f"{key}_price": price, f"{key}_qty": qty, f"{key}_count": count})
        if any((a <= b if side == "bid" else a >= b) for a, b in zip(levels, levels[1:])):
            raise ValueError("nonmonotonic depth")
        if out[f"{side}1_qty"] <= 0:
            raise ValueError("empty top of book")
        out[f"best_{side}"] = levels[0]
    if out["best_bid"] >= out["best_ask"]:
        raise ValueError("locked or crossed futures book")
    for side in ("bid", "ask"):
        out[f"{side}_depth"] = sum(out[f"{side}{i}_qty"] for i in range(1, 6))
    bid, ask = out["best_bid"], out["best_ask"]
    bq, aq = out["bid1_qty"], out["ask1_qty"]
    b, a = out["bid_depth"], out["ask_depth"]
    wb, wa = (sum(out[f"{side}{i}_qty"]*weight for i, weight in enumerate((1,.8,.6,.4,.2),1))
              for side in ("bid", "ask"))
    out.update(book_valid=True,mid=(bid+ask)/2,spread=ask-bid,obi=(b-a)/(b+a),
               weighted_obi=(wb-wa)/(wb+wa),microprice=(ask*bq+bid*aq)/(bq+aq))
    return out


class MasterPipeline:
    def __init__(self, master, directory):
        self.master = master
        self.master_version = contract_master_version(master)
        directory = Path(directory)
        self.archive = directory / "benchmark_versions"
        self.roll = RollMonitor(directory / "benchmark_status.json", master)
        self.pending = {}

    def reset(self, reason, observed):
        self.pending.clear()
        self.roll.block(reason, observed)

    def validate(self, raw, tables, observed):
        cycle = uuid4().hex
        at = observed.isoformat()
        row = {**raw, "source": SOURCE, "timestamp_utc": at, "observed_ts": at,
               "observation_ts": raw["timestamp_utc"], "cycle_id": cycle,
               "verification": "EXTENDED_VALIDATION", "mapping_version": "",
               "contract_master_version": self.master_version}
        quality = {}
        for tenor in ALIASES:
            # Legacy alias quotes remain available in the separate observation CSV.
            for key in row:
                if key.startswith(tenor + "_") and ("_bid" in key or "_ask" in key or "_best_" in key):
                    row[key] = None
            for field in INDICATIVE_FIELDS:
                key = f"{tenor}_{field}"
                row[f"observation_{key}"] = row[key]
                row[key] = None
            row.update({f"{tenor}_bid_depth": None, f"{tenor}_ask_depth": None})
        try:
            bindings = approved_bindings(tables.get("RTD_Registry"), observed)
            quality["RTD_Registry"] = "VERIFIED_FIELDS_PRESENT" if bindings else "MISSING"
            row["mapping_version"] = fingerprint({key: {k: str(v) for k, v in item.items()}
                                                  for key, item in bindings.items()})
        except (ValueError, TypeError) as error:
            self.reset(error, observed)
            return row, [], {"RTD_Registry": str(error)}

        current = {}
        try:
            fields = INPUT_FIELDS["FuturesRTD"]
            seen = set()
            for values in mapped_table(tables, "FuturesRTD", bindings)[1:]:
                quote = dict(zip(fields, values))
                tenor = quote["tenor"]
                if tenor not in ALIASES or tenor in seen:
                    raise ValueError("duplicate or invalid futures tenor")
                seen.add(tenor)
                try:
                    book = futures_book(quote, self.master, observed)
                    identity = (observed.astimezone(KST).date(), book["contract"], row["mapping_version"])
                    stamp = dt(book["book_time"])
                    prior = self.pending.get(tenor)
                    if prior and prior[0] == identity and stamp < prior[1]:
                        raise ValueError("regressive futures source time")
                    current[tenor] = (identity, stamp, book if prior and prior[0] == identity else None)
                    quality[tenor] = "VALIDATED" if current[tenor][2] else "PENDING_SECOND_OBSERVATION"
                except (ValueError, KeyError, TypeError, OverflowError) as error:
                    quality[tenor] = f"BLOCKED: {error}"
        except (ValueError, TypeError) as error:
            current.clear()
            quality["FuturesRTD"] = f"BLOCKED: {error}"
        self.pending = {tenor: (identity, stamp) for tenor, (identity, stamp, _) in current.items()}
        for tenor in ALIASES:
            quality.setdefault(tenor, "MISSING")
            book = current.get(tenor, (None, None, None))[2]
            if book:
                row.update({f"{tenor}_{field}": value for field, value in book.items()})

        quote_isins = {}
        try:
            benchmarks = mapped_table(tables, "BenchmarkRTD", bindings)
            active, quotes, refs = self.roll.observe(benchmarks, observed)
            if refs:
                fields = INPUT_FIELDS["BenchmarkRTD"]
                quote_isins = {str(values[fields.index("bond_code")]).strip():
                               str(values[fields.index("quote_isin")]).strip().upper()
                               for values in benchmarks[1:]}
            quality["BenchmarkRTD"] = "IDENTITY_VALIDATED" if refs else "MISSING_OR_BLOCKED"
        except (ValueError, TypeError) as error:
            active, quotes, refs = self.roll.block(error, observed)
            quality["BenchmarkRTD"] = f"BLOCKED: {error}"

        selected = {row[f"{tenor}_contract"] for tenor in ALIASES} - {""}
        bundles = []
        try:
            basis = mapped_table(tables, "BasisRTD", bindings)
            # Only actual selected contracts may emit a bundle in this cycle.
            active = {**active, "contracts": {key: value for key, value in active["contracts"].items() if key in selected}}
            # An official basket row can also be a benchmark only through the independently checked quote ISIN.
            basis = combine_benchmark_rows(basis, active, quotes, refs, observed)
            for bundle in normalize_hedges(basis, active, observed):
                valid = {}
                for code, quote in bundle["bonds"].items():
                    try:
                        age(observed, quote["timestamp"], 3)
                        bid, ask = prices(active["bonds"][code], day(bundle["spot_settlement"]), quote)
                        if bid >= ask or not all(n(quote[key], 0) > 0 for key in ("bid_face", "ask_face")):
                            continue
                        if not refs and code not in active["contracts"][bundle["contract"]]["bonds"]:
                            continue
                        if code in quote_isins:
                            quote["quote_isin"] = quote_isins[code]
                        valid[code] = quote
                    except (ValueError, TypeError, KeyError, OverflowError):
                        continue
                if valid:
                    bundles.append({**bundle, "bonds": valid, "cycle_id": cycle, "observed_ts": at,
                                    "mapping_version": row["mapping_version"], "source": SOURCE,
                                    "benchmark_version": active.get("benchmark_version")})
            quality["BasisRTD"] = "QUOTES_VALIDATED" if bundles else "MISSING_OR_BLOCKED"
        except (ValueError, TypeError) as error:
            quality["BasisRTD"] = f"BLOCKED: {error}"
        quality["basket_rp"] = {bundle["contract"]: basket_metrics(bundle, row, self.master, self.archive, observed)
                                for bundle in bundles}
        # Keep the valuation details in the research output, not the per-cycle status.
        quality["basket_rp"] = {code: {key: value for key, value in result.items() if key in {"status", "reason"}}
                                for code, result in quality["basket_rp"].items()}
        return row, bundles, quality


@contextmanager
def collector_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".collector.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError(f"collector already running in {directory}") from error
        yield


def append_json(path, rows):
    require_complete_tail(path)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n")


def publish(directory, raw, tables, row, bundles, quality):
    # Cash is durable to Python's file boundary before its futures watermark is visible.
    # Replay accepts extension cash only from the exact cycle and mapping version.
    MasterLog(directory).append(raw)
    version = row["mapping_version"]
    if version:
        registry = directory / "rtd_registry_versions" / f"{version}.json"
        if not registry.exists():
            approved = approved_bindings(tables["RTD_Registry"], dt(row["observed_ts"]))
            atomic_json(registry, {key: {k: str(v) for k,v in item.items()} for key,item in approved.items()})
    append_json(directory / "master_quality.jsonl", [{"cycle_id": row["cycle_id"],
                "observed_ts": row["observed_ts"], "mapping_version": row["mapping_version"],
                "contract_master_version": row["contract_master_version"], "master_observation": raw,
                "status": quality, "input": {name: [table[0], *[r for r in table[1:] if any(map(present, r))]]
                                             for name, table in tables.items() if table and name != "RTD_Registry"}}])
    append_json(directory / "basis_hedge_cash.jsonl", bundles)
    rp = quality.get("basket_rp", {})
    append_json(directory / "basis_cash.jsonl", [bundle for bundle in bundles
                if rp.get(bundle["contract"], {}).get("status") == "available"])
    row = {**row, "quality_flags": json.dumps(quality, ensure_ascii=False, sort_keys=True)}
    append_csv(directory / "snapshots_enhanced.csv", row)
    suffix = dt(row["timestamp_utc"]).astimezone(KST).strftime("%Y%m%d")
    # The legacy desk reader gets only normalized futures fields. Alias-only
    # observations and missing source-time cash topics stay in the raw outputs.
    compat = {key: value for key, value in row.items() if key in {"timestamp_utc", "source", "cycle_id"}
              or any(key.startswith(f"{tenor}_") for tenor in ALIASES)
              and not any(marker in key for marker in ("foreign", "yield", "rtd_symbol"))}
    append_csv(directory / f"snapshots_enhanced_{suffix}.csv", compat)


def append_csv(path, row):
    header = path.exists() and path.stat().st_size > 0
    if header:
        require_complete_tail(path)
        with path.open(encoding="utf-8-sig", newline="") as file:
            if next(csv.reader(file), None) != list(row):
                raise ValueError("normalized CSV schema mismatch; choose a dedicated directory")
    with path.open("a", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(row))
        if not header:
            writer.writeheader()
        writer.writerow(row)


def require_complete_tail(path):
    if path.exists() and path.stat().st_size:
        with path.open("rb") as file:
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":
                raise ValueError(f"partial final record in {path}; preserve it and use a new log directory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", required=True, type=Path)
    parser.add_argument("--log-dir", type=Path, default=Path("data/master_extended"))
    parser.add_argument("--master", type=Path, default=Path("basis_baskets.json"))
    args = parser.parse_args()
    import pythoncom
    reader = MasterReader(args.workbook.resolve())
    pythoncom.CoInitialize()
    try:
        with collector_lock(args.log_dir):
            pipe = MasterPipeline(load_master(args.master), args.log_dir)
            while True:
                start = time.monotonic()
                try:
                    raw, tables, observed = reader.read(extension=True)
                except Exception as error:
                    pipe.reset(error, datetime.now(timezone.utc))
                    print(f"RTD 대기: {error}", flush=True)
                else:
                    row, bundles, quality = pipe.validate(raw, tables, observed)
                    publish(args.log_dir, raw, tables, row, bundles, quality)
                    print(row["timestamp_utc"], json.dumps(quality, ensure_ascii=False), flush=True)
                time.sleep(max(0, 1 - (time.monotonic() - start)))
    except KeyboardInterrupt:
        pass
    finally:
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    main()
