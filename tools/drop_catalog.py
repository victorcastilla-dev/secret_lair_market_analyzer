"""Catálogo de drops individuales a partir de MTGJSON y la guía de Cardmarket."""
from __future__ import annotations

import re
from statistics import median

DROP_DECK_TYPE = "Secret Lair Drop"
FOIL_SUFFIX = " Foil Edition"


def normalize_card_name(name: str) -> str:
    name = re.sub(r" \(V\.\d+\)$", "", name)
    return name.split(" // ")[0].strip().casefold()


def normalize_drop_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.casefold())


def base_drop_name(name: str) -> str:
    return name.removesuffix(FOIL_SUFFIX)


def card_finish(entry: dict, finishes: list[str]) -> str:
    if entry.get("isFoil"):
        if "foil" in finishes:
            return "foil"
        return next((f for f in finishes if f != "nonfoil"), "foil")
    if "nonfoil" in finishes or not finishes:
        return "nonfoil"
    return finishes[0]


def own_product_id(deck: dict, sealed_by_uuid: dict) -> int | None:
    """Devuelve el producto de Cardmarket del drop, sin ediciones japonesas."""
    for uuid in deck.get("sealedProductUuids") or []:
        product = sealed_by_uuid.get(uuid, {})
        product_id = (product.get("identifiers") or {}).get("mcmId")
        if product_id and "japanese" not in product.get("name", "").casefold():
            return int(product_id)
    return None


def sealed_market(deck: dict, is_foil: bool, decks: dict, sealed_by_uuid: dict, prices: dict) -> dict | None:
    """Localiza el precio sellado.

    Cardmarket suele vender la edición foil dentro del producto no foil, en sus
    campos `-foil`. Por eso una edición foil sin identificador propio usa los
    campos foil del drop hermano, y nunca sus precios no foil.
    """
    product_id = own_product_id(deck, sealed_by_uuid)
    source = "own"
    if product_id is None and is_foil and deck["name"].endswith(FOIL_SUFFIX):
        sibling = decks.get(base_drop_name(deck["name"]))
        product_id = own_product_id(sibling, sealed_by_uuid) if sibling else None
        source = "foil_fields_of_base_product"
    if product_id is None or product_id not in prices:
        return None

    item = prices[product_id]
    use_foil = is_foil and (source != "own" or bool(item.get("trend-foil")))
    suffix = "-foil" if use_foil else ""
    low = item.get(f"low{suffix}") or None
    trend = item.get(f"trend{suffix}") or None
    avg30 = item.get(f"avg30{suffix}") or None
    if low is None and trend is None:
        return None
    return {"cardmarket_id": product_id, "source": source, "low": low, "trend": trend, "avg30": avg30}


def build_drops(mtgjson_set: dict, guide: dict, rows: list[dict]) -> list[dict]:
    prices = {item["idProduct"]: item for item in guide["priceGuides"]}
    cards_by_uuid = {card["uuid"]: card for card in mtgjson_set["cards"]}
    sealed_by_uuid = {item["uuid"]: item for item in mtgjson_set.get("sealedProduct", [])}
    decks = {deck["name"]: deck for deck in mtgjson_set.get("decks", [])}
    collector_numbers = {row["scryfall_id"]: row["collector_number"] for row in rows}

    drops = []
    for deck in decks.values():
        if deck.get("type") != DROP_DECK_TYPE:
            continue
        entries = deck.get("mainBoard", []) + deck.get("sideBoard", [])
        cards = []
        for entry in entries:
            card = cards_by_uuid.get(entry.get("uuid"))
            if card is None:
                cards = []
                break
            scryfall_id = (card.get("identifiers") or {}).get("scryfallId")
            cards.append(
                {
                    "collector_number": collector_numbers.get(scryfall_id, card.get("number", "")),
                    "card_name": card["name"],
                    "finish": card_finish(entry, card.get("finishes") or []),
                    "quantity": entry.get("count", 1),
                }
            )
        if not cards:
            continue

        foil_flags = [bool(entry.get("isFoil")) for entry in entries]
        finish = "foil" if all(foil_flags) else "mixed" if any(foil_flags) else "nonfoil"
        drops.append(
            {
                "name": deck["name"],
                "release_date": deck.get("releaseDate", ""),
                "finish": finish,
                "sealed": sealed_market(deck, finish == "foil", decks, sealed_by_uuid, prices),
                "cards": cards,
            }
        )
    return sorted(drops, key=lambda drop: drop["name"].casefold())


def sealed_statistics(drops: list[dict], rows: list[dict]) -> dict:
    """Compara, por drop, la suma de singles con el precio sellado."""
    trends = {
        (row["collector_number"], row["finish"]): float(row["cm_trend_eur"])
        for row in rows
        if row["price_status"] == "OK" and row["cm_trend_eur"] not in ("", None)
    }
    ratios = []
    for drop in drops:
        sealed_trend = (drop.get("sealed") or {}).get("trend")
        keys = [(c["collector_number"], c["finish"]) for c in drop["cards"]]
        if sealed_trend and all(key in trends for key in keys):
            total = sum(trends[key] * c["quantity"] for key, c in zip(keys, drop["cards"]))
            ratios.append(total / sealed_trend)
    if not ratios:
        return {"drops": 0, "median_singles_to_sealed": None, "share_singles_above_sealed": None}
    return {
        "drops": len(ratios),
        "median_singles_to_sealed": round(median(ratios), 3),
        "share_singles_above_sealed": round(sum(r > 1 for r in ratios) / len(ratios), 3),
    }


def update_seen_drops(drops: list[dict], previous: dict | None, today: str) -> tuple[dict, list[str]]:
    """Registra cuándo apareció cada drop; la primera ejecución solo crea la base."""
    if previous is None:
        return {drop["name"]: None for drop in drops}, []
    seen = dict(previous)
    new_drops = [drop["name"] for drop in drops if drop["name"] not in seen]
    seen.update({name: today for name in new_drops})
    return seen, new_drops


def variant_finish(variant: str) -> str | None:
    text = normalize_drop_name(variant or "")
    if "nonfoil" in text:
        return "nonfoil"
    return "foil" if "foil" in text else None


def find_drops(drops: list[dict], query: str, variant: str = "") -> list[dict]:
    """Busca drops por nombre y usa la variante para elegir la edición."""
    wanted = normalize_drop_name(query)
    if not wanted:
        return []
    exact = [d for d in drops if normalize_drop_name(d["name"]) == wanted]
    if len(exact) == 1 and not variant_finish(variant):
        return exact

    base = [d for d in drops if normalize_drop_name(base_drop_name(d["name"])) == wanted]
    matches = base or exact or [d for d in drops if wanted in normalize_drop_name(d["name"])]
    finish = variant_finish(variant)
    if finish:
        matches = [d for d in matches if d["finish"] == finish]
    return matches
