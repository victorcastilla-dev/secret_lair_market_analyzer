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
EXIT_LABELS = {
    "ABRIR": "Vender las cartas por separado",
    "MANTENER_SELLADO": "Venderlo cerrado, sin abrir",
    "ZONA_GRIS": "Ninguna opción es claramente mejor",
    "SIN_DATOS": "Todavía no hay precios suficientes para compararlo",
}


def verdict(item: dict) -> dict:
    """Traduce el resultado técnico a una recomendación en lenguaje sencillo."""
    status, margin, low = item["status"], item["margin"], item["conservative_margin"]
    if status in ("SOLD_OUT", "RETIRED"):
        return {"code": "out", "title": "Agotado", "text": "Ya no se puede comprar en la tienda oficial."}
    if status == "COMING_SOON":
        return {"code": "soon", "title": "Próximamente", "text": "Todavía no se puede comprar."}
    if margin is None:
        if item["watched"]:
            return {"code": "check", "title": "Lleva una carta que vigilas",
                    "text": "No hay datos suficientes para calcular su margen."}
        return {"code": "unknown", "title": "Sin datos suficientes", "text": "Aún no se puede calcular si compensa."}
    if status in ad.RANKABLE_STATUSES:
        if low is not None and low > 0:
            return {"code": "good", "title": "Buena oportunidad", "text": "Deja margen incluso en el caso prudente."}
        if margin > 0:
            return {"code": "maybe", "title": "Interesante, con riesgo",
                    "text": "Puede dar beneficio, pero en el caso prudente perderías dinero."}
        return {"code": "bad", "title": "No compensa", "text": "El valor estimado no cubre el precio y los costes."}
    if margin > 0:
        return {"code": "check", "title": "Comprueba si sigue a la venta",
                "text": "Parece interesante. Míralo en la tienda y marca lo que veas."}
    if item["watched"]:
        return {"code": "check", "title": "Lleva una carta que vigilas",
                "text": "No parece rentable, pero contiene una carta de tu lista."}
    return {"code": "bad", "title": "No compensa", "text": "El valor estimado no cubre el precio y los costes."}


