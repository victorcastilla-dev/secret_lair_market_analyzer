#!/usr/bin/env python3
"""Aplicación local y sencilla para usar el analizador desde el navegador.

Solo escucha en este ordenador. No accede a la tienda oficial: el usuario la
visita por su cuenta y marca aquí lo que ha visto.
"""
from __future__ import annotations

import argparse
import json
import secrets
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import analyze_drop as ad
import watch_drops as wd
from backtest_pvp import InputError, parse_price
from card_names import load_card_names, suggestions
from drop_catalog import find_drops, normalize_card_name, normalize_drop_name
from store_status import load_store_links, record_store_check, save_store_link

TOOLS_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = TOOLS_DIR.parent / "data"
FIRST_PORT = 8765
PORT_ATTEMPTS = 20
MAX_BODY_BYTES = 65536
STORE_CHOICES = ("IN_STOCK", "PREORDER", "SOLD_OUT")
REQUIRED_FILES = ("sld_drops.json", "seen_drops.json", "sld_prices.csv", "estimator_model.json",
                  "regular_references.csv", "card_names.json")
VERDICT_ORDER = ("good", "maybe", "check", "unknown", "soon", "bad", "out")
LANGUAGES = ("es", "en")
TEXTS = {
    "es": {
        "exit.ABRIR": "Vender las cartas por separado",
        "exit.MANTENER_SELLADO": "Venderlo cerrado, sin abrir",
        "exit.ZONA_GRIS": "Ninguna opción es claramente mejor",
        "exit.SIN_DATOS": "Todavía no hay precios suficientes para compararlo",
        "verdict.out": ("Agotado", "Ya no se puede comprar en la tienda oficial."),
        "verdict.soon": ("Próximamente", "Todavía no se puede comprar."),
        "verdict.watched_no_data": ("Lleva una carta que vigilas", "No hay datos suficientes para calcular su margen."),
        "verdict.unknown": ("Sin datos suficientes", "Aún no se puede calcular si compensa."),
        "verdict.good": ("Buena oportunidad", "Deja margen incluso en el caso prudente."),
        "verdict.maybe": ("Interesante, con riesgo", "Puede dar beneficio, pero en el caso prudente perderías dinero."),
        "verdict.bad": ("No compensa", "El valor estimado no cubre el precio y los costes."),
        "verdict.check": ("Comprueba si sigue a la venta", "Parece interesante. Míralo en la tienda y marca lo que veas."),
        "verdict.watched": ("Lleva una carta que vigilas", "No parece rentable, pero contiene una carta de tu lista."),
        "error.download": "No se han podido descargar los precios. Comprueba tu conexión a Internet e inténtalo de nuevo.",
        "error.timeout": "La actualización ha tardado demasiado. Inténtalo de nuevo más tarde.",
        "error.empty_card": "Escribe el nombre de una carta.",
        "error.no_card": "No existe ninguna carta llamada “{name}”.",
        "error.already_watched": "Ya estás vigilando {name}.",
        "error.no_drop": "No se encuentra ese drop.",
        "error.bad_choice": "Elige una opción válida.",
        "error.bad_price": "El precio no es válido.",
        "error.bad_link": "El enlace debe ser de la tienda oficial y empezar por https://secretlair.wizards.com/",
        "error.no_data": "Primero hay que actualizar los precios.",
        "error.unexpected": "Ha ocurrido un error inesperado. Pulsa “Actualizar precios” y vuelve a intentarlo.",
        "error.forbidden": "Acceso no permitido.",
        "error.not_found": "No encontrado.",
        "error.too_big": "Petición demasiado grande.",
        "error.bad_request": "Petición no válida.",
    },
    "en": {
        "exit.ABRIR": "Sell the cards one by one",
        "exit.MANTENER_SELLADO": "Sell it sealed, unopened",
        "exit.ZONA_GRIS": "Neither option is clearly better",
        "exit.SIN_DATOS": "There are not enough prices to compare yet",
        "verdict.out": ("Sold out", "It can no longer be bought in the official store."),
        "verdict.soon": ("Coming soon", "It cannot be bought yet."),
        "verdict.watched_no_data": ("Includes a card you watch", "There is not enough data to work out its margin."),
        "verdict.unknown": ("Not enough data", "It is not yet possible to tell whether it pays off."),
        "verdict.good": ("Good opportunity", "It leaves a margin even in the cautious case."),
        "verdict.maybe": ("Interesting, but risky", "It may make a profit, but in the cautious case you would lose money."),
        "verdict.bad": ("Not worth it", "The estimated value does not cover the price and costs."),
        "verdict.check": ("Check if it is still on sale", "It looks interesting. Look at it in the store and mark what you see."),
        "verdict.watched": ("Includes a card you watch", "It does not look profitable, but it has a card from your list."),
        "error.download": "The prices could not be downloaded. Check your Internet connection and try again.",
        "error.timeout": "The update took too long. Try again later.",
        "error.empty_card": "Type the name of a card.",
        "error.no_card": "There is no card called “{name}”.",
        "error.already_watched": "You are already watching {name}.",
        "error.no_drop": "That drop cannot be found.",
        "error.bad_choice": "Choose a valid option.",
        "error.bad_price": "The price is not valid.",
        "error.bad_link": "The link must be from the official store and start with https://secretlair.wizards.com/",
        "error.no_data": "You need to update the prices first.",
        "error.unexpected": "Something unexpected went wrong. Press “Update prices” and try again.",
        "error.forbidden": "Access not allowed.",
        "error.not_found": "Not found.",
        "error.too_big": "Request too large.",
        "error.bad_request": "Invalid request.",
    },
}


