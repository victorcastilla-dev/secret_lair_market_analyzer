import http.client
import json
import re
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import app as ap  # noqa: E402
import store_status as ss  # noqa: E402

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)


def item(status="UNVERIFIED", margin="5", low="1", watched=()):
    return {"status": status, "margin": D(margin) if margin is not None else None,
            "conservative_margin": D(low) if low is not None else None, "watched": list(watched)}


class VerdictTest(unittest.TestCase):
    def code(self, **changes):
        return ap.verdict(item(**changes))["code"]

    def test_confirmed_drop_with_prudent_margin_is_good(self):
        self.assertEqual(self.code(status="IN_STOCK"), "good")

    def test_confirmed_drop_with_prudent_loss_is_risky(self):
        self.assertEqual(self.code(status="PREORDER", low="-3"), "maybe")

    def test_confirmed_drop_without_margin_does_not_pay(self):
        self.assertEqual(self.code(status="IN_STOCK", margin="-1", low="-3"), "bad")

    def test_unverified_drop_is_never_good(self):
        self.assertEqual(self.code(), "check")

    def test_sold_out_drop_is_out_even_with_margin(self):
        self.assertEqual(self.code(status="SOLD_OUT"), "out")

    def test_missing_value_is_unknown(self):
        self.assertEqual(self.code(margin=None, low=None), "unknown")

    def test_watched_card_asks_for_a_check(self):
        self.assertEqual(self.code(margin="-1", low="-3", watched=["Sol Ring"]), "check")

    def test_best_verdicts_are_listed_first(self):
        groups = {"a": [item(margin="-1", low="-3"), item(status="IN_STOCK")]}
        self.assertEqual([i["verdict"]["code"] for i in ap.present_items(groups)], ["good", "bad"])


class LanguageTest(unittest.TestCase):
    def test_server_texts_exist_in_both_languages(self):
        self.assertEqual(set(ap.TEXTS["es"]), set(ap.TEXTS["en"]))

    def test_verdict_is_translated_without_changing_its_code(self):
        es, en = ap.verdict(item(status="IN_STOCK")), ap.verdict(item(status="IN_STOCK"), "en")
        self.assertEqual((es["code"], en["code"], en["title"]), ("good", "good", "Good opportunity"))

    def test_unknown_language_falls_back_to_spanish(self):
        self.assertEqual(ap.verdict(item(), "fr")["title"], ap.verdict(item())["title"])

    def test_page_texts_exist_in_both_languages(self):
        page = (ROOT / "tools" / "app_page.html").read_text(encoding="utf-8")
        blocks = {lang: re.search(r"\n  " + lang + r": \{(.*?)\n  \}", page, re.S).group(1) for lang in ("es", "en")}
        keys = {lang: set(re.findall(r'"?([\w.]+(?: [\wáéíóú]+)*)"?: "', block)) for lang, block in blocks.items()}
        self.assertEqual(keys["es"], keys["en"])
        used = set(re.findall(r'data-i18n(?:-html)?="([^"]+)"', page)) | set(re.findall(r'\bt\("([^"]+[^".])"', page))
        self.assertEqual(used - keys["es"], set())


class RecordStoreTest(unittest.TestCase):
    def test_check_is_saved_and_price_and_other_rows_are_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "store.csv"
            path.write_text("drop,status,pvp_eur,checked_at,notes\nA,IN_STOCK,44.99,2026-11-18 10:00,nota\n"
                            "B,PREORDER,,2026-11-18 09:00,\n", encoding="utf-8")
            ss.record_store_check(path, "A", "SOLD_OUT", None, NOW)
            entries = ss.load_store_status(path, NOW)
            self.assertEqual((entries["a"]["status"], entries["a"]["pvp"], entries["a"]["notes"]),
                             ("SOLD_OUT", D("44.99"), "nota"))
            self.assertEqual(entries["b"]["status"], "PREORDER")
            self.assertEqual(ss.current_status(entries["a"], NOW + timedelta(hours=1)), ("SOLD_OUT", True))


