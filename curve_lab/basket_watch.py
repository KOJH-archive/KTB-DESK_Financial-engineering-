"""3Y front-month cash-yield reference for monitoring and alerts."""
from datetime import date, datetime
import re
from statistics import mean

from basis_engine import KST, TICK, day, standard_price
from basis_rtd_collector import firm
from curve_lab.master_rtd import ALIASES, VERIFIED_OBSERVATIONS, number, observation_matches

SHEET = "BasketYieldRTD"
HEADERS = ("contract", "bond_code", "isin", "maturity", "source_timestamp", "yield_pct", "firm")
RTD = re.compile(r'=\s*(?:_xlfn\.)?RTD\(\s*"checkexpert\.rtd"\s*,\s*(?:"")?\s*,\s*"[^"\s]+"\s*,\s*"([A-Z0-9]+)(?:\*\d{3})?"\s*\)', re.IGNORECASE)
# CheckExpert returned yield, ISIN, and price for this individual OTC topic.
VERIFIED_26_9_YIELD = '=RTD("checkexpert.rtd",,"15175","KR103503GG94*161")'


def front_basket(master, observed):
    today = observed.astimezone(KST).date()
    active = [(day(c["fixing_date"]), code, c) for code, c in master["contracts"].items()
              if c["tenor"] == "3y" and day(c["listed"]) <= today <= day(c["fixing_date"])]
    if not active:
        return None, (), None
    fixing, code, contract = min(active)
    if sum(expiry == fixing for expiry, _, _ in active) != 1:
        return None, (), None
    codes = contract["bonds"]
    if len(set(codes)) != 3 or len(codes) != 3 or any(b not in master["bonds"] for b in codes):
        return None, (), None
    bonds = tuple(sorted(((code, b, master["bonds"][b]["isin"], master["bonds"][b]["maturity"])
                          for b in codes), key=lambda row: (row[3], row[1])))
    if len({row[2] for row in bonds}) != 3:
        return None, (), None
    return code, bonds, fixing


def vendor_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).removesuffix(".0").strip()
    if re.fullmatch(r"\d{8}", raw) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            return day(raw)
        except ValueError:
            pass
    return None


def read_fixing(book):
    for index, (key, _, field, symbol, _) in enumerate(VERIFIED_OBSERVATIONS, 12):
        if key == "3y_vendor_last_trade_date":
            cell = book.sheets["추가RTD"].range(f"B{index}")
            if observation_matches(cell.formula, field, ALIASES["3y"]) and symbol == ALIASES["3y"]:
                return vendor_date(cell.value)
    return None


def read_basket(book, bonds):
    names = {sheet.name for sheet in book.sheets}
    if SHEET not in names:
        sheet = book.sheets.add(SHEET, after=book.sheets["추가RTD"])
        sheet.range("A1:G1").value = list(HEADERS)
        sheet.range("A1:G1").color = (224, 231, 239)
        sheet.range("A1:G1").font.bold = True
        sheet.range("F2:G4").color = (255, 242, 204)
        sheet.range("F2:F4").number_format = '0.000'
        sheet.range("A:G").column_width = 18
        sheet.range("E:E").column_width = 23
        sheet.range("A6").value = "F2:G4에 종목 ISIN을 사용한 CheckExpert RTD 수식 입력"
        sheet.range("A7").value = "수익률 단위는 % 포인트입니다. 예: 3.425"
    else:
        sheet = book.sheets[SHEET]
    header = sheet.range("A1:G1").value
    if list(header) == [*HEADERS[:4], "timestamp", *HEADERS[5:]]:
        sheet.range("E1").value = HEADERS[4]
    elif list(header) != list(HEADERS):
        raise ValueError("BasketYieldRTD A1:G1 헤더를 확인하세요")
    metadata = sheet.range("A2:D4")
    expected = [list(row) for row in bonds] or [[None] * 4 for _ in range(3)]
    if metadata.options(ndim=2).value != expected:
        metadata.number_format = "@"
        metadata.value = expected
    cells = sheet.range("F2:G4")
    formulas = cells.formula
    changed = False
    for index, (bond, exprs) in enumerate(zip(bonds, formulas), start=2):
        yield_expr, firm_expr = (str(expr or "").strip() for expr in exprs)
        if bond[2] == "KR103503GG94" and (
                not yield_expr or any(observation_matches(yield_expr, "15175", symbol)
                                      for symbol in ("KTBS05*161", bond[2], f"{bond[2]}*020"))):
            sheet.range(f"F{index}").formula = VERIFIED_26_9_YIELD
            changed = True
        # Discard the old yield-copy placeholder in this input slot.
        if firm_expr.upper().replace("$", "") == f"=F{index}":
            sheet.range(f"G{index}").clear_contents()
            changed = True
    if changed:
        formulas = cells.formula
    rt_values = cells.options(ndim=2).value
    rows = []
    for bond, values, exprs in zip(bonds, rt_values, formulas):
        mapped = [match is not None and match[1].upper() == bond[2]
                  for expr in exprs for match in [RTD.fullmatch(str(expr).strip())]]
        y = number(values[0]) if mapped[0] else None
        # CheckExpert returned zero for unavailable cash-yield topics in the live probe.
        if y is not None and (y == 0 or not -50 <= y <= 100):
            y = None
        accepted_firm = firm(values[1]) if mapped[1] and str(values[1]).strip().lower() in {
            "true", "false", "0", "0.0", "1", "1.0"} else None
        rows.append((*bond, y, accepted_firm))
    return rows


def reference_basis(rows, row, *, allow_unknown_firm=False):
    if len(rows) != 3 or any(
            bond[4] is None or bond[5] is False or (bond[5] is None and not allow_unknown_firm)
            for bond in rows):
        return None
    bid, ask = (number(row.get(f"3y_best_{side}"), positive=True) for side in ("bid", "ask"))
    if bid is None or ask is None or bid >= ask or not all(
            number(row.get(f"3y_{side}1_qty"), positive=True) for side in ("bid", "ask")):
        return None
    reference = standard_price("3y", mean(bond[4] for bond in rows))
    return reference, round((bid - reference) / TICK, 8), round((ask - reference) / TICK, 8)
