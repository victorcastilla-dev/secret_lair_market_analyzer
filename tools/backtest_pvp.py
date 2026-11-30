#!/usr/bin/env python3
"""Compara el PVP de cada drop con su valor actual en Cardmarket.

Usa el PVP base de templates/pvp_tiers.json, salvo que data/pvp_prices.csv
indique el precio de ese drop. Esta herramienta no accede a la tienda oficial:
los términos de Wizards prohíben extraer datos de sus webs con scripts o robots.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median

from drop_catalog import normalize_drop_name

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DEFAULT_TIERS = ROOT / "templates" / "pvp_tiers.json"
DEFAULT_RATES = (Decimal("0"), Decimal("0.10"), Decimal("0.20"))
OUTPUT_COLUMNS = (
    "drop",
    "release_date",
    "finish",
    "pvp_eur",
    "pvp_source",
    "singles_low_eur",
    "singles_trend_eur",
    "sealed_trend_eur",
    "singles_trend_to_pvp",
    "sealed_trend_to_pvp",
)


class InputError(ValueError):
    """Los datos de PVP no son válidos."""


def parse_price(text: str, label: str) -> Decimal:
    try:
        price = Decimal(text.strip().replace(",", "."))
    except InvalidOperation as error:
        raise InputError(f"{label}: `{text}` no es un precio válido.") from error
    if not price.is_finite() or price <= 0:
        raise InputError(f"{label}: el precio debe ser mayor que 0.")
    return price


def read_user_csv(path: Path, required: set[str]) -> list[dict]:
    """Lee un CSV editado a mano, incluido el formato con `;` que guarda Excel."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise InputError(f"Guarda {path.name} como CSV UTF-8.") from error
    header = text.splitlines()[0] if text else ""
    delimiter = ";" if header.count(";") > header.count(",") else ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    if not required <= set(reader.fieldnames or []):
        raise InputError(f"{path.name} debe incluir las columnas {sorted(required)}.")
    return list(reader)


def load_manual_pvp(path: Path) -> dict[str, tuple[str, Decimal]]:
    if not path.exists():
        return {}
    manual: dict[str, tuple[str, Decimal]] = {}
    for row in read_user_csv(path, {"drop", "pvp_eur"}):
        name = (row["drop"] or "").strip()
        if not name:
            continue
        key = normalize_drop_name(name)
        if key in manual:
            raise InputError(f"Drop repetido en {path.name}: {name}.")
        manual[key] = (name, parse_price(row["pvp_eur"] or "", name))
    return manual


