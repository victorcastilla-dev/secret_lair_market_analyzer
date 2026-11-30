#!/usr/bin/env python3
"""Genera data/sld_prices.csv uniendo Scryfall y la guía pública de Cardmarket.

No usa la API de Cardmarket ni requiere claves. Crea una fila por impresión y
acabado, y marca en `price_status` cualquier fila cuyo precio no sea fiable.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from statistics import median

from card_names import build_card_names
from drop_catalog import build_drops, normalize_card_name, sealed_statistics, update_seen_drops
from estimator import build_model

MTGJSON_SLD_URL = "https://mtgjson.com/api/v5/SLD.json"
PRICE_GUIDE_URL = (
    "https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_1.json"
)
CATALOG_URL = (
    "https://downloads.s3.cardmarket.com/productCatalog/productList/products_singles_1.json"
)
SCRYFALL_SEARCH_URL = (
    "https://api.scryfall.com/cards/search"
    "?q=set%3Asld&unique=prints&include_extras=true&include_variations=true"
)
USER_AGENT = "secret-lair-market-analyzer/2.1"
DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "data" / "sld_prices.csv"
DEFAULT_HISTORY = DEFAULT_OUTPUT.with_name("price_history.csv")
DROPS_FILE = "sld_drops.json"
SEEN_FILE = "seen_drops.json"
CARD_NAMES_FILE = "card_names.json"
MODEL_FILE = "estimator_model.json"
REFERENCES_FILE = "regular_references.csv"
LAUNCH_WINDOW_DAYS = 30
HISTORY_COLUMNS = (
    "snapshot_date",
    "collector_number",
    "finish",
    "cm_low_eur",
    "cm_trend_eur",
    "cm_avg7_eur",
    "cm_avg30_eur",
    "reason",
)

PRICE_FIELDS = ("low", "trend", "avg1", "avg7", "avg30")
MIN_PRICED_COVERAGE = 0.8

STATUS_OK = "OK"
STATUS_NO_ID = "NO_CARDMARKET_ID"
STATUS_NOT_IN_GUIDE = "NOT_IN_GUIDE"
STATUS_SHARED_ID = "AMBIGUOUS_SHARED_ID"
STATUS_ETCHED = "ETCHED_NOT_SEPARABLE"
STATUS_NO_PRICE = "NO_PRICE"

COLUMNS = (
    "collector_number",
    "card_name",
    "finish",
    "oracle_id",
    "released_at",
    "artist",
    "scryfall_id",
    "cardmarket_id",
    "price_status",
    "cm_low_eur",
    "cm_trend_eur",
    "cm_avg1_eur",
    "cm_avg7_eur",
    "cm_avg30_eur",
    "regular_median_trend_eur",
    "regular_prints_count",
    "price_guide_created_at",
    "notes",
)


def fetch_json(url: str, attempts: int = 3) -> dict:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError):
            if attempt == attempts:
                raise
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def fetch_scryfall_cards() -> list[dict]:
    cards: list[dict] = []
    url: str | None = SCRYFALL_SEARCH_URL
    while url:
        page = fetch_json(url)
        cards.extend(page["data"])
        url = page.get("next_page")
        if url:
            time.sleep(0.1)  # Scryfall pide un máximo de 10 peticiones por segundo.
    return cards


def price_source_fields(finish: str, finishes: list[str]) -> tuple[str | None, str]:
    """Devuelve el sufijo del campo de la guía y una nota para ese acabado."""
    if finish == "nonfoil":
        return "", ""
    if finish == "foil":
        return "-foil", ""
    if finishes == ["etched"]:
        return "-foil", "etched priced from Cardmarket foil fields"
    return None, "Cardmarket does not separate etched from the other finishes"


def card_oracle_id(card: dict) -> str:
    """Identifica la carta; las cartas reversibles lo guardan en sus caras."""
    if card.get("oracle_id"):
        return card["oracle_id"]
    faces = card.get("card_faces", [])
    return next((f["oracle_id"] for f in faces if f.get("oracle_id")), "")


def regular_trends(cards: list[dict], guide: dict, catalog: dict) -> tuple[dict, dict]:
    """Agrupa por carta la tendencia de las impresiones que no son Secret Lair.

    Solo cuenta productos con ventas recientes en no foil: la guía publica
    `trend` igual a 0 en impresiones que no existen en ese acabado.
    """
    products = {item["idProduct"]: item for item in catalog["products"]}
    prices = {item["idProduct"]: item for item in guide["priceGuides"]}
    sld_products = [
        products[card["cardmarket_id"]]
        for card in cards
        if card.get("cardmarket_id") in products
    ]
    sld_expansions = {product["idExpansion"] for product in sld_products}

    trends_by_metacard = defaultdict(list)
    for product in products.values():
        item = prices.get(product["idProduct"], {})
        if (
            product["idExpansion"] not in sld_expansions
            and item.get("trend")
            and item.get("avg30") is not None
        ):
            trends_by_metacard[product["idMetacard"]].append(item["trend"])
    return products, trends_by_metacard


def regular_references(cards: list[dict], guide: dict, catalog: dict) -> dict:
    """Calcula la referencia normal de cada carta presente en Secret Lair."""
    products, trends_by_metacard = regular_trends(cards, guide, catalog)
    metacards_by_oracle = defaultdict(set)
    for card in cards:
        oracle_id = card_oracle_id(card)
        if oracle_id and card.get("cardmarket_id") in products:
            metacards_by_oracle[oracle_id].add(
                products[card["cardmarket_id"]]["idMetacard"]
            )

    references = {}
    for oracle_id, metacards in metacards_by_oracle.items():
        trends = [t for m in metacards for t in trends_by_metacard[m]]
        if trends:
            references[oracle_id] = (round(median(trends), 2), len(trends))
    return references


def regular_name_references(cards: list[dict], guide: dict, catalog: dict) -> list[dict]:
    """Referencia por nombre para cartas que aún no tienen ningún Secret Lair."""
    products, trends_by_metacard = regular_trends(cards, guide, catalog)
    metacards_by_name = defaultdict(set)
    for product in products.values():
        metacards_by_name[normalize_card_name(product["name"])].add(product["idMetacard"])

    rows = []
    for name, metacards in sorted(metacards_by_name.items()):
        trends = [t for m in metacards for t in trends_by_metacard.get(m, [])]
        if trends:
            rows.append(
                {
                    "card_name": name,
                    "regular_median_trend_eur": round(median(trends), 2),
                    "regular_prints_count": len(trends),
                }
            )
    return rows


def build_rows(cards: list[dict], guide: dict, catalog: dict) -> list[dict]:
    created_at = guide["createdAt"]
    prices = {item["idProduct"]: item for item in guide["priceGuides"]}
    references = regular_references(cards, guide, catalog)
    id_counts = Counter(
        card["cardmarket_id"] for card in cards if card.get("cardmarket_id")
    )

    rows = []
    for card in cards:
        cardmarket_id = card.get("cardmarket_id")
        finishes = card.get("finishes", [])
        oracle_id = card_oracle_id(card)
        regular_trend, regular_count = references.get(oracle_id, ("", 0))
        for finish in finishes:
            suffix, note = price_source_fields(finish, finishes)
            values = {field: None for field in PRICE_FIELDS}

            if not cardmarket_id:
                status = STATUS_NO_ID
            elif id_counts[cardmarket_id] > 1:
                status = STATUS_SHARED_ID
                note = "Cardmarket id shared by several Scryfall prints"
            elif cardmarket_id not in prices:
                status = STATUS_NOT_IN_GUIDE
            elif suffix is None:
                status = STATUS_ETCHED
            else:
                item = prices[cardmarket_id]
                values = {f: item.get(f"{f}{suffix}") or None for f in PRICE_FIELDS}
                has_price = any(v is not None for v in values.values())
                status = STATUS_OK if has_price else STATUS_NO_PRICE

            rows.append(
                {
                    "collector_number": card["collector_number"],
                    "card_name": card["name"],
                    "finish": finish,
                    "oracle_id": oracle_id,
                    "released_at": card.get("released_at", ""),
                    "artist": card.get("artist", ""),
                    "regular_median_trend_eur": regular_trend,
                    "regular_prints_count": regular_count,
                    "scryfall_id": card["id"],
                    "cardmarket_id": cardmarket_id or "",
                    "price_status": status,
                    **{
                        f"cm_{field}_eur": "" if value is None else value
                        for field, value in values.items()
                    },
                    "price_guide_created_at": created_at,
                    "notes": note,
                }
            )
    return rows


def check_coverage(rows: list[dict]) -> float:
    """Evita sustituir datos buenos si una fuente cambia de formato."""
    if not rows:
        raise ValueError("No se ha generado ninguna fila.")
    priced = sum(row["price_status"] == STATUS_OK for row in rows)
    coverage = priced / len(rows)
    if coverage < MIN_PRICED_COVERAGE:
        raise ValueError(
            f"Cobertura de precios demasiado baja ({coverage:.0%}); "
            "se conserva el archivo anterior."
        )
    return coverage


def write_rows(rows: list[dict], output: Path, columns: tuple[str, ...] = COLUMNS) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temporary, output)


def write_json(data: dict, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, output)


def in_launch_window(released_at: str, snapshot: date) -> bool:
    if not released_at:
        return False
    return (snapshot - date.fromisoformat(released_at)).days <= LAUNCH_WINDOW_DAYS


def select_history_rows(rows: list[dict], existing: list[dict], snapshot: date) -> list[dict]:
    """Guarda cada día las cartas en lanzamiento y una vez por semana las demás."""
    seen = defaultdict(set)
    for item in existing:
        key = (item["collector_number"], item["finish"])
        seen[key].add(date.fromisoformat(item["snapshot_date"]))

    week = snapshot.isocalendar()[:2]
    selected = []
    for row in rows:
        dates = seen[(row["collector_number"], row["finish"])]
        if row["price_status"] != STATUS_OK or snapshot in dates:
            continue
        launch = in_launch_window(row["released_at"], snapshot)
        if launch or all(d.isocalendar()[:2] != week for d in dates):
            selected.append(
                {
                    "snapshot_date": snapshot.isoformat(),
                    "collector_number": row["collector_number"],
                    "finish": row["finish"],
                    "cm_low_eur": row["cm_low_eur"],
                    "cm_trend_eur": row["cm_trend_eur"],
                    "cm_avg7_eur": row["cm_avg7_eur"],
                    "cm_avg30_eur": row["cm_avg30_eur"],
                    "reason": "launch" if launch else "weekly",
                }
            )
    return selected


def update_history(rows: list[dict], path: Path, snapshot: date) -> int:
    existing = []
    if path.exists():
        with path.open(newline="", encoding="utf-8") as handle:
            existing = list(csv.DictReader(handle))

    selected = select_history_rows(rows, existing, snapshot)
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HISTORY_COLUMNS)
        if is_new:
            writer.writeheader()
        writer.writerows(selected)
    return len(selected)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        cards = fetch_scryfall_cards()
        guide = fetch_json(PRICE_GUIDE_URL)
        catalog = fetch_json(CATALOG_URL)
        mtgjson_set = fetch_json(MTGJSON_SLD_URL)["data"]
        rows = build_rows(cards, guide, catalog)
        coverage = check_coverage(rows)
        drops = build_drops(mtgjson_set, guide, rows)
        model = build_model(rows)
        references = regular_name_references(cards, guide, catalog)
        card_names = build_card_names(cards, catalog)
        seen_path = args.output.parent / SEEN_FILE
        previous = json.loads(seen_path.read_text(encoding="utf-8"))["first_seen"] if seen_path.exists() else None
        seen, new_drops = update_seen_drops(drops, previous, date.today().isoformat())
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    data_dir = args.output.parent
    write_json({"first_seen": seen}, seen_path)
    write_json({"names": card_names}, data_dir / CARD_NAMES_FILE)
    write_rows(rows, args.output)
    write_rows(references, data_dir / REFERENCES_FILE, tuple(references[0]))
    write_json(
        {
            "price_guide_created_at": guide["createdAt"],
            "sealed_statistics": sealed_statistics(drops, rows),
            "drops": drops,
        },
        data_dir / DROPS_FILE,
    )
    write_json({"price_guide_created_at": guide["createdAt"], **model}, data_dir / MODEL_FILE)
    snapshot = date.fromisoformat(guide["createdAt"][:10])
    added = update_history(rows, args.history, snapshot)
    test = model["backtest"]
    print(
        f"{len(cards)} impresiones, {len(rows)} filas por acabado, "
        f"{coverage:.1%} con precio. Guía: {guide['createdAt']}.\n"
        f"Drops: {len(drops)}, {sum(bool(d['sealed']) for d in drops)} con precio sellado, "
        f"{len(new_drops)} nuevos. Histórico: {added} filas nuevas.\n"
        f"Modelo en {test['test_prints']} impresiones desde {test['cutoff']}: "
        f"error típico x{test['median_error_multiple']}, "
        f"precio real dentro del rango {test['range_coverage']:.0%} (objetivo 50%)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
