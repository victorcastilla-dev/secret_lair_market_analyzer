import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import analyze_drop as ad  # noqa: E402
import backtest_pvp as bp  # noqa: E402
import drop_catalog as dc  # noqa: E402
import store_status as ss  # noqa: E402
import watch_drops as wd  # noqa: E402

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)
TODAY = date(2026, 11, 18)


def write(folder, text, name="file.csv"):
    path = Path(folder) / name
    path.write_text(text, encoding="utf-8")
    return path


class SeenDropsTest(unittest.TestCase):
    DROPS = [{"name": "A"}, {"name": "B"}]

    def test_first_run_creates_baseline_without_new_drops(self):
        self.assertEqual(dc.update_seen_drops(self.DROPS, None, "2026-11-18"), ({"A": None, "B": None}, []))

    def test_later_run_reports_only_unseen_drops(self):
        seen, new = dc.update_seen_drops(self.DROPS, {"A": None}, "2026-11-18")
        self.assertEqual((seen, new), ({"A": None, "B": "2026-11-18"}, ["B"]))

    def test_first_seen_date_is_kept(self):
        seen, new = dc.update_seen_drops(self.DROPS, {"A": "2026-10-01", "B": None}, "2026-11-18")
        self.assertEqual((seen["A"], new), ("2026-10-01", []))


class StoreStatusTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            return ss.load_store_status(write(folder, text), NOW)

    def test_valid_row_with_excel_format(self):
        entry = self.load('drop;status;pvp_eur;checked_at\nTest;in_stock;44,99;2026-11-18 10:00\n')["test"]
        self.assertEqual((entry["status"], entry["pvp"]), ("IN_STOCK", D("44.99")))

    def test_blank_price_is_allowed(self):
        self.assertIsNone(self.load("drop,status,pvp_eur,checked_at\nTest,SOLD_OUT,,2026-11-18 10:00\n")["test"]["pvp"])

    def test_invalid_rows_are_rejected(self):
        for row in ("Test,AVAILABLE,,2026-11-18 10:00", "Test,IN_STOCK,,2026-11-18",
                    "Test,IN_STOCK,,ayer", "Test,IN_STOCK,,2026-11-19 10:00"):
            with self.subTest(row), self.assertRaises(bp.InputError):
                self.load(f"drop,status,pvp_eur,checked_at\n{row}\n")

    def test_repeated_drop_is_rejected(self):
        row = "Test,IN_STOCK,,2026-11-18 10:00\n"
        with self.assertRaises(bp.InputError):
            self.load("drop,status,pvp_eur,checked_at\n" + row + row)

    def test_check_expires_after_24_hours(self):
        entry = {"status": "IN_STOCK", "checked_at": NOW - timedelta(hours=24)}
        self.assertEqual(ss.current_status(entry, NOW), ("IN_STOCK", True))
        entry["checked_at"] = NOW - timedelta(hours=24, minutes=1)
        self.assertEqual(ss.current_status(entry, NOW), ("UNVERIFIED", False))

    def test_missing_drop_is_unverified(self):
        self.assertEqual(ss.current_status(None, NOW), ("UNVERIFIED", False))


def price_row(number="1", name="Sol Ring", finish="foil", released="2026-11-10"):
    return {"collector_number": number, "card_name": name, "finish": finish, "oracle_id": "o1",
            "released_at": released, "artist": "A", "cardmarket_id": "1", "price_status": "OK",
            "cm_low_eur": "30", "cm_trend_eur": "40", "cm_avg1_eur": "", "cm_avg7_eur": "", "cm_avg30_eur": "40",
            "regular_median_trend_eur": "2", "regular_prints_count": "5",
            "price_guide_created_at": "2026-11-17T02:50:53+0100", "notes": ""}


def drop(name="Test", released="2026-11-10", card="Sol Ring", finish="foil", number="1"):
    return {"name": name, "release_date": released, "finish": finish, "sealed": None,
            "cards": [{"collector_number": number, "card_name": card, "finish": finish, "quantity": 1}]}


class AnalyzeStoreTest(unittest.TestCase):
    PRICES = {("1", "foil"): price_row()}
    PVP = {"manual": {"test": ("Test", D("50"))}, "tiers": {"nonfoil": D("34.99"), "foil": D("44.99")}}

    def analyze(self, entry, **changes):
        data = {"drop": "Test", "variant": "Foil", "cards": drop()["cards"], **changes}
        return ad.analyze(data, self.PRICES, NOW, pvp=self.PVP, store={"test": entry} if entry else {})

    def entry(self, status="IN_STOCK", hours=1, pvp=D("39.99")):
        return {"drop": "Test", "status": status, "checked_at": NOW - timedelta(hours=hours), "pvp": pvp}

    def test_recent_check_sets_status_and_price(self):
        result = self.analyze(self.entry())
        self.assertEqual((result["status"], result["official_price_P"], result["pvp_source"]),
                         ("IN_STOCK", D("39.99"), "store"))

    def test_expired_check_is_unverified_but_keeps_price(self):
        result = self.analyze(self.entry(hours=30))
        self.assertEqual((result["status"], result["eligible_for_ranking"]), ("UNVERIFIED", False))
        self.assertEqual(result["official_price_P"], D("39.99"))
        self.assertTrue(any("más de 24 horas" in w for w in result["warnings"]))

    def test_missing_status_is_unverified(self):
        self.assertEqual(self.analyze(None)["status"], "UNVERIFIED")

    def test_conflicting_status_is_reported(self):
        result = self.analyze(self.entry(status="SOLD_OUT"), status="IN_STOCK")
        self.assertTrue(any("no coincide" in w for w in result["warnings"]))


class WatchlistTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            return wd.load_watchlist(write(folder, text))

    def test_finish_defaults_to_any(self):
        self.assertEqual(self.load("card_name\nSol Ring\n")[0]["finish"], "any")

    def test_invalid_rows_are_rejected(self):
        for text in ("card_name,finish\nSol Ring,brillante\n", "card_name\nSol Ring\nsol ring\n", "name\nSol Ring\n"):
            with self.subTest(text), self.assertRaises(bp.InputError):
                self.load(text)

    def test_missing_file_means_empty_watchlist(self):
        self.assertEqual(wd.load_watchlist(Path("no-existe.csv")), [])

    def matches(self, item_finish="any", drops=None, rows=None, seen=None):
        item = {"card_name": "Sol Ring", "key": "sol ring", "finish": item_finish, "notes": ""}
        return wd.watch_matches([item], drops or [], rows or [], seen or {}, TODAY)[0]

    def test_recent_drop_with_watched_card_raises_alert(self):
        match = self.matches(drops=[drop("New"), drop("Old", released="2021-01-01", number="2")])
        self.assertEqual((match["alerts"], match["total_drops"], match["latest_release"]),
                         (["New"], 2, "2026-11-10"))

    def test_upcoming_drop_raises_alert(self):
        self.assertEqual(self.matches(drops=[drop("Soon", released="2027-01-15")])["alerts"], ["Soon"])

    def test_old_drop_first_seen_recently_raises_alert(self):
        match = self.matches(drops=[drop("Late", released="2021-01-01")], seen={"Late": "2026-11-17"})
        self.assertEqual(match["alerts"], ["Late"])

    def test_finish_filter_is_respected(self):
        self.assertEqual(self.matches("nonfoil", drops=[drop("New")])["alerts"], [])

    def test_reversible_card_name_matches(self):
        self.assertEqual(self.matches(drops=[drop("New", card="Sol Ring // Sol Ring")])["alerts"], ["New"])

    def test_recent_print_without_drop_is_reported(self):
        rows = [price_row("9"), price_row("8", released="2021-01-01")]
        self.assertEqual(self.matches(rows=rows)["unassigned_prints"], ["9"])

    def test_assigned_print_is_not_reported_as_unassigned(self):
        self.assertEqual(self.matches(drops=[drop("New", number="9")], rows=[price_row("9")])["unassigned_prints"], [])


class RankingTest(unittest.TestCase):
    def item(self, name, status="UNVERIFIED", margin="5", low="1", watched=()):
        return {"drop": name, "status": status, "margin": D(margin) if margin else None,
                "conservative_margin": D(low) if low else None, "watched": list(watched)}

    def test_candidates_are_recent_new_or_recorded_drops(self):
        drops = [drop("Recent"), drop("Old", released="2021-01-01"), drop("Stored", released="2021-01-01")]
        names = [d["name"] for d in wd.candidates(drops, {}, {"stored": {}}, TODAY)]
        self.assertEqual(names, ["Recent", "Stored"])

    def test_unverified_drop_is_never_confirmed(self):
        groups = wd.classify([self.item("A"), self.item("B", status="IN_STOCK"), self.item("C", margin="-1"),
                              self.item("D", status="SOLD_OUT")])
        self.assertEqual({k: [i["drop"] for i in v] for k, v in groups.items()},
                         {"confirmed": ["B"], "check": ["A"], "no_margin": ["C"], "unavailable": ["D"]})

    def test_watched_card_is_checked_even_without_margin(self):
        groups = wd.classify([self.item("A", margin="-1", watched=["Sol Ring"])])
        self.assertEqual([i["drop"] for i in groups["check"]], ["A"])

    def test_best_conservative_margin_comes_first(self):
        groups = wd.classify([self.item("A", low="1"), self.item("B", low="9"), self.item("C", low=None)])
        self.assertEqual([i["drop"] for i in groups["check"]], ["B", "A", "C"])

    def test_value_prefers_real_prices_then_estimate_then_prior_versions(self):
        result = {"scenarios": {"base": {"gross_G": D("40")}, "conservador": {"gross_G": D("30")}},
                  "estimate_totals": {"central": D("20"), "low": D("10")},
                  "prior_sld_reference": {"median_total": D("9"), "min_total": D("5")}}
        self.assertEqual(wd.drop_value(result), (D("40"), D("30"), "precio real"))
        result["scenarios"]["base"]["gross_G"] = None
        self.assertEqual(wd.drop_value(result), (D("20"), D("10"), "estimación"))
        result["estimate_totals"]["central"] = None
        self.assertEqual(wd.drop_value(result), (D("9"), D("5"), "versiones anteriores"))


if __name__ == "__main__":
    unittest.main()
