import csv
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import analyze_drop as ad  # noqa: E402
import update_prices as up  # noqa: E402

CREATED = "2026-11-17T02:50:53+0100"
NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)


def card(number, finishes, cardmarket_id, oracle_id="oracle-1"):
    return {
        "id": f"id-{number}",
        "name": f"Card {number}",
        "oracle_id": oracle_id,
        "released_at": "2024-01-01",
        "artist": "Artist",
        "collector_number": number,
        "finishes": finishes,
        "cardmarket_id": cardmarket_id,
    }


def guide_item(product_id):
    return {
        "idProduct": product_id,
        "low": 1.0, "trend": 2.0, "avg1": 3.0, "avg7": 4.0, "avg30": 5.0,
        "low-foil": 10.0, "trend-foil": 20.0, "avg1-foil": 30.0,
        "avg7-foil": 40.0, "avg30-foil": 50.0,
    }


def product(product_id, expansion=1, metacard=100):
    return {"idProduct": product_id, "idExpansion": expansion, "idMetacard": metacard}


def build(cards, items, products=()):
    guide = {"createdAt": CREATED, "priceGuides": items}
    rows = up.build_rows(cards, guide, {"products": list(products)})
    return {(r["collector_number"], r["finish"]): r for r in rows}


class BuildRowsTest(unittest.TestCase):
    def test_foil_only_uses_foil_fields(self):
        row = build([card("1", ["foil"], 1)], [guide_item(1)])[("1", "foil")]
        self.assertEqual((row["price_status"], row["cm_trend_eur"]), ("OK", 20.0))

    def test_each_finish_gets_its_own_row(self):
        rows = build([card("1", ["nonfoil", "foil"], 1)], [guide_item(1)])
        self.assertEqual(rows[("1", "nonfoil")]["cm_trend_eur"], 2.0)
        self.assertEqual(rows[("1", "foil")]["cm_trend_eur"], 20.0)

    def test_etched_only_is_priced_from_foil_with_note(self):
        row = build([card("1", ["etched"], 1)], [guide_item(1)])[("1", "etched")]
        self.assertEqual(row["cm_trend_eur"], 20.0)
        self.assertIn("etched", row["notes"])

    def test_etched_with_other_finish_has_no_price(self):
        row = build([card("1", ["nonfoil", "etched"], 1)], [guide_item(1)])[("1", "etched")]
        self.assertEqual((row["price_status"], row["cm_trend_eur"]), (up.STATUS_ETCHED, ""))

    def test_shared_cardmarket_id_has_no_price(self):
        rows = build([card("1", ["foil"], 9), card("2", ["foil"], 9)], [guide_item(9)])
        self.assertEqual(rows[("1", "foil")]["price_status"], up.STATUS_SHARED_ID)
        self.assertEqual(rows[("2", "foil")]["cm_trend_eur"], "")

    def test_missing_sources_are_flagged(self):
        rows = build([card("1", ["foil"], None), card("2", ["foil"], 7)], [])
        self.assertEqual(rows[("1", "foil")]["price_status"], up.STATUS_NO_ID)
        self.assertEqual(rows[("2", "foil")]["price_status"], up.STATUS_NOT_IN_GUIDE)

    def test_low_coverage_is_rejected(self):
        with self.assertRaises(ValueError):
            up.check_coverage([{"price_status": up.STATUS_NO_ID}])

    def test_zero_price_counts_as_missing(self):
        item = {**guide_item(1), "trend": 0}
        row = build([card("1", ["nonfoil"], 1)], [item])[("1", "nonfoil")]
        self.assertEqual(row["cm_trend_eur"], "")

    def test_regular_reference_ignores_sld_and_unsold_prints(self):
        products = [
            product(1, expansion=9),
            product(2), product(3),
            product(4),
            product(5, metacard=200),
        ]
        items = [
            guide_item(1),
            {**guide_item(2), "trend": 1.0},
            {**guide_item(3), "trend": 3.0},
            {**guide_item(4), "trend": 0, "avg30": None},
            {**guide_item(5), "trend": 99.0},
        ]
        row = build([card("1", ["foil"], 1)], items, products)[("1", "foil")]
        self.assertEqual(row["regular_median_trend_eur"], 2.0)
        self.assertEqual(row["regular_prints_count"], 2)


