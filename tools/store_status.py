"""Registro manual del estado de los drops en la tienda oficial.

El usuario rellena data/store_status.csv tras visitar la tienda. Este módulo no
accede a la web: los términos de Wizards prohíben leerla con scripts o robots.
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

from backtest_pvp import InputError, parse_price, read_user_csv
from drop_catalog import normalize_drop_name

STATUSES = ("IN_STOCK", "PREORDER", "COMING_SOON", "SOLD_OUT", "RETIRED", "UNVERIFIED")
MAX_CHECK_AGE = timedelta(hours=24)
FUTURE_TOLERANCE = timedelta(minutes=5)


def parse_checked_at(text: str, label: str) -> datetime:
    value = text.strip()
    try:
        if len(value) <= 10:
            raise ValueError
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise InputError(f"{label}: `checked_at` debe tener fecha y hora, como 2026-11-18 17:30.") from error


def aware(moment: datetime, now: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=now.tzinfo)


def load_store_status(path: Path, now: datetime) -> dict[str, dict]:
    if not path.exists():
        return {}
    entries: dict[str, dict] = {}
    for row in read_user_csv(path, {"drop", "status", "checked_at"}):
        name = (row["drop"] or "").strip()
        if not name:
            continue
        key = normalize_drop_name(name)
        if key in entries:
            raise InputError(f"Drop repetido en {path.name}: {name}.")
        status = (row["status"] or "").strip().upper()
        if status not in STATUSES:
            raise InputError(f"{name}: `status` debe ser uno de {STATUSES}.")
        checked_at = aware(parse_checked_at(row["checked_at"] or "", name), now)
        if checked_at - now > FUTURE_TOLERANCE:
            raise InputError(f"{name}: `checked_at` no puede estar en el futuro.")
        price_text = (row.get("pvp_eur") or "").strip()
        entries[key] = {
            "drop": name,
            "status": status,
            "checked_at": checked_at,
            "pvp": parse_price(price_text, name) if price_text else None,
            "notes": (row.get("notes") or "").strip(),
        }
    return entries


def record_store_check(path: Path, drop: str, status: str, pvp: Decimal | None, now: datetime) -> None:
    """Guarda lo que el usuario ha visto en la tienda y conserva el resto de filas."""
    if status not in STATUSES:
        raise InputError(f"`status` debe ser uno de {STATUSES}.")
    entries = load_store_status(path, now)
    key = normalize_drop_name(drop)
    previous = entries.get(key, {})
    entries[key] = {
        "drop": drop,
        "status": status,
        "checked_at": now,
        "pvp": pvp if pvp is not None else previous.get("pvp"),
        "notes": previous.get("notes", ""),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("drop", "status", "pvp_eur", "checked_at", "notes"))
        for entry in sorted(entries.values(), key=lambda item: item["drop"].casefold()):
            price = "" if entry["pvp"] is None else entry["pvp"]
            stamp = entry["checked_at"].strftime("%Y-%m-%d %H:%M")
            writer.writerow((entry["drop"], entry["status"], price, stamp, entry["notes"]))
    os.replace(temporary, path)


STORE_HOST = "secretlair.wizards.com"


def clean_store_url(text: str) -> str:
    """Acepta solo enlaces https de la tienda oficial; los demás se rechazan."""
    url = text.strip()
    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname != STORE_HOST or parts.username or parts.password:
        raise InputError(f"El enlace debe ser de la tienda oficial y empezar por https://{STORE_HOST}/")
    return url


def load_store_links(path: Path) -> dict[str, dict]:
    """Enlaces guardados por el usuario a la página de cada drop en la tienda."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    links = {}
    for entry in data.get("links", []):
        try:
            links[normalize_drop_name(entry["drop"])] = {"drop": entry["drop"], "url": clean_store_url(entry["url"])}
        except (KeyError, TypeError, InputError):
            continue
    return links


def save_store_link(path: Path, drop: str, url: str) -> str | None:
    """Guarda o, con un enlace vacío, borra el enlace de un drop."""
    links = load_store_links(path)
    key = normalize_drop_name(drop)
    if url.strip():
        links[key] = {"drop": drop, "url": clean_store_url(url)}
    else:
        links.pop(key, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    entries = sorted(links.values(), key=lambda item: item["drop"].casefold())
    temporary.write_text(json.dumps({"links": entries}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)
    return links.get(key, {}).get("url")


def current_status(entry: dict | None, now: datetime) -> tuple[str, bool]:
    """Devuelve el estado vigente; una comprobación caducada no se da por válida."""
    if entry is None or now - aware(entry["checked_at"], now) > MAX_CHECK_AGE:
        return "UNVERIFIED", False
    return entry["status"], True


def store_price(entry: dict | None) -> Decimal | None:
    return entry["pvp"] if entry else None
