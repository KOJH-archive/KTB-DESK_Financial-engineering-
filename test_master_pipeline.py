import copy
import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from basis_engine import load_master
from curve_lab.engine import Config, Lab
from curve_lab.extend_master import BOOK, RELS, TYPES, REL_NS, SHEET_NS, create_extension, sheet_parts
from curve_lab.feed import assemble, bars, csv_rows, json_rows
from curve_lab.live import LiveFeed
from curve_lab.master_pipeline import EXPECTED_UNITS, SOURCE_TIMES, MasterPipeline, collector_lock, publish
from curve_lab.master_rtd import ALIASES, EXTRA, formula, parse_master
from curve_lab.master_schema import INPUT_FIELDS, column_name, extension_tables
from curve_lab.walkforward import walkforward
from test_master_rtd import fixture

NOW = datetime(2026, 12, 28, 1, 0, 29, tzinfo=timezone.utc)


def workbook_fixture(path):
    original_book = {}
    for tenor, offset in (("3y", 2), ("10y", 10)):
        alias = ALIASES[tenor]
        for level in range(5):
            for col, field in ((0, 14595-4*level), (1, 14515-level), (2, 14505-level)):
                original_book[f"{column_name(offset+col)}{2+level}"] = formula(field,alias)[1:]
            for col, field in ((2, 14531+level), (3, 14541+level), (4, 14581+4*level)):
                original_book[f"{column_name(offset+col)}{7+level}"] = formula(field,alias)[1:]
        for col, field in ((0, 14625), (1, 14621), (3, 14623), (4, 14627)):
            original_book[f"{column_name(offset+col)}12"] = formula(field,alias)[1:]
        original_book[f"{column_name(offset+5)}2"] = formula(15001,alias)[1:]
    extra = {f"B{i}":formula(field,alias)[1:] for i,(_,field,alias) in enumerate(EXTRA,1)}
    workbook = ET.Element("workbook", {"xmlns":SHEET_NS,"xmlns:r":REL_NS})
    sheets = ET.SubElement(workbook,"sheets")
    links = ET.Element("Relationships", xmlns="http://schemas.openxmlformats.org/package/2006/relationships")
    types = ET.Element("Types", xmlns="http://schemas.openxmlformats.org/package/2006/content-types")
    with ZipFile(path,"w") as package:
        for i,(name,formulas) in enumerate((("Sheet1",original_book),("추가RTD",extra)),1):
            ET.SubElement(sheets,"sheet",{"name":name,"sheetId":str(i),"r:id":f"rId{i}"})
            target=f"worksheets/sheet{i}.xml"
            ET.SubElement(links,"Relationship",Id=f"rId{i}",Type=f"{REL_NS}/worksheet",Target=target)
            sheet=ET.Element("worksheet",xmlns=SHEET_NS)
            data=ET.SubElement(sheet,"sheetData")
            for address,text in formulas.items():
                ET.SubElement(ET.SubElement(data,"c",r=address),"f").text=text
            package.writestr(f"xl/{target}",ET.tostring(sheet,encoding="utf-8"))
        for name,xml in ((BOOK,workbook),(RELS,links),(TYPES,types)):
            package.writestr(name,ET.tostring(xml,encoding="utf-8"))
        package.writestr("xl/volatileDependencies.xml",b"synthetic RTD payload")