class HistoryTest(unittest.TestCase):
    @staticmethod
    def row(number, released, status="OK"):
        return {
            "collector_number": number, "finish": "foil", "price_status": status,
            "released_at": released, "cm_low_eur": 1, "cm_trend_eur": 2,
            "cm_avg7_eur": 3, "cm_avg30_eur": 4,
        }

    def setUp(self):
        self.rows = [self.row("old", "2024-01-01"), self.row("new", "2026-11-10"),
                     self.row("bad", "2024-01-01", status=up.STATUS_NO_PRICE)]
        self.first = up.select_history_rows(self.rows, [], date(2026, 11, 16))

    def test_first_snapshot_keeps_only_priced_rows(self):
        self.assertEqual({r["collector_number"]: r["reason"] for r in self.first},
                         {"old": "weekly", "new": "launch"})

    def test_same_day_is_not_duplicated(self):
        self.assertEqual(up.select_history_rows(self.rows, self.first, date(2026, 11, 16)), [])

    def test_same_week_only_records_launch_cards(self):
        rows = up.select_history_rows(self.rows, self.first, date(2026, 11, 18))
        self.assertEqual([r["collector_number"] for r in rows], ["new"])

    def test_next_week_records_every_priced_card(self):
        rows = up.select_history_rows(self.rows, self.first, date(2026, 11, 23))
        self.assertEqual({r["collector_number"] for r in rows}, {"old", "new"})

    def test_launch_window_ends_after_thirty_days(self):
        self.assertTrue(up.in_launch_window("2026-11-10", date(2026, 12, 10)))
        self.assertFalse(up.in_launch_window("2026-11-10", date(2026, 12, 11)))

    def test_preorder_cards_count_as_launch(self):
        self.assertTrue(up.in_launch_window("2027-01-15", date(2026, 11, 18)))


def price_row(number="1", low="10", trend="20", avg30="30", status="OK",
              finish="foil", released="2026-01-01", oracle="oracle-1", name=None):
    return {
        "collector_number": number, "card_name": name or f"Card {number}", "finish": finish,
        "oracle_id": oracle, "released_at": released, "artist": "Artist",
        "cardmarket_id": "1", "price_status": status, "cm_low_eur": low,
        "cm_trend_eur": trend, "cm_avg1_eur": "", "cm_avg7_eur": "",
        "cm_avg30_eur": avg30, "regular_median_trend_eur": "2",
        "regular_prints_count": "5", "price_guide_created_at": CREATED, "notes": "",
    }


def keyed(*rows):
    return {(r["collector_number"], r["finish"]): r for r in rows}


def drop(**changes):
    data = {
        "drop": "Test", "variant": "Foil", "status": "IN_STOCK",
        "official_price_eur": D("40"), "shipping_eur": D("5"), "other_costs_eur": D("0"),
        "cards": [{"collector_number": "1", "finish": "foil", "quantity": 3}],
        "selling": {"fee_rate": D("0.10"), "fixed_costs_eur": D("5"),
                    "quick_sale_discount": D("0.20"), "verified": True},
    }
    data.update(changes)
    return data


PRICES = {("1", "foil"): price_row()}
ERRORS = {"q10": -1.0, "q25": -0.5, "q50": 0.0, "q75": 0.5, "q90": 1.0, "n": 100}
MODEL = {
    "shrinkage": {"few_prior": 2, "many_prior": 2},
    "coefficients": {"nonfoil": [0.0, 1.0], "foil": [0.0, 1.0]},
    "residuals": {name: ERRORS for name in ("all", "no_prior", "few_prior", "many_prior", "prior_only")},
}