def text(lang: str, key: str, **values: str):
    entry = TEXTS.get(lang, TEXTS["es"])[key]
    return entry.format(**values) if isinstance(entry, str) else entry


def verdict_key(item: dict) -> str:
    """Elige la recomendación en lenguaje sencillo a partir del resultado técnico."""
    status, margin, low = item["status"], item["margin"], item["conservative_margin"]
    if status in ("SOLD_OUT", "RETIRED"):
        return "out"
    if status == "COMING_SOON":
        return "soon"
    if margin is None:
        return "watched_no_data" if item["watched"] else "unknown"
    if status in ad.RANKABLE_STATUSES:
        if low is not None and low > 0:
            return "good"
        return "maybe" if margin > 0 else "bad"
    if margin > 0:
        return "check"
    return "watched" if item["watched"] else "bad"


def verdict(item: dict, lang: str = "es") -> dict:
    key = verdict_key(item)
    title, explanation = text(lang, "verdict." + key)
    code = {"watched_no_data": "check", "watched": "check"}.get(key, key)
    return {"code": code, "title": title, "text": explanation}


def present_items(groups: dict, lang: str = "es") -> list[dict]:
    items = [{**item, "verdict": verdict(item, lang)} for values in groups.values() for item in values]

    def order(item: dict) -> tuple[int, bool, Decimal]:
        margin = item["conservative_margin"]
        return (VERDICT_ORDER.index(item["verdict"]["code"]), margin is None,
                -(margin if margin is not None else Decimal(0)))

    return sorted(items, key=order)