def load_tiers(path: Path = DEFAULT_TIERS) -> dict[str, Decimal]:
    """Lee el PVP base de los drops no foil y foil."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return {name: parse_price(str(data[name]), name) for name in ("nonfoil", "foil")}
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise InputError(f"{path} no tiene el formato de pvp_tiers.json.") from error


def resolve_pvp(name: str, finish: str, manual: dict[str, tuple[str, Decimal]],
                tiers: dict[str, Decimal]) -> tuple[Decimal, str] | None:
    """Prioriza el precio manual; los drops de acabado mixto no tienen PVP base."""
    entry = manual.get(normalize_drop_name(name))
    if entry:
        return entry[1], "manual"
    if finish in tiers:
        return tiers[finish], "base"
    return None


def load_prices(path: Path) -> dict[tuple[str, str], dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {(row["collector_number"], row["finish"]): row for row in csv.DictReader(handle)}


def singles_value(drop: dict, prices: dict[tuple[str, str], dict], field: str) -> Decimal | None:
    """Suma las cartas del drop; si falta una, el valor queda desconocido."""
    total = Decimal(0)
    for card in drop["cards"]:
        row = prices.get((card["collector_number"], card["finish"]))
        if row is None or row["price_status"] != "OK" or not row[field]:
            return None
        total += Decimal(row[field]) * card["quantity"]
    return total


def build_rows(drops: list[dict], prices: dict[tuple[str, str], dict],
               manual: dict[str, tuple[str, Decimal]], tiers: dict[str, Decimal]) -> list[dict]:
    rows = []
    for drop in drops:
        resolved = resolve_pvp(drop["name"], drop["finish"], manual, tiers)
        if resolved is None:
            continue
        pvp, source = resolved
        sealed = (drop.get("sealed") or {}).get("trend")
        sealed_trend = Decimal(str(sealed)) if sealed else None
        singles_trend = singles_value(drop, prices, "cm_trend_eur")
        rows.append(
            {
                "drop": drop["name"],
                "release_date": drop.get("release_date", ""),
                "finish": drop["finish"],
                "pvp_eur": pvp,
                "pvp_source": source,
                "singles_low_eur": singles_value(drop, prices, "cm_low_eur"),
                "singles_trend_eur": singles_trend,
                "sealed_trend_eur": sealed_trend,
                "singles_trend_to_pvp": singles_trend / pvp if singles_trend is not None else None,
                "sealed_trend_to_pvp": sealed_trend / pvp if sealed_trend is not None else None,
            }
        )
    return rows


def unmatched_manual(drops: list[dict], manual: dict[str, tuple[str, Decimal]]) -> list[str]:
    known = {normalize_drop_name(drop["name"]) for drop in drops}
    return [name for key, (name, _) in manual.items() if key not in known]


def share_above(values: list[Decimal], rate: Decimal) -> float | None:
    """Parte de los drops cuyo valor supera el PVP tras descontar `rate`."""
    if not values:
        return None
    return sum(value * (1 - rate) > 1 for value in values) / len(values)


def summarize(rows: list[dict], rates: tuple[Decimal, ...] = DEFAULT_RATES) -> dict:
    singles = [r["singles_trend_to_pvp"] for r in rows if r["singles_trend_to_pvp"] is not None]
    sealed = [r["sealed_trend_to_pvp"] for r in rows if r["sealed_trend_to_pvp"] is not None]
    return {
        "drops": len(rows),
        "with_singles": len(singles),
        "with_sealed": len(sealed),
        "median_singles_to_pvp": median(singles) if singles else None,
        "median_sealed_to_pvp": median(sealed) if sealed else None,
        "singles_above_pvp": {rate: share_above(singles, rate) for rate in rates},
        "sealed_above_pvp": {rate: share_above(sealed, rate) for rate in rates},
    }


def ratio(value: Decimal | None) -> str:
    return "n/d" if value is None else f"x{value:.2f}"


def percent(value: float | None) -> str:
    return "n/d" if value is None else f"{value:.0%}"


def summary_lines(title: str, summary: dict, rates: tuple[Decimal, ...]) -> list[str]:
    lines = [
        f"## {title}",
        f"- Drops: {summary['drops']} ({summary['with_singles']} con singles, {summary['with_sealed']} con sellado)",
        f"- Valor mediano frente al PVP: singles {ratio(summary['median_singles_to_pvp'])}, "
        f"sellado {ratio(summary['median_sealed_to_pvp'])}",
        "",
        "| Costes de venta supuestos | Singles superan el PVP | Sellado supera el PVP |",
        "|---:|---:|---:|",
    ]
    for rate in rates:
        lines.append(
            f"| {rate:.0%} | {percent(summary['singles_above_pvp'][rate])} | "
            f"{percent(summary['sealed_above_pvp'][rate])} |"
        )
    return lines + [""]


def render(rows: list[dict], rates: tuple[Decimal, ...], unmatched: list[str]) -> str:
    lines = ["# Valor actual frente al PVP", ""]
    for source, title in (("manual", "PVP introducidos a mano"), ("base", "PVP base supuesto")):
        subset = [r for r in rows if r["pvp_source"] == source]
        if subset:
            lines += summary_lines(title, summarize(subset, rates), rates)

    by_year = defaultdict(list)
    for row in rows:
        by_year[row["release_date"][:4] or "sin fecha"].append(row)
    lines += [
        "## Por año de lanzamiento",
        "| Año | Drops | Singles / PVP | Sellado / PVP | Singles superan el PVP |",
        "|---|---:|---:|---:|---:|",
    ]
    for year, subset in sorted(by_year.items()):
        summary = summarize(subset, (Decimal(0),))
        lines.append(
            f"| {year} | {summary['drops']} | {ratio(summary['median_singles_to_pvp'])} | "
            f"{ratio(summary['median_sealed_to_pvp'])} | {percent(summary['singles_above_pvp'][Decimal(0)])} |"
        )
    lines += [
        "",
        "## Limitaciones",
        "- El PVP base es una aproximación: algunos drops tienen un precio propio.",
        "- Compara el PVP con el precio actual, no con el precio al que se habría podido vender en cada momento.",
        "- Los drops antiguos han tenido más tiempo para revalorizarse y ya no se pueden comprar al PVP.",
        "- No incluye gastos de envío de compra, impuestos adicionales ni el tiempo necesario para vender.",
    ]
    if unmatched:
        lines += ["", "## Filas sin drop en el catálogo"] + [f"- {name}" for name in unmatched]
    return "\n".join(lines) + "\n"


def write_rows(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: f"{value:.3f}" if key.endswith("_to_pvp") and value is not None else value
                    for key, value in row.items()
                }
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pvp", type=Path, default=DATA_DIR / "pvp_prices.csv")
    parser.add_argument("--tiers", type=Path, default=DEFAULT_TIERS)
    parser.add_argument("--output", type=Path, default=DATA_DIR / "pvp_backtest.csv")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        manual = load_manual_pvp(args.pvp)
        tiers = load_tiers(args.tiers)
        catalog = json.loads((DATA_DIR / "sld_drops.json").read_text(encoding="utf-8"))
        prices = load_prices(DATA_DIR / "sld_prices.csv")
    except FileNotFoundError as error:
        print(f"ERROR: no existe {error.filename}. Ejecuta update_prices.py.", file=sys.stderr)
        return 2
    except InputError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    rows = build_rows(catalog["drops"], prices, manual, tiers)
    write_rows(rows, args.output)
    print(render(rows, DEFAULT_RATES, unmatched_manual(catalog["drops"], manual)), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
