import math
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import analyze_drop as ad  # noqa: E402
import drop_catalog as dc  # noqa: E402
import estimator as es  # noqa: E402

CREATED = "2026-11-17T02:50:53+0100"
NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)


def mtgjson():
    cards = [
        {"uuid": "c1", "name": "Sol Ring", "number": "10", "finishes": ["nonfoil", "foil"],
         "identifiers": {"scryfallId": "s1"}},
        {"uuid": "c2", "name": "Arcane Signet", "number": "11", "finishes": ["nonfoil", "foil"],
         "identifiers": {"scryfallId": "s2"}},
    ]
    entries = [{"uuid": "c1", "count": 1}, {"uuid": "c2", "count": 2}]
    foil_entries = [{**e, "isFoil": True} for e in entries]
    return {
        "cards": cards,
        "sealedProduct": [
            {"uuid": "p1", "name": "Secret Lair Drop Test", "identifiers": {"mcmId": "500"}},
            {"uuid": "p2", "name": "Secret Lair Drop Test Foil", "identifiers": {}},
            {"uuid": "p3", "name": "Secret Lair Drop Jp Japanese", "identifiers": {"mcmId": "600"}},
        ],
        "decks": [
            {"name": "Test", "type": "Secret Lair Drop", "releaseDate": "2025-01-01",
             "mainBoard": entries, "sideBoard": [], "sealedProductUuids": ["p1"]},
            {"name": "Test Foil Edition", "type": "Secret Lair Drop", "releaseDate": "2025-01-01",
             "mainBoard": foil_entries, "sideBoard": [], "sealedProductUuids": ["p2"]},
            {"name": "Jp", "type": "Secret Lair Drop", "releaseDate": "2025-01-01",
             "mainBoard": entries, "sideBoard": [], "sealedProductUuids": ["p3"]},
            {"name": "A Deck", "type": "Commander Deck", "releaseDate": "2025-01-01",
             "mainBoard": entries, "sideBoard": [], "sealedProductUuids": []},
        ],
    }


GUIDE = {"priceGuides": [{"idProduct": 500, "low": 20, "trend": 30, "avg30": 31,
                          "low-foil": 40, "trend-foil": 50, "avg30-foil": 51}]}
ROWS = [
    {"scryfall_id": "s1", "collector_number": "SR1", "finish": "nonfoil", "price_status": "OK", "cm_trend_eur": 10},
    {"scryfall_id": "s2", "collector_number": "AS1", "finish": "nonfoil", "price_status": "OK", "cm_trend_eur": 15},
]


class DropCatalogTest(unittest.TestCase):
    def setUp(self):
        self.drops = {d["name"]: d for d in dc.build_drops(mtgjson(), GUIDE, ROWS)}

    def test_only_individual_drops_are_included(self):
        self.assertNotIn("A Deck", self.drops)

    def test_cards_use_scryfall_numbers_finish_and_quantity(self):
        self.assertEqual(self.drops["Test"]["cards"][1],
                         {"collector_number": "AS1", "card_name": "Arcane Signet",
                          "finish": "nonfoil", "quantity": 2})
        self.assertEqual(self.drops["Test Foil Edition"]["cards"][0]["finish"], "foil")

    def test_foil_edition_uses_foil_fields_of_base_product(self):
        sealed = self.drops["Test Foil Edition"]["sealed"]
        self.assertEqual((sealed["low"], sealed["trend"], sealed["source"]),
                         (40, 50, "foil_fields_of_base_product"))
        self.assertEqual(self.drops["Test"]["sealed"]["trend"], 30)

    def test_japanese_product_is_not_used(self):
        self.assertIsNone(self.drops["Jp"]["sealed"])

    def test_variant_selects_edition(self):
        drops = list(self.drops.values())
        self.assertEqual(dc.find_drops(drops, "test", "Foil")[0]["name"], "Test Foil Edition")
        self.assertEqual(dc.find_drops(drops, "test", "Non-foil")[0]["name"], "Test")
        self.assertEqual(dc.find_drops(drops, "Test")[0]["name"], "Test")

    def test_missing_edition_is_not_replaced_by_another_finish(self):
        self.assertEqual(dc.find_drops(list(self.drops.values()), "Jp", "Foil"), [])

    def test_sealed_statistics_compare_singles_with_sealed(self):
        stats = dc.sealed_statistics([self.drops["Test"]], ROWS)
        self.assertEqual(stats["drops"], 1)
        self.assertAlmostEqual(stats["median_singles_to_sealed"], 40 / 30, places=3)
        self.assertEqual(stats["share_singles_above_sealed"], 1)


