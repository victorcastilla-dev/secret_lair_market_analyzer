#!/usr/bin/env python3
"""Avisa de drops nuevos, ordena los candidatos y vigila cartas concretas.

Trabaja solo con los datos locales. El estado de la tienda procede de
data/store_status.csv, que el usuario rellena tras visitar la tienda oficial.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import analyze_drop as ad
from backtest_pvp import InputError, load_manual_pvp, load_tiers, read_user_csv
from card_names import load_card_names, require_known_cards
from drop_catalog import normalize_card_name, normalize_drop_name
from store_status import current_status, load_store_status

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
NEW_DROP_DAYS = 14
RECENT_RELEASE_DAYS = 30
DEFAULT_SELLING_COST = Decimal("0.20")
WATCH_FINISHES = ("any", "nonfoil", "foil", "etched")
VARIANTS = {"foil": "Foil", "nonfoil": "Non-foil", "mixed": "Mixed"}


def load_watchlist(path: Path) -> list[dict]:
    if not path.exists():
        return []
    items, seen = [], set()
    for row in read_user_csv(path, {"card_name"}):
        name = (row["card_name"] or "").strip()
        if not name:
            continue
        finish = (row.get("finish") or "any").strip().casefold()
        if finish not in WATCH_FINISHES:
            raise InputError(f"{name}: `finish` debe ser uno de {WATCH_FINISHES}.")
        key = (normalize_card_name(name), finish)
        if key in seen:
            raise InputError(f"Carta repetida en {path.name}: {name}.")
        seen.add(key)
        items.append({"card_name": name, "key": key[0], "finish": finish, "notes": (row.get("notes") or "").strip()})
    return items


def parse_date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def is_new(name: str, seen: dict, today: date) -> bool:
    first_seen = parse_date(seen.get(name))
    return first_seen is not None and (today - first_seen).days <= NEW_DROP_DAYS


def is_recent(drop: dict, seen: dict, today: date) -> bool:
    released = parse_date(drop.get("release_date"))
    recent = released is not None and (today - released).days <= RECENT_RELEASE_DAYS
    return recent or is_new(drop["name"], seen, today)


def finish_matches(item: dict, finish: str) -> bool:
    return item["finish"] in ("any", finish)


def watch_matches(watchlist: list[dict], drops: list[dict], rows: list[dict], seen: dict, today: date) -> list[dict]:
    """Busca cada carta vigilada en drops recientes y en impresiones sin drop asignado."""
    assigned = {(c["collector_number"], c["finish"]) for drop in drops for c in drop["cards"]}
    results = []
    for item in watchlist:
        hits = [
            drop
            for drop in drops
            if any(normalize_card_name(c["card_name"]) == item["key"] and finish_matches(item, c["finish"])
                   for c in drop["cards"])
        ]
        unassigned = sorted({
            row["collector_number"]
            for row in rows
            if normalize_card_name(row["card_name"]) == item["key"]
            and finish_matches(item, row["finish"])
            and (row["collector_number"], row["finish"]) not in assigned
            and (released := parse_date(row["released_at"])) is not None
            and (today - released).days <= RECENT_RELEASE_DAYS
        })
        dates = [d["release_date"] for d in hits if d.get("release_date")]
        results.append(
            {
                **item,
                "alerts": [d["name"] for d in hits if is_recent(d, seen, today)],
                "unassigned_prints": unassigned,
                "total_drops": len(hits),
                "latest_release": max(dates) if dates else None,
            }
        )
    return results


def candidates(drops: list[dict], seen: dict, store: dict, today: date) -> list[dict]:
    return [d for d in drops if is_recent(d, seen, today) or normalize_drop_name(d["name"]) in store]


def drop_value(result: dict) -> tuple[Decimal | None, Decimal | None, str | None]:
    """Prefiere precios exactos, después la estimación y por último versiones anteriores."""
    scenarios = result["scenarios"]
    totals = result["estimate_totals"]
    reference = result["prior_sld_reference"]
    if scenarios["base"]["gross_G"] is not None and scenarios["conservador"]["gross_G"] is not None:
        return scenarios["base"]["gross_G"], scenarios["conservador"]["gross_G"], "precio real"
    if totals["central"] is not None:
        return totals["central"], totals["low"], "estimación"
    if reference["median_total"] is not None:
        return reference["median_total"], reference["min_total"], "versiones anteriores"
    return None, None, None


def evaluate(drop: dict, result: dict, selling_cost: Decimal, seen: dict, today: date, watched: set[str]) -> dict:
    value, low, source = drop_value(result)
    pvp = result["official_price_P"]
    net = (lambda amount: ad.money(amount * (1 - selling_cost) - pvp)) if pvp is not None else (lambda amount: None)
    return {
        "drop": drop["name"],
        "release_date": drop.get("release_date") or "n/d",
        "status": result["status"],
        "pvp": pvp,
        "pvp_source": result["pvp_source"],
        "value": value,
        "value_source": source,
        "margin": net(value) if value is not None else None,
        "conservative_margin": net(low) if low is not None else None,
        "is_new": is_new(drop["name"], seen, today),
        "watched": sorted(c["card_name"] for c in drop["cards"] if normalize_card_name(c["card_name"]) in watched),
    }


def classify(items: list[dict]) -> dict[str, list[dict]]:
    groups = {"confirmed": [], "check": [], "no_margin": [], "unavailable": []}
    for item in items:
        if item["status"] in ad.RANKABLE_STATUSES:
            groups["confirmed"].append(item)
        elif item["status"] != "UNVERIFIED":
            groups["unavailable"].append(item)
        elif item["watched"] or (item["margin"] is not None and item["margin"] > 0):
            groups["check"].append(item)
        else:
            groups["no_margin"].append(item)

    def order(item: dict) -> tuple[bool, Decimal]:
        margin = item["conservative_margin"]
        return margin is None, -(margin if margin is not None else Decimal(0))

    return {name: sorted(values, key=order) for name, values in groups.items()}


def show(value: object) -> str:
    return "n/d" if value is None else str(value)


def table(items: list[dict]) -> list[str]:
    lines = [
        "| Drop | Lanzamiento | Estado | PVP | Valor | Base | Margen | Margen conservador | Avisos |",
        "|---|---|---|---:|---:|---|---:|---:|---|",
    ]
    for item in items:
        marks = (["NUEVO"] if item["is_new"] else []) + [f"Vigilada: {c}" for c in item["watched"]]
        if item["pvp_source"] == "base":
            marks.append("PVP base")
        lines.append(
            f"| {item['drop']} | {item['release_date']} | {item['status']} | {show(item['pvp'])} | "
            f"{show(item['value'])} | {item['value_source'] or 'n/d'} | {show(item['margin'])} | "
            f"{show(item['conservative_margin'])} | {'; '.join(marks) or '-'} |"
        )
    return lines


def render(groups: dict, matches: list[dict], selling_cost: Decimal, guide: str) -> str:
    new_items = [i for values in groups.values() for i in values if i["is_new"]]
    lines = [
        "# Seguimiento de drops",
        "",
        f"- Guía de precios: {guide}",
        f"- Márgenes tras {selling_cost:.0%} de costes de venta supuestos, sin envío de compra.",
        f"- Drops nuevos en los últimos {NEW_DROP_DAYS} días: {len(new_items)}",
        "",
        "## Cartas vigiladas",
    ]
    alerts = [m for m in matches if m["alerts"] or m["unassigned_prints"]]
    if not matches:
        lines.append("- No hay cartas en `data/watchlist.csv`.")
    elif not alerts:
        lines.append("- Ninguna carta vigilada aparece en drops recientes.")
    for match in alerts:
        details = [f"drops: {', '.join(match['alerts'])}"] if match["alerts"] else []
        if match["unassigned_prints"]:
            details.append(f"impresiones sin drop asignado: {', '.join(match['unassigned_prints'])}")
        lines.append(f"- **ALERTA {match['card_name']}** ({match['finish']}): {'; '.join(details)}")
    if matches:
        lines += ["", "| Carta | Acabado | Drops en el catálogo | Último lanzamiento | Notas |", "|---|---|---:|---|---|"]
        lines += [
            f"| {m['card_name']} | {m['finish']} | {m['total_drops']} | {show(m['latest_release'])} | {m['notes'] or '-'} |"
            for m in matches
        ]

    sections = (
        ("confirmed", "Comprables confirmados en las últimas 24 horas"),
        ("check", "Comprobar en la tienda"),
        ("no_margin", "Sin margen: no hace falta comprobarlos"),
        ("unavailable", "No disponibles"),
    )
    for key, title in sections:
        lines += ["", f"## {title} ({len(groups[key])})"]
        lines += table(groups[key]) if groups[key] else ["- Ninguno."]
    lines += [
        "",
        "## Siguiente paso",
        "Visita la tienda oficial, anota los drops de \"Comprobar en la tienda\" en `data/store_status.csv` y vuelve a ejecutar este comando.",
        "Un margen positivo no garantiza beneficio: las estimaciones tienen un error típico alto.",
    ]
    return "\n".join(lines) + "\n"


def save_watchlist(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("card_name", "finish", "notes"), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(items)
    os.replace(temporary, path)


def load_context(now: datetime, data_dir: Path = DATA_DIR, store_path: Path | None = None,
                 watchlist_path: Path | None = None) -> dict:
    """Carga todos los datos locales que necesita el informe."""
    store = load_store_status(store_path or data_dir / "store_status.csv", now)
    watchlist = load_watchlist(watchlist_path or data_dir / "watchlist.csv")
    card_names = load_card_names(data_dir / "card_names.json")
    require_known_cards([item["card_name"] for item in watchlist], card_names)
    return {
        "catalog": json.loads((data_dir / "sld_drops.json").read_text(encoding="utf-8")),
        "seen": json.loads((data_dir / "seen_drops.json").read_text(encoding="utf-8"))["first_seen"],
        "prices": ad.load_prices(data_dir / "sld_prices.csv"),
        "model": json.loads((data_dir / "estimator_model.json").read_text(encoding="utf-8")),
        "references": ad.load_references(data_dir / "regular_references.csv"),
        "pvp": {"manual": load_manual_pvp(data_dir / "pvp_prices.csv"), "tiers": load_tiers()},
        "store": store,
        "watchlist": [{**item, "card_name": card_names[item["key"]]} for item in watchlist],
        "card_names": card_names,
    }


def analyze_catalog_drop(drop: dict, context: dict, now: datetime) -> dict:
    data = {"drop": drop["name"], "variant": VARIANTS[drop["finish"]], "cards": drop["cards"]}
    return ad.analyze(data, context["prices"], now, context["model"], context["references"],
                      context["catalog"], context["pvp"], context["store"])


def build_report(context: dict, selling_cost: Decimal, now: datetime) -> dict:
    today = now.date()
    drops = context["catalog"]["drops"]
    rows = list(context["prices"].values())
    watched = {item["key"] for item in context["watchlist"]}
    items = [
        evaluate(drop, analyze_catalog_drop(drop, context, now), selling_cost, context["seen"], today, watched)
        for drop in candidates(drops, context["seen"], context["store"], today)
    ]
    return {
        "groups": classify(items),
        "matches": watch_matches(context["watchlist"], drops, rows, context["seen"], today),
        "guide": context["catalog"]["price_guide_created_at"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=DATA_DIR / "store_status.csv")
    parser.add_argument("--watchlist", type=Path, default=DATA_DIR / "watchlist.csv")
    parser.add_argument("--selling-cost", type=Decimal, default=DEFAULT_SELLING_COST,
                        help="Parte del valor que se pierde al vender, por ejemplo 0.20")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    now = datetime.now().astimezone()
    try:
        if not 0 <= args.selling_cost < 1:
            raise InputError("`--selling-cost` debe estar entre 0 y 1.")
        context = load_context(now, store_path=args.store, watchlist_path=args.watchlist)
    except FileNotFoundError as error:
        print(f"ERROR: no existe {error.filename}. Ejecuta update_prices.py.", file=sys.stderr)
        return 2
    except (InputError, ad.InputError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    report = build_report(context, args.selling_cost, now)
    print(render(report["groups"], report["matches"], args.selling_cost, report["guide"]), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
