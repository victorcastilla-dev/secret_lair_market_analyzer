"""Comprueba que los nombres de carta escritos por el usuario existan."""
from __future__ import annotations

import json
import re
from difflib import get_close_matches
from pathlib import Path

from backtest_pvp import InputError
from drop_catalog import normalize_card_name

MAX_SUGGESTIONS = 3
SUGGESTION_CUTOFF = 0.7


def display_name(name: str) -> str:
    return re.sub(r" \(V\.\d+\)$", "", name).split(" // ")[0].strip()


def build_card_names(scryfall_cards: list[dict], catalog: dict) -> dict[str, str]:
    """Une los nombres de Cardmarket y Scryfall; Scryfall fija la escritura oficial."""
    names = {normalize_card_name(p["name"]): display_name(p["name"]) for p in catalog["products"]}
    names.update({normalize_card_name(c["name"]): display_name(c["name"]) for c in scryfall_cards})
    return names


def load_card_names(path: Path) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8"))["names"]


def suggestions(name: str, names: dict[str, str]) -> list[str]:
    matches = get_close_matches(normalize_card_name(name), names, n=MAX_SUGGESTIONS, cutoff=SUGGESTION_CUTOFF)
    return [names[match] for match in matches]


def require_known_cards(requested: list[str], names: dict[str, str]) -> None:
    """Detiene el análisis y lista todas las cartas que no existen."""
    problems = []
    for name in requested:
        if normalize_card_name(name) in names:
            continue
        close = suggestions(name, names)
        hint = f" ¿Quizá {', '.join(close)}?" if close else " Escribe su nombre en inglés."
        problems.append(f"`{name}` no existe.{hint}")
    if problems:
        raise InputError(" ".join(problems))