class AnalyzeTest(unittest.TestCase):
    def test_methodology_formulas(self):
        result = ad.analyze(drop(), PRICES, NOW)
        base = result["scenarios"]["base"]
        self.assertEqual(result["total_cost_C"], D("45.00"))
        self.assertEqual(base["gross_G"], D("60.00"))
        self.assertEqual(base["fees_F"], D("6.00"))
        self.assertEqual(base["net_income_N"], D("49.00"))
        self.assertEqual(base["profit_B"], D("4.00"))
        self.assertEqual(result["break_even_gross"], D("55.56"))

    def test_discount_applies_only_to_conservative_scenario(self):
        scenarios = ad.analyze(drop(), PRICES, NOW)["scenarios"]
        self.assertEqual(scenarios["conservador"]["gross_G"], D("24.00"))
        self.assertEqual(scenarios["media_30d"]["gross_G"], D("90.00"))

    def test_unknown_shipping_blocks_profit_but_keeps_known_cost(self):
        result = ad.analyze(drop(shipping_eur=None), PRICES, NOW)
        self.assertIsNone(result["total_cost_C"])
        self.assertEqual(result["known_cost"], D("40.00"))
        self.assertIsNone(result["scenarios"]["base"]["profit_B"])
        self.assertIsNone(result["break_even_gross"])

    def test_unknown_fees_are_not_treated_as_zero(self):
        result = ad.analyze(drop(selling={}), PRICES, NOW)
        base = result["scenarios"]["base"]
        self.assertIsNone(base["net_income_N"])
        self.assertEqual(base["margin_before_selling_costs"], D("15.00"))
        self.assertTrue(any("no son beneficio neto" in w for w in result["warnings"]))

    def test_missing_card_price_leaves_gross_empty(self):
        cards = [{"collector_number": "1", "finish": "foil"},
                 {"collector_number": "404", "finish": "foil"}]
        base = ad.analyze(drop(cards=cards), PRICES, NOW)["scenarios"]["base"]
        self.assertIsNone(base["gross_G"])
        self.assertEqual(base["missing_cards"], ["404"])

    def test_unreliable_price_status_is_ignored(self):
        prices = {("1", "foil"): price_row(status=up.STATUS_SHARED_ID)}
        self.assertIsNone(ad.analyze(drop(), prices, NOW)["scenarios"]["base"]["gross_G"])

    def test_sold_out_is_not_rankable(self):
        self.assertFalse(ad.analyze(drop(status="SOLD_OUT"), PRICES, NOW)["eligible_for_ranking"])

    def test_invalid_inputs_are_rejected(self):
        for changes in ({"status": "AVAILABLE"}, {"official_price_eur": D("-1")},
                        {"selling": {"fee_rate": D("1")}}, {"selling": "10%"},
                        {"cards": []}, {"cards": ["1"]}):
            with self.subTest(changes), self.assertRaises(ad.InputError):
                ad.analyze(drop(**changes), PRICES, NOW)

    def test_old_price_guide_warns(self):
        result = ad.analyze(drop(), PRICES, NOW + timedelta(days=3))
        self.assertTrue(any("antigua" in w for w in result["warnings"]))

    def test_prior_sld_uses_only_earlier_prints_of_same_card_and_finish(self):
        prices = keyed(
            price_row("1", trend="20"),
            price_row("2", trend="10", released="2024-01-01"),
            price_row("3", trend="50", released="2025-01-01"),
            price_row("4", trend="900", released="2027-01-01"),
            price_row("5", trend="800", released="2024-01-01", finish="nonfoil"),
            price_row("6", trend="700", released="2024-01-01", oracle="other"),
            price_row("7", trend="600", released="2024-01-01", status=up.STATUS_SHARED_ID),
        )
        result = ad.analyze(drop(), prices, NOW)
        prior = result["cards"][0]["prior_sld"]
        self.assertEqual(prior["count"], 2)
        self.assertEqual(prior["other_finish_count"], 1)
        self.assertEqual((prior["min_trend"], prior["median_trend"], prior["max_trend"]),
                         (D("10.00"), D("30.00"), D("50.00")))
        self.assertEqual(prior["premium_multiple"], D("15.0"))
        self.assertEqual(result["prior_sld_reference"]["median_total"], D("90.00"))
        self.assertEqual(result["prior_sld_reference"]["median_minus_known_cost"], D("45.00"))

    def art_prices(self):
        return keyed(
            price_row("1", trend="20"),
            *[price_row(str(n), trend=str(n * 10), released="2024-01-01") for n in (2, 3, 4, 5)],
        )

    def test_art_view_selects_position_inside_calibrated_range(self):
        for view, key in (("low", "low"), ("mid", "central"), ("high", "high")):
            cards = [{"collector_number": "1", "finish": "foil", "art_view": view}]
            result = ad.analyze(drop(cards=cards), self.art_prices(), NOW, MODEL)
            card = result["cards"][0]
            self.assertEqual(card["art_reference"], card["estimate"][key])
            self.assertEqual(result["estimate_totals"]["art_view"], card["estimate"][key] * 3 / 3)

    def test_art_view_does_not_change_profit(self):
        cards = [{"collector_number": "1", "finish": "foil", "art_view": "high"}]
        result = ad.analyze(drop(cards=cards), self.art_prices(), NOW, MODEL)
        self.assertEqual(result["scenarios"]["base"]["gross_G"], D("20.00"))

    def test_basic_lands_are_not_estimated(self):
        prices = keyed(price_row("1", name="Mountain"))
        cards = [{"collector_number": "1", "finish": "foil"}]
        result = ad.analyze(drop(cards=cards), prices, NOW, MODEL)
        self.assertIsNone(result["cards"][0]["estimate"])
        self.assertIsNone(result["estimate_totals"]["central"])

    def test_invalid_art_view_is_rejected(self):
        cards = [{"collector_number": "1", "finish": "foil", "art_view": "bonito"}]
        with self.assertRaises(ad.InputError):
            ad.analyze(drop(cards=cards), PRICES, NOW)

    def test_counts_prior_prints_below_regular_price(self):
        prices = keyed(price_row("1"), price_row("2", trend="1", released="2024-01-01"),
                       price_row("3", trend="9", released="2024-01-01"))
        prior = ad.analyze(drop(), prices, NOW)["cards"][0]["prior_sld"]
        self.assertEqual(prior["below_regular_count"], 1)

    def test_unreleased_card_can_be_found_by_name_without_inventing_price(self):
        prices = keyed(price_row("2", trend="10", name="Sol Ring // Sol Ring"))
        cards = [{"card_name": "sol ring", "finish": "foil"}]
        result = ad.analyze(drop(cards=cards), prices, NOW)
        self.assertEqual(result["cards"][0]["prior_sld"]["median_trend"], D("10.00"))
        self.assertIsNone(result["scenarios"]["base"]["gross_G"])

    def test_card_without_prior_sld_leaves_reference_empty(self):
        result = ad.analyze(drop(), PRICES, NOW)
        self.assertIsNone(result["prior_sld_reference"]["median_total"])
        self.assertEqual(result["prior_sld_reference"]["cards_without_prior_sld"], ["1"])
        self.assertIn("Sin Secret Lair anteriores", result["warnings"][0])

    def test_csv_columns_match_template(self):
        with (ROOT / "templates" / "market_data.csv").open(encoding="utf-8") as handle:
            self.assertEqual(tuple(next(csv.reader(handle))), ad.CSV_COLUMNS)


if __name__ == "__main__":
    unittest.main()