def estimator_row(number, released, trend, regular=2, oracle="o1", finish="foil", name="Card"):
    return {"collector_number": number, "released_at": released, "cm_trend_eur": trend,
            "regular_median_trend_eur": regular, "oracle_id": oracle, "finish": finish,
            "card_name": name, "price_status": "OK"}


ERRORS = {"q10": -1.0, "q25": -0.5, "q50": 0.1, "q75": 0.5, "q90": 1.0, "n": 100}
MODEL = {"shrinkage": {"few_prior": 2, "many_prior": 2}, "coefficients": {"nonfoil": [1.0, 0.5], "foil": [1.0, 0.5]},
         "residuals": {name: ERRORS for name in ("all", "no_prior", "few_prior", "many_prior", "prior_only")}}


class EstimatorTest(unittest.TestCase):
    def test_observations_use_only_earlier_prints_and_skip_basic_lands(self):
        rows = [estimator_row("1", "2023-01-01", 10), estimator_row("2", "2024-01-01", 30),
                estimator_row("3", "2024-01-01", 50), estimator_row("4", "2023-01-01", 5, name="Forest", oracle="o2")]
        items = {o["trend"]: o for o in es.observations(rows)}
        self.assertEqual(len(items), 3)
        self.assertEqual(items[10.0]["prior_count"], 0)
        self.assertEqual((items[30.0]["prior_count"], items[30.0]["prior_median"]), (1, 10.0))

    def test_prediction_weights_prior_prints_more_as_they_increase(self):
        few = es.log_prediction(MODEL["coefficients"], MODEL["shrinkage"], "foil", 4.0, 100.0, 1)
        many = es.log_prediction(MODEL["coefficients"], MODEL["shrinkage"], "foil", 4.0, 100.0, 8)
        self.assertLess(abs(math.log(100) - many), abs(math.log(100) - few))

    def test_zero_shrinkage_uses_only_prior_prints(self):
        shrinkage = {"few_prior": 2, "many_prior": 0}
        predicted = es.log_prediction(MODEL["coefficients"], shrinkage, "foil", 4.0, 100.0, 5)
        self.assertAlmostEqual(predicted, math.log(100))

    def test_snow_covered_basics_are_not_estimated(self):
        rows = [estimator_row("1", "2023-01-01", 10, name="Snow-Covered Island")]
        self.assertEqual(es.observations(rows), [])

    def test_estimate_works_without_prior_prints(self):
        result = es.estimate(MODEL, "foil", 4.0, None, 0)
        self.assertEqual(result["basis"], "no_prior")
        self.assertAlmostEqual(result["central"], math.exp(1 + 0.5 * math.log(4) + 0.1))
        self.assertLess(result["low"], result["central"])
        self.assertLess(result["central"], result["high"])

    def test_estimate_needs_some_signal(self):
        self.assertIsNone(es.estimate(MODEL, "foil", None, None, 0))

    def test_backtest_trains_only_on_older_prints(self):
        rows = []
        for i in range(120):
            year = 2023 if i < 80 else 2025
            regular = 1 + i % 10
            rows.append(estimator_row(str(i), f"{year}-01-{1 + i % 28:02d}", regular * 3 * (1 + (i % 3) / 10),
                                      regular=regular, oracle=f"o{i}"))
        result = es.backtest(es.observations(rows))
        self.assertEqual((result["train_prints"], result["test_prints"]), (80, 40))
        self.assertLess(result["median_error_multiple"], 1.5)


