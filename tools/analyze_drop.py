#!/usr/bin/env python3
"""Analiza un drop según core/valuation_methodology.md.

Un dato desconocido nunca se trata como cero: el resultado que depende de él
queda vacío y se explica en `warnings`.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median, quantiles

from backtest_pvp import InputError as PvpInputError
from backtest_pvp import load_manual_pvp, load_tiers, resolve_pvp
from card_names import load_card_names, require_known_cards
from drop_catalog import find_drops, normalize_card_name, normalize_drop_name
from estimator import BASIC_LANDS, estimate
from store_status import current_status, load_store_status, store_price

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRICES = ROOT / "data" / "sld_prices.csv"

STATUSES = ("IN_STOCK", "PREORDER", "COMING_SOON", "SOLD_OUT", "RETIRED", "UNVERIFIED")
RANKABLE_STATUSES = ("IN_STOCK", "PREORDER")
FINISHES = ("nonfoil", "foil", "etched")
ART_VIEWS = {"low": "low", "mid": "central", "high": "high"}
MIN_PRINTS_FOR_RANGE = 4
SCENARIOS = (("conservador", "low"), ("base", "trend"), ("media_30d", "avg30"))
PVP_LABELS = {"input": "indicado", "store": "registro de tienda", "manual": "tabla manual", "base": "base supuesto"}
MAX_GUIDE_AGE = timedelta(hours=48)
CENT = Decimal("0.01")

CSV_COLUMNS = (
    "date_checked",
    "region",
    "drop",
    "variant",
    "status",
    "official_price_eur",
    "shipping_eur",
    "other_costs_eur",
    "card_name",
    "collector_number",
    "finish",
    "language",
    "condition",
    "quantity",
    "cardmarket_id",
    "price_status",
    "cm_low_eur",
    "cm_trend_eur",
    "cm_avg1_eur",
    "cm_avg7_eur",
    "cm_avg30_eur",
    "cm_offers_count",
    "observed_sale_price_eur",
    "prior_sld_count",
    "prior_sld_min_trend_eur",
    "prior_sld_p25_trend_eur",
    "prior_sld_median_trend_eur",
    "prior_sld_p75_trend_eur",
    "prior_sld_max_trend_eur",
    "prior_sld_below_regular_count",
    "regular_median_trend_eur",
    "sld_premium_multiple",
    "estimate_low_eur",
    "estimate_central_eur",
    "estimate_high_eur",
    "estimate_basis",
    "art_view",
    "art_reference_eur",
    "sealed_low_eur",
    "sealed_trend_eur",
    "open_or_keep",
    "price_guide_created_at",
    "proxy_printing",
    "proxy_price_eur",
    "source",
    "notes",
    "confidence",
)


class InputError(ValueError):
    """Los datos de entrada del drop no son válidos."""


def money(value: Decimal | float | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(CENT, ROUND_HALF_UP)


def read_amount(data: dict, key: str, upper: Decimal | None = None) -> Decimal | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise InputError(f"`{key}` debe ser un número o null.")
    amount = Decimal(value)
    if amount < 0 or (upper is not None and amount >= upper):
        limit = f" y menor que {upper}" if upper is not None else ""
        raise InputError(f"`{key}` debe ser mayor o igual que 0{limit}.")
    return amount


def load_prices(path: Path) -> dict[tuple[str, str], dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if "oracle_id" not in (reader.fieldnames or []):
            raise InputError("El archivo de precios es antiguo; ejecuta update_prices.py.")
        return {(row["collector_number"], row["finish"]): row for row in reader}


def load_references(path: Path) -> dict[str, Decimal]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {
            row["card_name"]: Decimal(row["regular_median_trend_eur"])
            for row in csv.DictReader(handle)
        }


def resolve_drop(data: dict, catalog: dict) -> tuple[dict, dict | None]:
    """Completa las cartas desde el catálogo cuando el JSON no las incluye."""
    matches = find_drops(catalog.get("drops", []), str(data.get("drop") or ""), str(data.get("variant") or ""))
    if data.get("cards"):
        return data, matches[0] if len(matches) == 1 else None
    if not matches:
        raise InputError(f"No se encuentra el drop `{data.get('drop')}`; indica `cards` manualmente.")
    if len(matches) > 1:
        options = "; ".join(d["name"] for d in matches[:12])
        raise InputError(f"Varios drops coinciden, escribe el nombre exacto: {options}.")
    entry = matches[0]
    return {**data, "drop": entry["name"], "cards": entry["cards"]}, entry


def parse_cards(data: dict) -> list[dict]:
    cards = data.get("cards")
    if not isinstance(cards, list) or not cards:
        raise InputError("`cards` debe ser una lista con al menos una carta.")

    parsed, seen = [], set()
    for card in cards:
        if not isinstance(card, dict):
            raise InputError("Cada elemento de `cards` debe ser un objeto.")
        number = str(card.get("collector_number") or "").strip()
        name = str(card.get("card_name") or "").strip()
        label = number or name
        finish = card.get("finish")
        quantity = card.get("quantity", 1)
        art_view = card.get("art_view", "mid")
        if not label:
            raise InputError("Cada carta necesita `collector_number` o `card_name`.")
        if art_view not in ART_VIEWS:
            raise InputError(f"Carta {label}: `art_view` debe ser uno de {tuple(ART_VIEWS)}.")
        if finish not in FINISHES:
            raise InputError(f"Carta {label}: `finish` debe ser uno de {FINISHES}.")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
            raise InputError(f"Carta {label}: `quantity` debe ser un entero positivo.")
        if (label, finish) in seen:
            raise InputError(f"Carta {label} ({finish}) repetida; usa `quantity`.")
        seen.add((label, finish))
        parsed.append(
            {
                "collector_number": number,
                "card_name": name,
                "label": label,
                "finish": finish,
                "quantity": quantity,
                "art_view": art_view,
            }
        )
    return parsed


def prior_sld(card: dict, row: dict | None, rows: list[dict], references: dict[str, Decimal]) -> dict:
    """Resume las impresiones Secret Lair anteriores de la misma carta y acabado."""
    wanted = normalize_card_name(card["card_name"])
    oracle_id = row["oracle_id"] if row else next(
        (r["oracle_id"] for r in rows if r["oracle_id"] and normalize_card_name(r["card_name"]) == wanted),
        "",
    )
    related = [r for r in rows if oracle_id and r["oracle_id"] == oracle_id]
    earlier = [
        r
        for r in related
        if r["price_status"] == "OK"
        and r["cm_trend_eur"]
        and (row is None or r["released_at"] < row["released_at"])
    ]
    same_finish = [r for r in earlier if r["finish"] == card["finish"]]
    trends = [Decimal(r["cm_trend_eur"]) for r in same_finish]
    regular_text = next(
        (r["regular_median_trend_eur"] for r in related if r["regular_median_trend_eur"]), ""
    )
    name_key = normalize_card_name(row["card_name"]) if row else wanted
    regular = Decimal(regular_text) if regular_text else references.get(name_key)
    middle = median(trends) if trends else None
    ordered = sorted(same_finish, key=lambda r: Decimal(r["cm_trend_eur"]))
    lower, upper = None, None
    if len(trends) >= MIN_PRINTS_FOR_RANGE:
        lower, _, upper = quantiles(trends, n=4, method="inclusive")

    def summary(items: list[dict]) -> list[dict]:
        return [
            {
                "collector_number": r["collector_number"],
                "released_at": r["released_at"],
                "artist": r["artist"],
                "trend": money(Decimal(r["cm_trend_eur"])),
            }
            for r in items
        ]

    return {
        "count": len(same_finish),
        "other_finish_count": len(earlier) - len(same_finish),
        "with_recent_average": sum(bool(r["cm_avg30_eur"]) for r in same_finish),
        "min_trend": money(min(trends)) if trends else None,
        "p25_trend": money(lower),
        "median_trend": money(middle),
        "p75_trend": money(upper),
        "max_trend": money(max(trends)) if trends else None,
        "below_regular_count": sum(t < regular for t in trends) if regular else None,
        "regular_median_trend": money(regular),
        "premium_multiple": (
            (middle / regular).quantize(Decimal("0.1"), ROUND_HALF_UP)
            if middle is not None and regular
            else None
        ),
        "highest": summary(ordered[::-1][:3]),
        "lowest": summary(ordered[:3]),
    }


def card_estimate(card: dict, row: dict | None, prior: dict, model: dict | None) -> dict | None:
    name = row["card_name"] if row else card["card_name"]
    if model is None or normalize_card_name(name) in BASIC_LANDS:
        return None
    regular = prior["regular_median_trend"]
    middle = prior["median_trend"]
    result = estimate(
        model,
        card["finish"],
        float(regular) if regular else None,
        float(middle) if middle else None,
        prior["count"],
    )
    if result is None:
        return None
    return {
        "basis": result["basis"],
        **{key: money(result[key]) for key in ("p10", "low", "central", "high", "p90")},
    }


def card_price(row: dict | None, field: str) -> Decimal | None:
    if row is None or row["price_status"] != "OK" or not row[f"cm_{field}_eur"]:
        return None
    return Decimal(row[f"cm_{field}_eur"])


def guide_warning(rows: list[dict], now: datetime) -> str | None:
    stamps = [row["price_guide_created_at"] for row in rows[:1]]
    if not stamps:
        return "No hay fecha de guía de precios."
    created = datetime.strptime(stamps[0], "%Y-%m-%dT%H:%M:%S%z")
    if now - created > MAX_GUIDE_AGE:
        return f"La guía de precios es antigua ({stamps[0]}); ejecuta update_prices.py."
    return None


def sealed_prices(data: dict, entry: dict | None) -> dict:
    """Prioriza el precio sellado indicado por el usuario sobre el del catálogo."""
    manual_low = read_amount(data, "sealed_low_eur")
    manual_trend = read_amount(data, "sealed_trend_eur")
    if manual_low is not None or manual_trend is not None:
        return {"low": manual_low, "trend": manual_trend, "source": "manual"}
    sealed = (entry or {}).get("sealed") or {}
    return {
        "low": Decimal(str(sealed["low"])) if sealed.get("low") else None,
        "trend": Decimal(str(sealed["trend"])) if sealed.get("trend") else None,
        "source": sealed.get("source"),
    }


def open_or_keep(scenarios: dict, sealed: dict, fee_rate: Decimal | None, fixed: Decimal | None,
                 sealed_fixed: Decimal | None, cost_total: Decimal | None, history: dict) -> dict:
    """Compara vender singles con vender el producto sellado en dos escenarios."""
    net_basis = fee_rate is not None and fixed is not None and sealed_fixed is not None

    def singles(name: str) -> Decimal | None:
        item = scenarios[name]
        return item["net_income_N"] if net_basis else item["gross_G"]

    def sealed_value(price: Decimal | None) -> Decimal | None:
        if price is None:
            return None
        return price * (1 - fee_rate) - sealed_fixed if net_basis else price

    sealed_low, sealed_trend = sealed_value(sealed["low"]), sealed_value(sealed["trend"])
    singles_low, singles_base = singles("conservador"), singles("base")
    conservative = singles_low - sealed_low if None not in (singles_low, sealed_low) else None
    base = singles_base - sealed_trend if None not in (singles_base, sealed_trend) else None

    if conservative is None or base is None:
        decision = "SIN_DATOS"
    elif conservative > 0 and base > 0:
        decision = "ABRIR"
    elif conservative < 0 and base < 0:
        decision = "MANTENER_SELLADO"
    else:
        decision = "ZONA_GRIS"

    return {
        "decision": decision,
        "basis": "neto" if net_basis else "bruto",
        "sealed_source": sealed["source"],
        "sealed_low": money(sealed["low"]),
        "sealed_trend": money(sealed["trend"]),
        "sealed_value_low": money(sealed_low),
        "sealed_value_base": money(sealed_trend),
        "singles_value_low": money(singles_low),
        "singles_value_base": money(singles_base),
        "open_advantage_low": money(conservative),
        "open_advantage_base": money(base),
        "sealed_profit_base": (
            money(sealed_trend - cost_total) if net_basis and sealed_trend is not None and cost_total is not None else None
        ),
        "market_history": history,
    }


def analyze(data: dict, prices: dict[tuple[str, str], dict], now: datetime, model: dict | None = None,
            references: dict[str, Decimal] | None = None, catalog: dict | None = None,
            pvp: dict | None = None, store: dict | None = None,
            card_names: dict[str, str] | None = None) -> dict:
    if not isinstance(data, dict):
        raise InputError("El JSON del drop debe ser un objeto.")
    if not data.get("drop") or not data.get("variant"):
        raise InputError("`drop` y `variant` son obligatorios.")
    catalog = catalog or {}
    data, drop_entry = resolve_drop(data, catalog)

    store_entry = (store or {}).get(normalize_drop_name(data["drop"]))
    checked_status, check_is_current = current_status(store_entry, now)
    status = data.get("status") or checked_status
    if status not in STATUSES:
        raise InputError(f"`status` debe ser uno de {STATUSES}.")

    selling = data.get("selling") or {}
    if not isinstance(selling, dict):
        raise InputError("`selling` debe ser un objeto.")
    official = read_amount(data, "official_price_eur")
    shipping = read_amount(data, "shipping_eur")
    other = read_amount(data, "other_costs_eur")
    fee_rate = read_amount(selling, "fee_rate", upper=Decimal(1))
    fixed = read_amount(selling, "fixed_costs_eur")
    sealed_fixed = read_amount(selling, "sealed_fixed_costs_eur")
    discount = read_amount(selling, "quick_sale_discount", upper=Decimal(1))
    cards = parse_cards(data)
    if card_names is not None:
        require_known_cards([c["card_name"] for c in cards if not c["collector_number"]], card_names)
    sealed = sealed_prices(data, drop_entry)

    pvp_source = "input" if official is not None else None
    if official is None and store_price(store_entry) is not None:
        official, pvp_source = store_price(store_entry), "store"
    if official is None and pvp:
        finishes = {card["finish"] for card in cards}
        drop_finish = "nonfoil" if finishes == {"nonfoil"} else "foil" if "nonfoil" not in finishes else "mixed"
        resolved = resolve_pvp(data["drop"], drop_finish, pvp["manual"], pvp["tiers"])
        if resolved:
            official, pvp_source = resolved

    known_costs = [v for v in (official, shipping, other) if v is not None]
    cost_known = sum(known_costs, Decimal(0)) if official is not None else None
    cost_total = cost_known if len(known_costs) == 3 else None

    warnings: list[str] = []
    if not data.get("status") and store_entry and not check_is_current:
        warnings.append("La comprobación de la tienda tiene más de 24 horas: vuelve a confirmar el estado.")
    elif not data.get("status") and not store_entry:
        warnings.append("Estado sin confirmar: anótalo en `data/store_status.csv` tras visitar la tienda.")
    elif data.get("status") and check_is_current and data["status"] != checked_status:
        warnings.append(f"El estado indicado ({data['status']}) no coincide con el registro de tienda ({checked_status}).")
    if pvp_source == "base":
        warnings.append("PVP base supuesto: compruébalo en la tienda oficial antes de comprar.")
    if status not in RANKABLE_STATUSES:
        warnings.append(f"Estado {status}: no entra en el ranking de compra actual.")
    if cost_total is None:
        warnings.append("Coste total incompleto: falta PVP, envío u otros cargos confirmados.")
    if fee_rate is None or fixed is None:
        warnings.append("Faltan costes de venta: los resultados son antes de comisiones y no son beneficio neto.")
    elif not selling.get("verified"):
        warnings.append("Los costes de venta son supuestos, no tarifas verificadas.")
    if discount is None:
        warnings.append("Sin descuento por venta rápida: el escenario conservador usa el mínimo anunciado.")

    rows = [prices.get((c["collector_number"], c["finish"])) for c in cards]
    all_rows = list(prices.values())
    detail = []
    for card, row in zip(cards, rows):
        prior = prior_sld(card, row, all_rows, references or {})
        card_value = card_estimate(card, row, prior, model)
        detail.append(
            {
                **card,
                "card_name": row["card_name"] if row else card["card_name"],
                "prior_sld": prior,
                "estimate": card_value,
                "art_reference": card_value[ART_VIEWS[card["art_view"]]] if card_value else None,
                "cardmarket_id": row["cardmarket_id"] if row else "",
                "price_status": row["price_status"] if row else "NOT_IN_DATASET",
                "price_guide_created_at": row["price_guide_created_at"] if row else "",
                "notes": row["notes"] if row else "",
                **{f: money(card_price(row, f)) for f in ("low", "trend", "avg1", "avg7", "avg30")},
            }
        )

    without_prior = [c["label"] for c in detail if not c["prior_sld"]["count"]]
    if without_prior:
        warnings.insert(0, f"Sin Secret Lair anteriores del mismo acabado: {', '.join(without_prior)}.")
    reference_min = reference_median = reference_margin = None
    if not without_prior:
        reference_min = sum(c["prior_sld"]["min_trend"] * c["quantity"] for c in detail)
        reference_median = sum(c["prior_sld"]["median_trend"] * c["quantity"] for c in detail)
        if cost_known is not None:
            reference_margin = reference_median - cost_known

    without_estimate = [c["label"] for c in detail if c["estimate"] is None]
    if without_estimate:
        warnings.append(f"Sin estimación calibrada: {', '.join(without_estimate)}.")
    estimate_totals = {"low": None, "central": None, "high": None, "art_view": None, "central_minus_known_cost": None}
    if not without_estimate:
        for key in ("low", "central", "high"):
            estimate_totals[key] = money(sum(c["estimate"][key] * c["quantity"] for c in detail))
        estimate_totals["art_view"] = money(sum(c["art_reference"] * c["quantity"] for c in detail))
        if cost_known is not None:
            estimate_totals["central_minus_known_cost"] = money(estimate_totals["central"] - cost_known)

    scenarios = {}
    exact_scenarios = {}
    for name, field in SCENARIOS:
        values = [card_price(row, field) for row in rows]
        missing = [c["label"] for c, v in zip(cards, values) if v is None]
        gross = None
        if not missing:
            gross = sum((v * c["quantity"] for c, v in zip(cards, values)), Decimal(0))
            if name == "conservador" and discount is not None:
                gross *= 1 - discount

        fees = net = profit = None
        if gross is not None and fee_rate is not None and fixed is not None:
            fees = gross * fee_rate
            net = gross - fees - fixed
            if cost_total is not None:
                profit = net - cost_total
        before_fees = gross - cost_known if gross is not None and cost_known is not None else None

        if missing:
            warnings.append(f"Escenario {name}: sin precio para {', '.join(missing)}.")
        exact_scenarios[name] = {"gross_G": gross, "net_income_N": net}
        scenarios[name] = {
            "price_field": field,
            "gross_G": money(gross),
            "fees_F": money(fees),
            "selling_costs_E": money(fixed) if gross is not None else None,
            "net_income_N": money(net),
            "profit_B": money(profit),
            "margin_before_selling_costs": money(before_fees),
            "missing_cards": missing,
        }

    break_even = None
    if cost_total is not None and fee_rate is not None and fixed is not None:
        break_even = (cost_total + fixed) / (1 - fee_rate)

    top_share = None
    base_values = [card_price(row, "trend") for row in rows]
    if all(v is not None for v in base_values):
        totals = [v * c["quantity"] for c, v in zip(cards, base_values)]
        if sum(totals) > 0:
            top_share = (max(totals) / sum(totals)).quantize(Decimal("0.001"), ROUND_HALF_UP)

    decision = open_or_keep(
        exact_scenarios, sealed, fee_rate, fixed, sealed_fixed, cost_total, catalog.get("sealed_statistics") or {}
    )
    if decision["decision"] == "SIN_DATOS":
        warnings.append("Sin datos suficientes para comparar abrir con mantener sellado.")
    elif decision["basis"] == "bruto":
        warnings.append("Abrir o mantener se compara en bruto: añade comisiones y `sealed_fixed_costs_eur`.")
    if sealed["source"] == "foil_fields_of_base_product":
        warnings.append("El precio sellado foil procede de los campos foil del producto base en Cardmarket.")

    stale = guide_warning(all_rows, now)
    if stale:
        warnings.append(stale)

    return {
        "date_checked": now.isoformat(timespec="seconds"),
        "region": data.get("region", "EU"),
        "drop": data["drop"],
        "drop_detected": bool(drop_entry),
        "release_date": (drop_entry or {}).get("release_date"),
        "variant": data["variant"],
        "status": status,
        "eligible_for_ranking": status in RANKABLE_STATUSES,
        "official_price_P": money(official),
        "pvp_source": pvp_source,
        "shipping_S": money(shipping),
        "other_costs_T": money(other),
        "known_cost": money(cost_known),
        "total_cost_C": money(cost_total),
        "fee_rate_r": fee_rate,
        "fixed_costs_K": money(fixed),
        "fees_verified": bool(selling.get("verified")),
        "quick_sale_discount": discount,
        "break_even_gross": money(break_even),
        "top_card_share_of_trend": top_share,
        "prior_sld_reference": {
            "min_total": money(reference_min),
            "median_total": money(reference_median),
            "median_minus_known_cost": money(reference_margin),
            "cards_without_prior_sld": without_prior,
        },
        "estimate_totals": estimate_totals,
        "model_backtest": (model or {}).get("backtest"),
        "open_or_keep": decision,
        "scenarios": scenarios,
        "cards": detail,
        "warnings": warnings,
        "limitations": [
            "La guía no incluye número de anuncios, idioma, estado ni ventas individuales.",
            "`low` es un precio anunciado; ningún escenario garantiza el precio de venta.",
            "La estimación se calibra con precios actuales, no con los del día de lanzamiento.",
            "Los totales de la estimación suman rangos por carta y no son un rango del drop completo.",
            "`art_view` es una valoración subjetiva: sitúa la carta dentro del rango, pero no lo amplía.",
        ],
    }


def show(value: object) -> str:
    return "n/d" if value is None else str(value)


def render_markdown(result: dict) -> str:
    lines = [
        f"# {result['drop']} — {result['variant']}",
        "",
        f"- Consulta: {result['date_checked']} | Región: {result['region']}",
        f"- Drop en catálogo: {'sí' if result['drop_detected'] else 'no'} | Lanzamiento: {show(result['release_date'])}",
        f"- Estado: {result['status']} | En ranking: {'sí' if result['eligible_for_ranking'] else 'no'}",
        f"- PVP: {show(result['official_price_P'])} € ({PVP_LABELS.get(result['pvp_source'], 'desconocido')}) | "
        f"Envío: {show(result['shipping_S'])} € | "
        f"Otros cargos: {show(result['other_costs_T'])} €",
        f"- Coste total: {show(result['total_cost_C'])} € | Coste conocido: {show(result['known_cost'])} €",
        f"- Punto de equilibrio (ingreso bruto): {show(result['break_even_gross'])} €",
        f"- Peso de la carta principal (tendencia): {show(result['top_card_share_of_trend'])}",
        "",
        "## Secret Lair anteriores de cada carta",
        "| Carta | Acabado | Nº previos | Mínimo | P25 | Mediana | P75 | Máximo | Bajo impresión normal | Impresión normal | Prima SLD |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for card in result["cards"]:
        prior = card["prior_sld"]
        premium = f"x{prior['premium_multiple']}" if prior["premium_multiple"] is not None else "n/d"
        lines.append(
            f"| {card['card_name'] or card['label']} | {card['finish']} | {prior['count']} | "
            f"{show(prior['min_trend'])} | {show(prior['p25_trend'])} | {show(prior['median_trend'])} | "
            f"{show(prior['p75_trend'])} | {show(prior['max_trend'])} | {show(prior['below_regular_count'])} | "
            f"{show(prior['regular_median_trend'])} | {premium} |"
        )
    lines += ["", "### Versiones que comparar con el arte del drop"]
    for card in result["cards"]:
        prior = card["prior_sld"]
        for title, key in (("más valiosas", "highest"), ("menos valiosas", "lowest")):
            items = ", ".join(
                f"#{h['collector_number']} {h['trend']} € ({h['artist']})" for h in prior[key]
            ) or "n/d"
            lines.append(f"- {card['card_name'] or card['label']}, {title}: {items}")

    reference = result["prior_sld_reference"]
    lines += [
        "",
        f"- Referencia del drop con mínimos previos: {show(reference['min_total'])} €",
        f"- Referencia del drop con medianas previas: {show(reference['median_total'])} €",
        f"- Mediana previa menos coste conocido: {show(reference['median_minus_known_cost'])} €",
        "",
        "## Estimación calibrada",
        "| Carta | Base | P10 | Bajo (P25) | Central | Alto (P75) | P90 | Arte | Referencia arte |",
        "|---|---|---:|---:|---:|---:|---:|---|---:|",
    ]
    for card in result["cards"]:
        value = card["estimate"] or {}
        lines.append(
            f"| {card['card_name'] or card['label']} | {value.get('basis', 'n/d')} | {show(value.get('p10'))} | "
            f"{show(value.get('low'))} | {show(value.get('central'))} | {show(value.get('high'))} | "
            f"{show(value.get('p90'))} | {card['art_view']} | {show(card['art_reference'])} |"
        )
    totals = result["estimate_totals"]
    lines += [
        "",
        f"- Suma por carta: bajo {show(totals['low'])} €, central {show(totals['central'])} €, alto {show(totals['high'])} €",
        f"- Suma según la valoración del arte: {show(totals['art_view'])} €",
        f"- Central menos coste conocido: {show(totals['central_minus_known_cost'])} €",
    ]
    test = result["model_backtest"]
    if test:
        lines.append(
            f"- Prueba del modelo: error típico x{test['median_error_multiple']}; "
            f"el precio real cayó dentro del rango el {float(test['range_coverage']):.0%} de las veces."
        )
    lines += [
        "- Es una estimación orientativa y no forma parte del beneficio estimado.",
        "",
        "## Cartas",
        "| Nº | Carta | Acabado | Cant. | Mínimo | Tendencia | Media 7d | Media 30d | Estado del precio |",
        "|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for card in result["cards"]:
        lines.append(
            f"| {card['collector_number'] or 'n/d'} | {card['card_name'] or 'n/d'} | {card['finish']} | "
            f"{card['quantity']} | {show(card['low'])} | {show(card['trend'])} | {show(card['avg7'])} | "
            f"{show(card['avg30'])} | {card['price_status']} |"
        )
    lines += [
        "",
        "## Escenarios",
        "| Escenario | Precio usado | Bruto G | Comisiones F | Costes E | Neto N | Beneficio B | Margen antes de costes de venta |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, item in result["scenarios"].items():
        lines.append(
            f"| {name} | {item['price_field']} | {show(item['gross_G'])} | {show(item['fees_F'])} | "
            f"{show(item['selling_costs_E'])} | {show(item['net_income_N'])} | {show(item['profit_B'])} | "
            f"{show(item['margin_before_selling_costs'])} |"
        )

    decision = result["open_or_keep"]
    history = decision["market_history"]
    lines += [
        "",
        "## Abrir o mantener sellado",
        f"- Mejor salida según precios: **{decision['decision']}** (comparación en {decision['basis']})",
        f"- Sellado: mínimo {show(decision['sealed_low'])} €, tendencia {show(decision['sealed_trend'])} €",
        "",
        "| Escenario | Vender singles | Vender sellado | Ventaja de abrir |",
        "|---|---:|---:|---:|",
        f"| Conservador (mínimos) | {show(decision['singles_value_low'])} | {show(decision['sealed_value_low'])} | {show(decision['open_advantage_low'])} |",
        f"| Base (tendencia) | {show(decision['singles_value_base'])} | {show(decision['sealed_value_base'])} | {show(decision['open_advantage_base'])} |",
    ]
    if history.get("drops"):
        lines += [
            "",
            f"- Contexto en {history['drops']} drops: singles/sellado mediano x{history['median_singles_to_sealed']}; "
            f"los singles superan al sellado en el {float(history['share_singles_above_sealed']):.0%}.",
        ]
    lines += ["", "## Avisos"] + [f"- {text}" for text in result["warnings"]]
    lines += ["", "## Limitaciones"] + [f"- {text}" for text in result["limitations"]]
    return "\n".join(lines) + "\n"


def write_csv(result: dict, path: Path) -> None:
    decision = result["open_or_keep"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, restval="")
        writer.writeheader()
        for card in result["cards"]:
            prior = card["prior_sld"]
            value = card["estimate"] or {}
            writer.writerow(
                {
                    "date_checked": result["date_checked"],
                    "region": result["region"],
                    "drop": result["drop"],
                    "variant": result["variant"],
                    "status": result["status"],
                    "official_price_eur": result["official_price_P"],
                    "shipping_eur": result["shipping_S"],
                    "other_costs_eur": result["other_costs_T"],
                    "card_name": card["card_name"],
                    "collector_number": card["collector_number"],
                    "finish": card["finish"],
                    "quantity": card["quantity"],
                    "cardmarket_id": card["cardmarket_id"],
                    "price_status": card["price_status"],
                    "cm_low_eur": card["low"],
                    "cm_trend_eur": card["trend"],
                    "cm_avg1_eur": card["avg1"],
                    "cm_avg7_eur": card["avg7"],
                    "cm_avg30_eur": card["avg30"],
                    "prior_sld_count": prior["count"],
                    "prior_sld_min_trend_eur": prior["min_trend"],
                    "prior_sld_p25_trend_eur": prior["p25_trend"],
                    "prior_sld_median_trend_eur": prior["median_trend"],
                    "prior_sld_p75_trend_eur": prior["p75_trend"],
                    "prior_sld_max_trend_eur": prior["max_trend"],
                    "prior_sld_below_regular_count": prior["below_regular_count"],
                    "regular_median_trend_eur": prior["regular_median_trend"],
                    "sld_premium_multiple": prior["premium_multiple"],
                    "estimate_low_eur": value.get("low"),
                    "estimate_central_eur": value.get("central"),
                    "estimate_high_eur": value.get("high"),
                    "estimate_basis": value.get("basis"),
                    "art_view": card["art_view"],
                    "art_reference_eur": card["art_reference"],
                    "sealed_low_eur": decision["sealed_low"],
                    "sealed_trend_eur": decision["sealed_trend"],
                    "open_or_keep": decision["decision"],
                    "price_guide_created_at": card["price_guide_created_at"],
                    "source": "Cardmarket price guide; Scryfall; MTGJSON",
                    "notes": card["notes"],
                }
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?", help="JSON del drop")
    parser.add_argument("--prices", type=Path, default=DEFAULT_PRICES)
    parser.add_argument("--find-drop", metavar="TEXTO", help="Busca drops en el catálogo y termina")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--csv", type=Path, help="Guarda las cartas con el formato de market_data.csv")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    data_dir = args.prices.parent

    try:
        catalog = json.loads((data_dir / "sld_drops.json").read_text(encoding="utf-8"))
        if args.find_drop:
            for drop in find_drops(catalog["drops"], args.find_drop):
                sealed = "con precio sellado" if drop["sealed"] else "sin precio sellado"
                print(f"{drop['name']} | {drop['release_date']} | {drop['finish']} | {len(drop['cards'])} cartas | {sealed}")
            return 0
        if args.input is None:
            parser.error("indica un JSON del drop o usa --find-drop")
        data = json.loads(args.input.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        prices = load_prices(args.prices)
        model = json.loads((data_dir / "estimator_model.json").read_text(encoding="utf-8"))
        references = load_references(data_dir / "regular_references.csv")
        pvp = {"manual": load_manual_pvp(data_dir / "pvp_prices.csv"), "tiers": load_tiers()}
        now = datetime.now().astimezone()
        store = load_store_status(data_dir / "store_status.csv", now)
        card_names = load_card_names(data_dir / "card_names.json")
        result = analyze(data, prices, now, model, references, catalog, pvp, store, card_names)
    except FileNotFoundError as error:
        print(f"ERROR: no existe {error.filename}. Ejecuta update_prices.py.", file=sys.stderr)
        return 2
    except (InputError, PvpInputError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    if args.csv:
        write_csv(result, args.csv)
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(render_markdown(result), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
