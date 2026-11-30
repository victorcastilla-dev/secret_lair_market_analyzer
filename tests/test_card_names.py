import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import analyze_drop as ad  # noqa: E402
import backtest_pvp as bp  # noqa: E402
import card_names as cn  # noqa: E402

NAMES = {"smothering tithe": "Smothering Tithe", "sol ring": "Sol Ring", "rhystic study": "Rhystic Study"}


class BuildNamesTest(unittest.TestCase):
    def test_names_come_from_both_sources_without_versions_or_back_faces(self):
        catalog = {"products": [{"name": "Sol Ring (V.3)"}, {"name": "Delver of Secrets // Insectile Aberration"}]}
        names = cn.build_card_names([{"name": "Rhystic Study // Rhystic Study"}], catalog)
        self.assertEqual(names, {"sol ring": "Sol Ring", "delver of secrets": "Delver of Secrets",
                                 "rhystic study": "Rhystic Study"})


class RequireKnownCardsTest(unittest.TestCase):
    def test_existing_cards_pass_regardless_of_capitals(self):
        cn.require_known_cards(["SOL RING", "rhystic study"], NAMES)

    def test_misspelled_card_is_rejected_with_suggestion(self):
        with self.assertRaisesRegex(bp.InputError, "Smothering Tide.*no existe.*Smothering Tithe"):
            cn.require_known_cards(["Smothering Tide"], NAMES)

    def test_every_unknown_card_is_listed(self):
        with self.assertRaises(bp.InputError) as caught:
            cn.require_known_cards(["Smothering Tide", "Sol Ring", "Zzzzzz"], NAMES)
        self.assertIn("Smothering Tide", str(caught.exception))
        self.assertIn("Zzzzzz", str(caught.exception))
        self.assertNotIn("`Sol Ring`", str(caught.exception))


class AnalyzeCardNamesTest(unittest.TestCase):
    NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)

    def analyze(self, card):
        data = {"drop": "Test", "variant": "Foil", "status": "UNVERIFIED", "cards": [card]}
        return ad.analyze(data, {}, self.NOW, card_names=NAMES)

    def test_manual_card_must_exist(self):
        with self.assertRaises(bp.InputError):
            self.analyze({"card_name": "Smothering Tide", "finish": "foil"})

    def test_existing_manual_card_is_accepted(self):
        self.assertEqual(self.analyze({"card_name": "Sol Ring", "finish": "foil"})["cards"][0]["card_name"], "Sol Ring")


if __name__ == "__main__":
    unittest.main()
