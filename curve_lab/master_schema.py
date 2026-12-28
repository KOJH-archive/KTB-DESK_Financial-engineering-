"""Input contract for the Excel master extension. Unknown vendor mappings stay blank."""
from benchmark_roll import FIELDS as BENCHMARK_FIELDS, TENORS
from basis_rtd_collector import FIELDS as BASIS_FIELDS
from curve_lab.master_rtd import ALIASES, EXTRA

FUTURES_FIELDS = (
    "tenor", "alias", "contract", "fixing_date", "settlement_date", "timestamp",
    "session", "firm", "tick_size", "multiplier",
) + tuple(
    f"{side}{level}_{field}" for side in ("bid", "ask") for level in range(1, 6)
    for field in ("price", "qty", "count")
) + ("last", "volume", "open_interest")
REGISTRY_FIELDS = (
    "logical_key", "vendor", "field_id", "symbol_or_alias", "unit", "sheet", "cell",
    "source_time_field", "validation_status", "last_verified_at", "fallback_policy",
)
INPUT_FIELDS = {"BenchmarkRTD": BENCHMARK_FIELDS, "BasisRTD": BASIS_FIELDS, "FuturesRTD": FUTURES_FIELDS}
def column_name(index):
    name = ""
    while index:
        index, digit = divmod(index - 1, 26)
        name = chr(ord("A") + digit) + name
    return name


def registry_key(sheet, field):
    return f"{sheet}.{field}"


def extension_tables():
    registry = [REGISTRY_FIELDS]
    for index, (key, field, symbol) in enumerate(EXTRA, 1):
        unit = "%" if "yield" in key else "price_pt" if "price" in key else "contracts"
        registry.append((key, "CheckExpert", field, symbol, unit, "추가RTD", f"B{index}",
                         None, "OBSERVATION_ONLY", None, "BLOCK_STRATEGY"))
    for sheet, fields in INPUT_FIELDS.items():
        for index, field in enumerate(fields, 1):
            if field in {"tenor", "alias"}:
                continue
            registry.append((registry_key(sheet, field), "CheckExpert", None, None, None,
                             sheet, f"{column_name(index)}2", None, "MISSING", None, "BLOCK"))
    return {
        "BenchmarkRTD": [BENCHMARK_FIELDS, *((tenor,) for tenor in TENORS)],
        "BasisRTD": [BASIS_FIELDS],
        "FuturesRTD": [FUTURES_FIELDS, *ALIASES.items()],
        "RTD_Registry": registry,
    }