def present_items(groups: dict) -> list[dict]:
    items = [{**item, "verdict": verdict(item)} for values in groups.values() for item in values]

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

    def state(self) -> dict:
        if not self.ready():
            return {"ready": False, "update": self.update_state}
        now = self.now()
        report = wd.build_report(self.context(), wd.DEFAULT_SELLING_COST, now)
        return {
            "ready": True,
            "update": self.update_state,
            "guide": report["guide"],
            "selling_cost": wd.DEFAULT_SELLING_COST,
            "items": self.with_links(present_items(report["groups"])),
            "watch": report["matches"],
        }

    def start_update(self) -> dict:
        with self.lock:
            if self.update_state["running"]:
                return self.update_state
            self.update_state = {"running": True, "error": None}
        threading.Thread(target=self.run_update, daemon=True).start()
        return self.update_state

    def run_update(self) -> None:
        command = [sys.executable, str(TOOLS_DIR / "update_prices.py"),
                   "--output", str(self.data_dir / "sld_prices.csv"),
                   "--history", str(self.data_dir / "price_history.csv")]
        error = None
        try:
            finished = subprocess.run(command, capture_output=True, timeout=900, check=False)
            if finished.returncode != 0:
                error = "No se han podido descargar los precios. Comprueba tu conexión a Internet e inténtalo de nuevo."
        except (OSError, subprocess.SubprocessError):
            error = "La actualización ha tardado demasiado. Inténtalo de nuevo más tarde."
        self.update_state = {"running": False, "error": error}

    def add_watch(self, name: str) -> dict:
        names = load_card_names(self.data_dir / "card_names.json")
        key = normalize_card_name(name)
        if not key:
            raise UserError("Escribe el nombre de una carta.")
        if key not in names:
            raise UserError(f"No existe ninguna carta llamada “{name.strip()}”.", suggestions(name, names))
        with self.lock:
            items = wd.load_watchlist(self.watchlist_path)
            if any(item["key"] == key for item in items):
                raise UserError(f"Ya estás vigilando {names[key]}.")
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
        raise UserError("No se encuentra ese drop.")

    def record_store(self, name: str, status: str, price_text: str) -> dict:
        if status not in STORE_CHOICES:
            raise UserError("Elige una opción válida.")
        price = parse_price(price_text, "El precio") if price_text.strip() else None
        drop = self.catalog_drop(self.context(), name)
        with self.lock:
            record_store_check(self.data_dir / "store_status.csv", drop["name"], status, price, self.now())
        return {"saved": drop["name"]}

    def save_link(self, name: str, url: str) -> dict:
        drop = self.catalog_drop(self.context(), name)
        with self.lock:
            saved = save_store_link(self.links_path, drop["name"], url)
        return {"drop": drop["name"], "url": saved}

    def search(self, query: str) -> dict:
        drops = self.context()["catalog"]["drops"]
        found = find_drops(drops, query)[:25]
        return {"results": [{"name": d["name"], "release_date": d.get("release_date"), "finish": d["finish"]}
                            for d in found]}

    def detail(self, name: str) -> dict:
        now = self.now()
        context = self.context()
        drop = self.catalog_drop(context, name)
        result = wd.analyze_catalog_drop(drop, context, now)
        watched = {item["key"] for item in context["watchlist"]}
        item = wd.evaluate(drop, result, wd.DEFAULT_SELLING_COST, context["seen"], now.date(), watched)
        decision = result["open_or_keep"]
        return {
            **self.with_links([item])[0],
            "verdict": verdict(item),
            "best_exit": EXIT_LABELS[decision["decision"]],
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

    def __init__(self, message: str, options: list[str] | None = None) -> None:
        super().__init__(message)
        self.options = options or []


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

        def respond(self, action) -> None:
            try:
                self.send_json(200, action())
            except UserError as error:
                self.send_json(400, {"error": str(error), "options": error.options})
            except (InputError, ad.InputError) as error:
                self.send_json(400, {"error": str(error), "options": []})
            except FileNotFoundError:
                self.send_json(409, {"error": "Primero hay que actualizar los precios.", "options": []})
            except Exception:  # La aplicación debe mostrar un mensaje comprensible ante cualquier fallo.
                self.send_json(500, {"error": "Ha ocurrido un error inesperado. Pulsa “Actualizar precios” y vuelve a intentarlo.",
                                     "options": []})

        def do_GET(self) -> None:
            if not self.trusted_host():
                self.send_json(403, {"error": "Acceso no permitido."})
                return
            url = urlparse(self.path)
            query = parse_qs(url.query)
            value = (query.get("q") or [""])[0]
            routes = {
                "/api/state": app.state,
                "/api/search": lambda: app.search(value),
                "/api/detail": lambda: app.detail(value),
            }
            if url.path == "/":
                self.send_bytes(200, page, "text/html; charset=utf-8")
            elif url.path in routes:
                self.respond(routes[url.path])
            else:
                self.send_json(404, {"error": "No encontrado."})

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY_BYTES:
                self.close_connection = True
                self.send_json(413, {"error": "Petición demasiado grande."})
                return
            raw = self.rfile.read(length)  # Se lee siempre para que el navegador reciba la respuesta.
            if not self.trusted_host() or not secrets.compare_digest(self.headers.get("X-App-Token", ""), token):
                self.send_json(403, {"error": "Acceso no permitido."})
                return
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                self.send_json(400, {"error": "Petición no válida."})
                return
            text = lambda key: str(body.get(key) or "")
            routes = {
                "/api/update": app.start_update,
                "/api/watch/add": lambda: app.add_watch(text("name")),
                "/api/watch/remove": lambda: app.remove_watch(text("name")),
                "/api/store": lambda: app.record_store(text("drop"), text("status"), text("price")),
                "/api/link": lambda: app.save_link(text("drop"), text("url")),
            }
            if self.path in routes:
                self.respond(routes[self.path])
            else:
                self.send_json(404, {"error": "No encontrado."})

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
    print("Secret Lair Analyzer está abierto en tu navegador.")
    print(f"Si no aparece, copia esta dirección en el navegador: {url}")
    print("Para cerrar la aplicación, cierra esta ventana.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