def price_row(number, finish="foil", low="10", trend="20", name="Sol Ring"):
    return {"collector_number": number, "card_name": name, "finish": finish, "oracle_id": f"o{number}",
            "released_at": "2026-01-01", "artist": "A", "cardmarket_id": "1", "price_status": "OK",
            "cm_low_eur": low, "cm_trend_eur": trend, "cm_avg1_eur": "", "cm_avg7_eur": "", "cm_avg30_eur": "25",
            "regular_median_trend_eur": "2", "regular_prints_count": "5",
            "price_guide_created_at": CREATED, "notes": ""}


PRICES = {("1", "foil"): price_row("1"), ("2", "foil"): price_row("2", low="5", trend="10", name="Arcane Signet")}
CATALOG = {
    "sealed_statistics": {"drops": 10, "median_singles_to_sealed": 1.03, "share_singles_above_sealed": 0.54},
    "drops": [{"name": "Test Foil Edition", "release_date": "2026-01-01", "finish": "foil",
               "sealed": {"cardmarket_id": 5, "source": "own", "low": 12, "trend": 25, "avg30": 26},
               "cards": [{"collector_number": "1", "card_name": "Sol Ring", "finish": "foil", "quantity": 1},
                         {"collector_number": "2", "card_name": "Arcane Signet", "finish": "foil", "quantity": 1}]}],
}


def drop(**changes):
    return {"drop": "Test", "variant": "Foil", "status": "IN_STOCK", "official_price_eur": D("20"),
            "shipping_eur": D("5"), "other_costs_eur": D("0"), **changes}


class DropAnalysisTest(unittest.TestCase):
    def analyze(self, **changes):
        return ad.analyze(drop(**changes), PRICES, NOW, MODEL, {}, CATALOG)

    def test_cards_are_detected_from_catalog(self):
        result = self.analyze()
        self.assertTrue(result["drop_detected"])
        self.assertEqual(result["drop"], "Test Foil Edition")
        self.assertEqual(result["scenarios"]["base"]["gross_G"], D("30.00"))

    def test_unknown_drop_without_cards_is_rejected(self):
        with self.assertRaises(ad.InputError):
            ad.analyze(drop(drop="Nothing"), PRICES, NOW, MODEL, {}, CATALOG)

    def test_open_when_singles_win_in_both_scenarios(self):
        decision = self.analyze()["open_or_keep"]
        self.assertEqual(decision["decision"], "ABRIR")
        self.assertEqual((decision["open_advantage_low"], decision["open_advantage_base"]), (D("3.00"), D("5.00")))

    def test_keep_sealed_when_sealed_wins_in_both_scenarios(self):
        decision = self.analyze(sealed_low_eur=D("20"), sealed_trend_eur=D("40"))["open_or_keep"]
        self.assertEqual((decision["decision"], decision["sealed_source"]), ("MANTENER_SELLADO", "manual"))

    def test_mixed_signals_are_a_grey_zone(self):
        decision = self.analyze(sealed_low_eur=D("20"), sealed_trend_eur=D("25"))["open_or_keep"]
        self.assertEqual(decision["decision"], "ZONA_GRIS")

    def test_net_comparison_uses_each_exit_costs(self):
        selling = {"fee_rate": D("0.10"), "fixed_costs_eur": D("4"), "sealed_fixed_costs_eur": D("2")}
        decision = self.analyze(selling=selling)["open_or_keep"]
        self.assertEqual(decision["basis"], "neto")
        self.assertEqual(decision["open_advantage_base"], D("2.50"))
        self.assertEqual(decision["sealed_profit_base"], D("-4.50"))

    def test_missing_sealed_price_gives_no_decision(self):
        catalog = {**CATALOG, "drops": [{**CATALOG["drops"][0], "sealed": None}]}
        result = ad.analyze(drop(), PRICES, NOW, MODEL, {}, catalog)
        self.assertEqual(result["open_or_keep"]["decision"], "SIN_DATOS")

    def test_card_without_sld_uses_regular_reference_by_name(self):
        cards = [{"card_name": "Brand New Card", "finish": "foil"}]
        result = ad.analyze(drop(drop="Otro", cards=cards), PRICES, NOW, MODEL, {"brand new card": D("4")}, CATALOG)
        self.assertEqual(result["cards"][0]["estimate"]["basis"], "no_prior")
        self.assertIsNone(result["scenarios"]["base"]["gross_G"])


if __name__ == "__main__":
    unittest.main()