def scenario(at, master):
    tables = {key: [list(row) for row in value] for key, value in extension_tables().items()}
    for record in tables["RTD_Registry"][1:]:
        key = record[0]
        if "." not in key:
            continue
        field = key.split(".")[-1]
        unit = ("ISO8601_TZ" if field in SOURCE_TIMES else "price_pt" if field.endswith("_price")
                else "contracts" if field.endswith("_qty") else "orders" if field.endswith("_count")
                else EXPECTED_UNITS.get(field, "text"))
        record[2:5] = ["SYNTHETIC", "SYNTHETIC", unit]
        record[8:10] = ["VERIFIED", (NOW - timedelta(days=1)).isoformat()]
    futures = []
    for tenor, alias, code in (("3y", "KBFA020", "KTB3F2703"), ("10y", "KXFA020", "KTB10F2703")):
        spec = master["contracts"][code]
        price = 104 if tenor == "3y" else 110
        row = dict(tenor=tenor, alias=alias, contract=code, fixing_date=spec["fixing_date"],
                   settlement_date=spec["settlement_date"], timestamp=at.isoformat(), session="OPEN",
                   firm=True, tick_size=.01, multiplier=1e6)
        for side, sign in (("bid", -1), ("ask", 1)):
            for level in range(1, 6):
                row[f"{side}{level}_price"] = round(price + sign * level / 100, 2)
                row[f"{side}{level}_qty"] = 20
                row[f"{side}{level}_count"] = 2
        futures.append([row.get(field) for field in INPUT_FIELDS["FuturesRTD"]])
    tables["FuturesRTD"][1:] = futures
    for tenor, code, issue in (("2y", "26-7", "2026-09-10"), ("3y", "26-12", "2026-12-10"),
                               ("5y", "26-9", "2026-09-10"), ("10y", "26-13", "2026-12-10")):
        bond = master["bonds"][code]
        row = dict(tenor=tenor, bond_code=code, isin=bond["isin"], name=bond["name"],
                   coupon_pct=bond["coupon_pct"], maturity=bond["maturity"], issue_date=issue,
                   effective_date=issue, reference_timestamp=at.isoformat(), source="SYNTHETIC",
                   quote_isin=bond["isin"], spot_settlement=at.date().isoformat(), timestamp=at.isoformat(),
                   quote_kind="yield_pct", bid=3.51, ask=3.50, firm=True, bid_face=1e10, ask_face=1e10)
        index = tables["BenchmarkRTD"].index([tenor])
        tables["BenchmarkRTD"][index] = [row.get(field) for field in INPUT_FIELDS["BenchmarkRTD"]]
    return tables


class MasterPipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.master = copy.deepcopy(load_master())
        for spec in self.master["contracts"].values():
            spec.update(official_source="SYNTHETIC", verified_at="2026-12-27T00:00:00Z",
                        verified_through="2027-05-01", tick_size=.01, multiplier=1e6)
        self.pipe = MasterPipeline(self.master, self.directory)

    def cycle(self, at, tables=None):
        tables = scenario(at, self.master) if tables is None else tables
        book, extra = fixture()
        raw = parse_master(book, extra, at)
        row, bundles, quality = self.pipe.validate(raw, tables, at)
        publish(self.directory, raw, tables, row, bundles, quality)
        return row, bundles, quality

    def test_template_preserves_original_parts_and_formulas(self):
        actual = os.environ.get("KTB_TEST_MASTER")
        source = Path(actual) if actual else self.directory / "source.xlsx"
        if not actual:
            workbook_fixture(source)
        original = source.read_bytes()
        output, backup = (self.directory / name for name in ("extended.xlsx", "backup.xlsx"))
        create_extension(source, output, backup)
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(source.read_bytes(), original)
        with ZipFile(io.BytesIO(original)) as old, ZipFile(output) as new:
            self.assertIsNone(new.testzip())
            for part in set(old.namelist()) - {BOOK, RELS, TYPES}:
                self.assertEqual(old.read(part), new.read(part), part)
            self.assertEqual(list(sheet_parts(new)), [*sheet_parts(old), *extension_tables()])
            for name in extension_tables():
                self.assertNotIn(b"<f>", new.read(sheet_parts(new)[name]))
        with self.assertRaises(FileExistsError):
            create_extension(source, output, backup)

    def test_unmapped_template_remains_observation_only(self):
        row, cash, status = self.cycle(NOW, extension_tables())
        self.assertEqual(status["RTD_Registry"], "MISSING")
        self.assertEqual(row["3y_contract"], "")
        self.assertEqual(cash, [])
        self.assertIsNotNone(row["cash_spread_bp"])

    def test_verified_cycle_reaches_live_and_replay_with_no_future_join(self):
        before = NOW - timedelta(seconds=1)
        row, _, status = self.cycle(before)
        self.assertEqual(status["3y"], "PENDING_SECOND_OBSERVATION")
        self.assertEqual(row["3y_contract"], "")
        row, bundles, status = self.cycle(NOW)
        self.assertEqual(status["10y"], "VALIDATED")
        self.assertEqual({b["cycle_id"] for b in bundles}, {row["cycle_id"]})
        self.assertEqual(len(bundles), 2)
        self.cycle(NOW + timedelta(seconds=1))
        f = self.directory / "snapshots_enhanced.csv"
        c = self.directory / "basis_hedge_cash.jsonl"
        archive = self.directory / "benchmark_versions"
        replay, = bars(csv_rows(f), json_rows(c), self.master, archive, 30, 1e8)
        live, = LiveFeed(f, c, self.master, archive, Config()).poll()
        self.assertEqual(replay, live)
        self.assertEqual(set(live["quotes"]), {"2y", "3y", "5y", "10y", "f3y", "f10y", "basket:KTB3F2703:26-9"})
        self.assertEqual(len(live["quotes"]["f3y"].bids), 5)
        lab = Lab(Config(hedge_face_eok=50))
        hedge = lab.update(live)["single_cash_hedges"]["5y_f3y"]
        self.assertEqual([size["face_eok"] for size in hedge["sizes"]], [1, 50])
        self.assertAlmostEqual(hedge["sizes"][1]["exact_contracts"], 50 * hedge["contracts_per_eok"])
        for size in hedge["sizes"]:
            long, short = size["long_cash"], size["short_cash"]
            self.assertLess(long["futures_contracts"], 0)
            self.assertEqual(long["futures_contracts"], -short["futures_contracts"])
            self.assertAlmostEqual(long["residual_parallel_bpv_krw"], -short["residual_parallel_bpv_krw"])
            self.assertIsNone(long["roundtrip_cost"])
            self.assertFalse(short["depth_and_borrow_ok"])
        cross_cycle = {b["contract"]: {**b, "cycle_id": "another"} for b in bundles}
        self.assertEqual(set(assemble(row, NOW, cross_cycle, self.master, archive, 1e8, False)), {"f3y", "f10y"})
        wrong_master = copy.deepcopy(self.master)
        wrong_master["contracts"]["KTB3F2703"]["official_source"] = "DIFFERENT"
        self.assertEqual(assemble(row,NOW,{b["contract"]:b for b in bundles},wrong_master,archive,1e8,False),{})

    def test_wrong_isin_and_unreviewed_contract_fail_closed(self):
        tables = scenario(NOW, self.master)
        tables["BenchmarkRTD"][1][INPUT_FIELDS["BenchmarkRTD"].index("quote_isin")] = "BAD"
        del self.master["contracts"]["KTB3F2703"]["official_source"]
        row, cash, status = self.cycle(NOW, tables)
        self.assertEqual(row["3y_contract"], "")
        self.assertTrue(status["3y"].startswith("BLOCKED"))
        self.assertEqual(status["BenchmarkRTD"], "MISSING_OR_BLOCKED")
        self.assertEqual(cash, [])

    def test_restart_blocks_until_two_new_cycles_and_rejects_naive_source_time(self):
        self.cycle(NOW - timedelta(seconds=1))
        row, _, _ = self.cycle(NOW)
        self.assertEqual(row["3y_contract"], "KTB3F2703")
        self.pipe = MasterPipeline(self.master, self.directory)
        at = NOW + timedelta(seconds=1)
        tables = scenario(at, self.master)
        tables["FuturesRTD"][1][INPUT_FIELDS["FuturesRTD"].index("timestamp")] = at.replace(tzinfo=None).isoformat()
        row, _, status = self.cycle(at, tables)
        self.assertEqual(row["3y_contract"], "")
        self.assertTrue(status["3y"].startswith("BLOCKED"))
        self.assertEqual(status["10y"], "PENDING_SECOND_OBSERVATION")
        self.assertEqual(len(list(csv_rows(self.directory / "snapshots_enhanced.csv"))), 3)

    def test_no_quote_replay_reports_missing_coverage_and_never_ranks(self):
        for offset in (0, 1, 86400, 86401):
            self.cycle(NOW + timedelta(seconds=offset), extension_tables())
        archive = self.directory / "benchmark_versions"
        source = bars(csv_rows(self.directory / "snapshots_enhanced.csv"), [], self.master, archive, 30, 1e8)
        report = walkforward(source, Config(), train_days=1, min_trades=1)
        self.assertEqual(len(report["daily"]), 2)
        self.assertTrue(all(value["status"]=="no_verified_quotes" for day in report["daily"]
                            for value in day["strategies"].values()))
        self.assertTrue(all(not value["base"]["eligible_for_review"] for value in report["aggregate"].values()))

    def test_collector_lock_can_be_released_and_reacquired(self):
        with collector_lock(self.directory):
            with self.assertRaises(RuntimeError), collector_lock(self.directory):
                self.fail("two collectors acquired the same output directory")
        with collector_lock(self.directory):
            self.assertTrue((self.directory / ".collector.lock").exists())
