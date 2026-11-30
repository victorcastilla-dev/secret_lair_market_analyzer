import sys
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import analyze_drop as ad  # noqa: E402
import backtest_pvp as bp  # noqa: E402

TIERS = {"nonfoil": D("34.99"), "foil": D("44.99")}


def price(number, low="5", trend="20", status="OK"):
    return {"collector_number": number, "finish": "foil", "price_status": status,
            "cm_low_eur": low, "cm_trend_eur": trend}


PRICES = {("1", "foil"): price("1"), ("2", "foil"): price("2", low="", trend="30"),
          ("3", "foil"): price("3", status="NO_PRICE")}


def drop(name="Test", numbers=("1",), finish="foil", sealed=45, quantity=2):
    return {"name": name, "release_date": "2024-05-01", "finish": finish,
            "sealed": {"trend": sealed} if sealed else None,
            "cards": [{"collector_number": n, "finish": "foil", "quantity": quantity} for n in numbers]}


class ResolvePvpTest(unittest.TestCase):
    def test_base_price_depends_on_finish(self):
        self.assertEqual(bp.resolve_pvp("A", "nonfoil", {}, TIERS), (D("34.99"), "base"))
        self.assertEqual(bp.resolve_pvp("A", "foil", {}, TIERS), (D("44.99"), "base"))

    def test_manual_price_wins_over_base_price(self):
        manual = {"a": ("A", D("59.99"))}
        self.assertEqual(bp.resolve_pvp("A", "foil", manual, TIERS), (D("59.99"), "manual"))

    def test_mixed_drop_has_no_base_price(self):
        self.assertIsNone(bp.resolve_pvp("A", "mixed", {}, TIERS))

    def test_project_base_prices(self):
        self.assertEqual(bp.load_tiers(), TIERS)


class BuildRowsTest(unittest.TestCase):
    def test_values_are_compared_with_pvp(self):
        row = bp.build_rows([drop()], PRICES, {"test": ("Test", D("30"))}, TIERS)[0]
        self.assertEqual((row["pvp_eur"], row["pvp_source"]), (D("30"), "manual"))
        self.assertEqual(row["singles_trend_eur"], D("40"))
        self.assertAlmostEqual(row["singles_trend_to_pvp"], D("40") / D("30"))
        self.assertEqual(row["sealed_trend_to_pvp"], D("1.5"))

    def test_mixed_drop_is_skipped(self):
        self.assertEqual(bp.build_rows([drop(finish="mixed")], PRICES, {}, TIERS), [])

    def test_missing_card_price_is_not_counted_as_zero(self):
        row = bp.build_rows([drop(numbers=("1", "3"))], PRICES, {}, TIERS)[0]
        self.assertIsNone(row["singles_trend_eur"])
        self.assertIsNone(row["singles_trend_to_pvp"])

    def test_blank_low_price_leaves_only_that_value_unknown(self):
        row = bp.build_rows([drop(numbers=("2",))], PRICES, {}, TIERS)[0]
        self.assertIsNone(row["singles_low_eur"])
        self.assertEqual(row["singles_trend_eur"], D("60"))


class SummaryTest(unittest.TestCase):
    def test_selling_costs_reduce_the_share_above_pvp(self):
        rows = [{"singles_trend_to_pvp": D("1.05"), "sealed_trend_to_pvp": D("2")},
                {"singles_trend_to_pvp": D("0.90"), "sealed_trend_to_pvp": None}]
        summary = bp.summarize(rows, (D("0"), D("0.10")))
        self.assertEqual(summary["singles_above_pvp"], {D("0"): 0.5, D("0.10"): 0.0})
        self.assertEqual(summary["sealed_above_pvp"], {D("0"): 1.0, D("0.10"): 1.0})
        self.assertEqual(summary["with_sealed"], 1)

    def test_exact_break_even_is_not_counted_as_profit(self):
        self.assertEqual(bp.share_above([D("1")], D("0")), 0.0)


class ManualFileTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pvp.csv"
            path.write_text(text, encoding="utf-8")
            return bp.load_manual_pvp(path)

    def test_decimal_comma_and_blank_rows_are_accepted(self):
        manual = self.load('drop,pvp_eur\nTest Drop,"34,99"\n,\n')
        self.assertEqual(manual, {"testdrop": ("Test Drop", D("34.99"))})

    def test_invalid_rows_are_rejected(self):
        for text in ("drop,pvp_eur\nTest,gratis\n", "drop,pvp_eur\nTest,0\n",
                     "drop,pvp_eur\nTest,30\nTEST,31\n", "name,price\nTest,30\n"):
            with self.subTest(text), self.assertRaises(bp.InputError):
                self.load(text)

    def test_missing_file_means_no_manual_prices(self):
        self.assertEqual(bp.load_manual_pvp(Path("no-existe.csv")), {})

    def test_unknown_drops_are_reported(self):
        manual = {"otro": ("Otro", D("30"))}
        self.assertEqual(bp.unmatched_manual([drop()], manual), ["Otro"])


class AnalyzeDropPvpTest(unittest.TestCase):
    NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)

    def analyze(self, finish="foil", manual=None, **changes):
        row = {"collector_number": "1", "card_name": "Card", "finish": finish, "oracle_id": "o1",
               "released_at": "2026-01-01", "artist": "A", "cardmarket_id": "1", "price_status": "OK",
               "cm_low_eur": "10", "cm_trend_eur": "20", "cm_avg1_eur": "", "cm_avg7_eur": "",
               "cm_avg30_eur": "20", "regular_median_trend_eur": "2", "regular_prints_count": "5",
               "price_guide_created_at": "2026-11-17T02:50:53+0100", "notes": ""}
        data = {"drop": "Test", "variant": "Edition", "status": "IN_STOCK",
                "cards": [{"collector_number": "1", "finish": finish}], **changes}
        pvp = {"manual": manual or {}, "tiers": TIERS}
        return ad.analyze(data, {("1", finish): row}, self.NOW, pvp=pvp)

    def test_base_price_is_used_and_flagged_when_pvp_is_unknown(self):
        result = self.analyze()
        self.assertEqual((result["official_price_P"], result["pvp_source"]), (D("44.99"), "base"))
        self.assertTrue(any("PVP base" in w for w in result["warnings"]))

    def test_nonfoil_drop_uses_nonfoil_base_price(self):
        self.assertEqual(self.analyze(finish="nonfoil")["official_price_P"], D("34.99"))

    def test_manual_file_wins_over_base_price(self):
        result = self.analyze(manual={"test": ("Test", D("59.99"))})
        self.assertEqual((result["official_price_P"], result["pvp_source"]), (D("59.99"), "manual"))

    def test_price_in_drop_input_wins_over_everything(self):
        result = self.analyze(manual={"test": ("Test", D("59.99"))}, official_price_eur=D("39.99"))
        self.assertEqual((result["official_price_P"], result["pvp_source"]), (D("39.99"), "input"))
        self.assertFalse(any("PVP base" in w for w in result["warnings"]))


if __name__ == "__main__":
    unittest.main()