class App:
    def __init__(self, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.data_dir = data_dir
        self.lock = threading.Lock()
        self.update_state = {"running": False, "error": None}

    @property
    def watchlist_path(self) -> Path:
        return self.data_dir / "watchlist.csv"

    @property
    def links_path(self) -> Path:
        return self.data_dir / "store_links.json"

    def with_links(self, items: list[dict]) -> list[dict]:
        links = load_store_links(self.links_path)
        return [{**item, "store_url": links.get(normalize_drop_name(item["drop"]), {}).get("url")} for item in items]

    def ready(self) -> bool:
        return all((self.data_dir / name).exists() for name in REQUIRED_FILES)

    def now(self) -> datetime:
        return datetime.now().astimezone()

    def context(self) -> dict:
        return wd.load_context(self.now(), self.data_dir)

    def update_status(self, lang: str) -> dict:
        error = self.update_state["error"]
        return {"running": self.update_state["running"], "error": text(lang, error) if error else None}

    def state(self, lang: str = "es") -> dict:
        if not self.ready():
            return {"ready": False, "update": self.update_status(lang)}
        now = self.now()
        report = wd.build_report(self.context(), wd.DEFAULT_SELLING_COST, now)
        return {
            "ready": True,
            "update": self.update_status(lang),
            "guide": report["guide"],
            "selling_cost": wd.DEFAULT_SELLING_COST,
            "items": self.with_links(present_items(report["groups"], lang)),
            "watch": report["matches"],
        }

    def start_update(self, lang: str = "es") -> dict:
        with self.lock:
            if not self.update_state["running"]:
                self.update_state = {"running": True, "error": None}
                threading.Thread(target=self.run_update, daemon=True).start()
        return self.update_status(lang)

    def run_update(self) -> None:
        command = [sys.executable, str(TOOLS_DIR / "update_prices.py"),
                   "--output", str(self.data_dir / "sld_prices.csv"),
                   "--history", str(self.data_dir / "price_history.csv")]
        error = None
        try:
            finished = subprocess.run(command, capture_output=True, timeout=900, check=False)
            if finished.returncode != 0:
                error = "error.download"
        except (OSError, subprocess.SubprocessError):
            error = "error.timeout"
        self.update_state = {"running": False, "error": error}

    def add_watch(self, name: str) -> dict:
        names = load_card_names(self.data_dir / "card_names.json")
        key = normalize_card_name(name)
        if not key:
            raise UserError("error.empty_card")
        if key not in names:
            raise UserError("error.no_card", suggestions(name, names), name=name.strip())
        with self.lock:
            items = wd.load_watchlist(self.watchlist_path)
            if any(item["key"] == key for item in items):
                raise UserError("error.already_watched", name=names[key])
            wd.save_watchlist(self.watchlist_path, [*items, {"card_name": names[key], "finish": "any", "notes": ""}])
        return {"added": names[key]}

    def remove_watch(self, name: str) -> dict:
        key = normalize_card_name(name)
        with self.lock:
            items = wd.load_watchlist(self.watchlist_path)
            wd.save_watchlist(self.watchlist_path, [item for item in items if item["key"] != key])
        return {"removed": name}

    def catalog_drop(self, context: dict, name: str) -> dict:
        wanted = normalize_drop_name(name)
        for drop in context["catalog"]["drops"]:
            if normalize_drop_name(drop["name"]) == wanted:
                return drop
        raise UserError("error.no_drop")

    def record_store(self, name: str, status: str, price_text: str) -> dict:
        if status not in STORE_CHOICES:
            raise UserError("error.bad_choice")
        try:
            price = parse_price(price_text, "price") if price_text.strip() else None
        except InputError:
            raise UserError("error.bad_price") from None
        drop = self.catalog_drop(self.context(), name)
        with self.lock:
            record_store_check(self.data_dir / "store_status.csv", drop["name"], status, price, self.now())
        return {"saved": drop["name"]}

    def save_link(self, name: str, url: str) -> dict:
        drop = self.catalog_drop(self.context(), name)
        try:
            with self.lock:
                saved = save_store_link(self.links_path, drop["name"], url)
        except InputError:
            raise UserError("error.bad_link") from None
        return {"drop": drop["name"], "url": saved}

    def search(self, query: str) -> dict:
        drops = self.context()["catalog"]["drops"]
        found = find_drops(drops, query)[:25]
        return {"results": [{"name": d["name"], "release_date": d.get("release_date"), "finish": d["finish"]}
                            for d in found]}

    def detail(self, name: str, lang: str = "es") -> dict:
        now = self.now()
        context = self.context()
        drop = self.catalog_drop(context, name)
        result = wd.analyze_catalog_drop(drop, context, now)
        watched = {item["key"] for item in context["watchlist"]}
        item = wd.evaluate(drop, result, wd.DEFAULT_SELLING_COST, context["seen"], now.date(), watched)
        decision = result["open_or_keep"]
        return {
            **self.with_links([item])[0],
            "verdict": verdict(item, lang),
            "best_exit": text(lang, "exit." + decision["decision"]),
            "sealed_price": decision["sealed_trend"],
            "cards": [
                {
                    "name": card["card_name"],
                    "finish": card["finish"],
                    "quantity": card["quantity"],
                    "price": card["trend"],
                    "estimate": (card["estimate"] or {}).get("central"),
                    "prior_count": card["prior_sld"]["count"],
                    "prior_median": card["prior_sld"]["median_trend"],
                }
                for card in result["cards"]
            ],
        }


class UserError(ValueError):
    """Error que se muestra tal cual a la persona que usa la aplicación."""

    def __init__(self, key: str, options: list[str] | None = None, **values: str) -> None:
        super().__init__(text("es", key, **values))
        self.key = key
        self.values = values
        self.options = options or []

    def message(self, lang: str) -> str:
        return text(lang, self.key, **self.values)


def make_handler(app: App, token: str) -> type[BaseHTTPRequestHandler]:
    page = (TOOLS_DIR / "app_page.html").read_text(encoding="utf-8").replace("__APP_TOKEN__", token).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            return

        def send_bytes(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, code: int, data: dict) -> None:
            body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
            self.send_bytes(code, body, "application/json; charset=utf-8")

        def trusted_host(self) -> bool:
            port = self.server.server_address[1]
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def lang(self) -> str:
            chosen = self.headers.get("X-App-Lang", "")
            return chosen if chosen in LANGUAGES else "es"

        def send_error_key(self, code: int, key: str, options: list[str] | None = None) -> None:
            self.send_json(code, {"error": text(self.lang(), key), "options": options or []})

        def respond(self, action) -> None:
            lang = self.lang()
            try:
                self.send_json(200, action())
            except UserError as error:
                self.send_json(400, {"error": error.message(lang), "options": error.options})
            except (InputError, ad.InputError) as error:
                message = str(error) if lang == "es" else text(lang, "error.unexpected")
                self.send_json(400, {"error": message, "options": []})
            except FileNotFoundError:
                self.send_error_key(409, "error.no_data")
            except Exception:  # La aplicación debe mostrar un mensaje comprensible ante cualquier fallo.
                self.send_error_key(500, "error.unexpected")

        def do_GET(self) -> None:
            if not self.trusted_host():
                self.send_error_key(403, "error.forbidden")
                return
            url = urlparse(self.path)
            query = parse_qs(url.query)
            value = (query.get("q") or [""])[0]
            lang = self.lang()
            routes = {
                "/api/state": lambda: app.state(lang),
                "/api/search": lambda: app.search(value),
                "/api/detail": lambda: app.detail(value, lang),
            }
            if url.path == "/":
                self.send_bytes(200, page, "text/html; charset=utf-8")
            elif url.path in routes:
                self.respond(routes[url.path])
            else:
                self.send_error_key(404, "error.not_found")

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY_BYTES:
                self.close_connection = True
                self.send_error_key(413, "error.too_big")
                return
            raw = self.rfile.read(length)  # Se lee siempre para que el navegador reciba la respuesta.
            if not self.trusted_host() or not secrets.compare_digest(self.headers.get("X-App-Token", ""), token):
                self.send_error_key(403, "error.forbidden")
                return
            try:
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                self.send_error_key(400, "error.bad_request")
                return
            field = lambda key: str(body.get(key) or "")
            routes = {
                "/api/update": lambda: app.start_update(self.lang()),
                "/api/watch/add": lambda: app.add_watch(field("name")),
                "/api/watch/remove": lambda: app.remove_watch(field("name")),
                "/api/store": lambda: app.record_store(field("drop"), field("status"), field("price")),
                "/api/link": lambda: app.save_link(field("drop"), field("url")),
            }
            if self.path in routes:
                self.respond(routes[self.path])
            else:
                self.send_error_key(404, "error.not_found")

    return Handler


def create_server(app: App, port: int = FIRST_PORT) -> ThreadingHTTPServer:
    handler = make_handler(app, secrets.token_urlsafe(32))
    for candidate in range(port, port + PORT_ATTEMPTS):
        try:
            return ThreadingHTTPServer(("127.0.0.1", candidate), handler)
        except OSError:
            continue
    raise OSError("No hay ningún puerto libre.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Comprueba que la aplicación puede arrancar")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.check:
        print("OK")
        return 0

    server = create_server(App())
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print("Secret Lair Analyzer está abierto en tu navegador. / Secret Lair Analyzer is open in your browser.")
    print(f"Si no aparece, copia esta dirección en el navegador / If it does not appear, copy this address into your browser: {url}")
    print("Para cerrar la aplicación, cierra esta ventana. / To close the app, close this window.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
