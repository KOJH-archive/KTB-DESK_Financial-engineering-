from datetime import date, datetime, timedelta
import unittest
from unittest.mock import Mock

from basis_engine import KST, TICK, load_master, standard_price
from curve_lab.alerts import AlertConfig, AlertEngine
from curve_lab.basket_watch import HEADERS, SHEET, VERIFIED_26_9_YIELD, front_basket, read_basket, read_fixing, reference_basis


class BasketWatchTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 28, 14, 0, tzinfo=KST)
        self.master = load_master()
        self.contract, self.bonds, self.fixing = front_basket(self.master, self.now)

    def test_front_month_and_roll(self):
        self.assertEqual(self.contract, "KTB3F2703")
        self.assertEqual([row[1] for row in self.bonds], ["25-10", "26-5", "26-9"])
        self.assertEqual(front_basket(self.master, datetime(2027, 3, 16, 10, tzinfo=KST))[0], self.contract)
        rolled = front_basket(self.master, datetime(2027, 3, 17, 10, tzinfo=KST))
        self.assertEqual(rolled[0], "KTB3F2706")
        self.assertEqual([row[1] for row in rolled[1]], ["26-5", "26-12", "26-9"])
        self.assertEqual(front_basket(self.master, datetime(2027, 9, 1, tzinfo=KST)), (None, (), None))

    def test_workbook_inputs_require_the_current_bond_and_firm(self):
        book, sheet, inputs, metadata, header = [Mock() for _ in range(5)]
        sheet.name = SHEET
        book.sheets = {SHEET: sheet}
        book = Mock(sheets=type("SheetMap", (dict,), {"__iter__": lambda self: iter(self.values())})(book.sheets))
        sheet.range.side_effect = {"A1:G1": header, "A2:D4": metadata, "F2:G4": inputs}.__getitem__
        header.value = list(HEADERS)
        metadata.options.return_value.value = [[None] * 4 for _ in range(3)]
        inputs.options.return_value.value = [[3.52, True], [3.53, True], [3.54, False]]
        inputs.formula = [[f'=RTD("checkexpert.rtd",,"field","{row[2]}*020")'] * 2 for row in self.bonds]
        inputs.formula[2][0] = VERIFIED_26_9_YIELD
        inputs.formula[1][0] = inputs.formula[0][0]
        observed = read_basket(book, self.bonds)
        self.assertEqual(observed[0][-2:], (3.52, True))
        self.assertEqual(observed[1][-2:], (None, True))
        self.assertEqual(observed[2][-2:], (3.54, False))
        self.assertEqual(metadata.value, [list(row) for row in self.bonds])
        self.assertIsNone(reference_basis(observed, {}))

    def test_live_fixing_requires_the_verified_vendor_topic(self):
        cell = Mock(formula='=RTD("checkexpert.rtd",,"16175","KBFA020")', value="2027-03-16")
        book = Mock(sheets={"추가RTD": Mock()})
        book.sheets["추가RTD"].range.return_value = cell
        self.assertEqual(read_fixing(book), date(2027, 3, 16))
        cell.formula = "2027-03-16"
        self.assertIsNone(read_fixing(book))

    def test_direction_thresholds_and_cooldown(self):
        rows = [(*row, 3.5, True) for row in self.bonds]
        fair = standard_price("3y", 3.5)
        book = {"3y_best_bid": fair + 2 * TICK, "3y_best_ask": fair + 3 * TICK,
                "3y_bid1_qty": 10, "3y_ask1_qty": 10}
        price, rich, cheap = reference_basis(rows, book)
        self.assertAlmostEqual(price, fair)
        self.assertEqual((rich, cheap), (2, 3))
        engine = AlertEngine(AlertConfig(2, -2, 3))
        self.assertEqual(engine.evaluate(timestamp=self.now, rich_ticks=rich), [])
        self.assertEqual([a["key"] for a in engine.evaluate(timestamp=self.now, rich_ticks=rich, cheap_ticks=cheap,
                                                            verified=True)], ["basis_rich"])
        self.assertEqual(engine.evaluate(timestamp=self.now + timedelta(seconds=1), rich_ticks=rich, verified=True), [])
        self.assertEqual([a["key"] for a in engine.evaluate(timestamp=self.now, cheap_ticks=-2, spread_bp=-4,
                                                            verified=True)], ["basis_cheap", "spread_10_3"])
        book["3y_ask1_qty"] = 0
        self.assertIsNone(reference_basis(rows, book))

    def test_reference_mode_does_not_fill_or_override_firm(self):
        rows = [(*row, 3.5, None) for row in self.bonds]
        book = {"3y_best_bid": 104.1, "3y_best_ask": 104.11, "3y_bid1_qty": 2, "3y_ask1_qty": 2}
        self.assertIsNone(reference_basis(rows, book))
        self.assertIsNotNone(reference_basis(rows, book, allow_unknown_firm=True))
        rows[0] = (*rows[0][:-1], False)
        self.assertIsNone(reference_basis(rows, book, allow_unknown_firm=True))