class StoreLinkTest(unittest.TestCase):
    URL = "https://secretlair.wizards.com/eu/en/product/123/drop-a"

    def test_link_is_saved_replaced_and_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "links.json"
            self.assertEqual(ss.save_store_link(path, "Drop A", self.URL), self.URL)
            ss.save_store_link(path, "Drop B", self.URL + "-b")
            self.assertEqual(ss.load_store_links(path)[ss.normalize_drop_name("Drop A")]["url"], self.URL)
            self.assertIsNone(ss.save_store_link(path, "drop a", "  "))
            self.assertEqual(list(ss.load_store_links(path)), [ss.normalize_drop_name("Drop B")])

    def test_only_official_https_links_are_accepted(self):
        for bad in ("http://secretlair.wizards.com/eu", "https://secretlair.wizards.com.evil.example/",
                    "javascript:alert(1)", "https://user@secretlair.wizards.com/", "secretlair.wizards.com/eu"):
            with self.subTest(bad=bad), self.assertRaises(ss.InputError):
                ss.clean_store_url(bad)

    def test_items_get_their_saved_link(self):
        with tempfile.TemporaryDirectory() as folder:
            app = ap.App(Path(folder))
            ss.save_store_link(app.links_path, "Drop A", self.URL)
            items = app.with_links([{"drop": "DROP A"}, {"drop": "Drop C"}])
            self.assertEqual([i["store_url"] for i in items], [self.URL, None])


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.data = Path(self.folder.name)
        names = {"sol ring": "Sol Ring", "smothering tithe": "Smothering Tithe"}
        (self.data / "card_names.json").write_text(json.dumps({"names": names}), encoding="utf-8")
        self.app = ap.App(self.data)
        self.server = ap.create_server(self.app, 18765)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        status, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.token = re.search(r'const TOKEN = "([^"]+)"', page).group(1)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.folder.cleanup()

    def request(self, method, path, body=None, token=None, host=None, lang=None):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if lang:
            headers["X-App-Lang"] = lang
        if token:
            headers["X-App-Token"] = token
        client.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = client.getresponse()
        text = response.read().decode("utf-8")
        client.close()
        return response.status, text

    def test_server_only_listens_on_this_computer(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_foreign_host_is_rejected(self):
        self.assertEqual(self.request("GET", "/", host="evil.example")[0], 403)

    def test_post_without_token_is_rejected(self):
        self.assertEqual(self.request("POST", "/api/watch/add", {"name": "Sol Ring"})[0], 403)
        self.assertFalse((self.data / "watchlist.csv").exists())

    def test_unknown_card_is_rejected_with_suggestion(self):
        status, text = self.request("POST", "/api/watch/add", {"name": "Smothering Tide"}, self.token)
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(text)["options"][0], "Smothering Tithe")
        self.assertIn("No existe", json.loads(text)["error"])

    def test_errors_follow_the_chosen_language(self):
        status, text = self.request("POST", "/api/watch/add", {"name": "Smothering Tide"}, self.token, lang="en")
        self.assertEqual((status, json.loads(text)["error"]), (400, "There is no card called “Smothering Tide”."))
        self.assertEqual(json.loads(self.request("GET", "/nothing", lang="en")[1])["error"], "Not found.")

    def test_card_can_be_added_once_and_removed(self):
        status, text = self.request("POST", "/api/watch/add", {"name": "sol ring"}, self.token)
        self.assertEqual((status, json.loads(text)["added"]), (200, "Sol Ring"))
        self.assertEqual(self.request("POST", "/api/watch/add", {"name": "SOL RING"}, self.token)[0], 400)
        self.assertEqual(self.request("POST", "/api/watch/remove", {"name": "Sol Ring"}, self.token)[0], 200)
        self.assertEqual(ap.wd.load_watchlist(self.data / "watchlist.csv"), [])

    def test_empty_app_asks_to_download_data(self):
        status, text = self.request("GET", "/api/state")
        self.assertEqual((status, json.loads(text)["ready"]), (200, False))


if __name__ == "__main__":
    unittest.main()
