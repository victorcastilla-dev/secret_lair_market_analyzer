"""Estimación calibrada del precio de una impresión Secret Lair.

Combina dos señales en escala logarítmica: la mediana de los Secret Lair
anteriores de la carta y un modelo basado en su impresión normal. El rango sale
de los errores reales del modelo, no de la dispersión de las versiones previas.
"""
from __future__ import annotations

import math
from collections import defaultdict
from statistics import linear_regression, median, quantiles

from drop_catalog import normalize_card_name

BASIC_LANDS = {"plains", "island", "swamp", "mountain", "forest", "wastes"} | {
    f"snow-covered {land}" for land in ("plains", "island", "swamp", "mountain", "forest")
}
SHRINKAGE_GRID = (0, 0.5, 1, 2, 4, 8, 16)
BACKTEST_CUTOFF = "2025-01-01"
MIN_BUCKET_SIZE = 30
MANY_PRIOR_PRINTS = 4


def finish_group(finish: str) -> str:
    return "nonfoil" if finish == "nonfoil" else "foil"


def bucket_for(prior_count: int, has_regular: bool) -> str | None:
    if not has_regular:
        return "prior_only" if prior_count else None
    if prior_count == 0:
        return "no_prior"
    return "many_prior" if prior_count >= MANY_PRIOR_PRINTS else "few_prior"


def number(value: object) -> float | None:
    if value in ("", None):
        return None
    parsed = float(value)
    return parsed if parsed > 0 else None


def observations(rows: list[dict]) -> list[dict]:
    """Prepara cada impresión con la información disponible al publicarse."""
    groups = defaultdict(list)
    for row in rows:
        trend = number(row["cm_trend_eur"])
        name = normalize_card_name(row["card_name"])
        if row["price_status"] == "OK" and trend and row["oracle_id"] and name not in BASIC_LANDS:
            groups[(row["oracle_id"], row["finish"])].append({**row, "_trend": trend})

    result = []
    for (_, finish), prints in groups.items():
        for item in prints:
            earlier = [o["_trend"] for o in prints if o["released_at"] < item["released_at"]]
            result.append(
                {
                    "group": finish_group(finish),
                    "released_at": item["released_at"],
                    "trend": item["_trend"],
                    "regular": number(item["regular_median_trend_eur"]),
                    "prior_median": median(earlier) if earlier else None,
                    "prior_count": len(earlier),
                    "prior_range": quantiles(earlier, n=4, method="inclusive") if len(earlier) >= 4 else None,
                }
            )
    return result


def fit_coefficients(items: list[dict]) -> dict:
    usable = [o for o in items if o["regular"]]
    if len(usable) < 2:
        raise ValueError("No hay datos suficientes para ajustar el modelo.")

    def fit(subset: list[dict]) -> list[float]:
        fitted = linear_regression(
            [math.log(o["regular"]) for o in subset], [math.log(o["trend"]) for o in subset]
        )
        return [fitted.intercept, fitted.slope]

    pooled = fit(usable)
    coefficients = {}
    for group in ("nonfoil", "foil"):
        subset = [o for o in usable if o["group"] == group]
        coefficients[group] = fit(subset) if len(subset) >= MIN_BUCKET_SIZE else pooled
    return coefficients


def log_prediction(coefficients: dict, shrinkage: dict, group: str, regular: float | None,
                   prior_median: float | None, prior_count: int) -> float | None:
    if regular is None:
        return math.log(prior_median) if prior_median else None
    intercept, slope = coefficients[group]
    from_regular = intercept + slope * math.log(regular)
    if not prior_median:
        return from_regular
    weight = prior_count / (prior_count + shrinkage[bucket_for(prior_count, True)])
    return weight * math.log(prior_median) + (1 - weight) * from_regular


def residual(coefficients: dict, shrinkage: dict, item: dict) -> float | None:
    predicted = log_prediction(coefficients, shrinkage, item["group"], item["regular"],
                               item["prior_median"], item["prior_count"])
    return None if predicted is None else math.log(item["trend"]) - predicted


def summarize(errors: list[float]) -> dict:
    q10, q25, q50, q75, q90 = (quantiles(errors, n=20, method="inclusive")[i] for i in (1, 4, 9, 14, 17))
    return {"q10": q10, "q25": q25, "q50": q50, "q75": q75, "q90": q90, "n": len(errors)}


def fit_model(items: list[dict]) -> dict:
    coefficients = fit_coefficients(items)

    shrinkage = {}
    for name in ("few_prior", "many_prior"):
        subset = [o for o in items if o["regular"] and bucket_for(o["prior_count"], True) == name]
        shrinkage[name] = min(
            SHRINKAGE_GRID,
            key=lambda k: sum(abs(residual(coefficients, {name: k}, o)) for o in subset),
        )

    by_bucket = defaultdict(list)
    for item in items:
        error = residual(coefficients, shrinkage, item)
        bucket = bucket_for(item["prior_count"], bool(item["regular"]))
        if error is not None and bucket:
            by_bucket[bucket].append(error)
            by_bucket["all"].append(error)

    residuals = {"all": summarize(by_bucket["all"])}
    for bucket in ("no_prior", "few_prior", "many_prior", "prior_only"):
        errors = by_bucket[bucket]
        residuals[bucket] = summarize(errors) if len(errors) >= MIN_BUCKET_SIZE else residuals["all"]
    return {"shrinkage": shrinkage, "coefficients": coefficients, "residuals": residuals}


def estimate(model: dict, finish: str, regular: float | None, prior_median: float | None,
             prior_count: int) -> dict | None:
    group = finish_group(finish)
    predicted = log_prediction(model["coefficients"], model["shrinkage"], group, regular,
                               prior_median, prior_count)
    bucket = bucket_for(prior_count, bool(regular))
    if predicted is None or bucket is None:
        return None
    errors = model["residuals"][bucket]
    return {
        "basis": bucket,
        "p10": math.exp(predicted + errors["q10"]),
        "low": math.exp(predicted + errors["q25"]),
        "central": math.exp(predicted + errors["q50"]),
        "high": math.exp(predicted + errors["q75"]),
        "p90": math.exp(predicted + errors["q90"]),
    }


def backtest(items: list[dict], cutoff: str = BACKTEST_CUTOFF) -> dict:
    """Ajusta con impresiones antiguas y mide el error en las posteriores."""
    train = [o for o in items if o["released_at"] < cutoff]
    test = [o for o in items if o["released_at"] >= cutoff]
    model = fit_model(train)

    errors, inside, prior_errors, previous_inside, previous_total = [], 0, [], 0, 0
    for item in test:
        result = estimate(model, item["group"], item["regular"], item["prior_median"], item["prior_count"])
        if result is None:
            continue
        errors.append(abs(math.log(item["trend"] / result["central"])))
        inside += result["low"] <= item["trend"] <= result["high"]
        if item["prior_median"]:
            prior_errors.append(abs(math.log(item["trend"] / item["prior_median"])))
        if item["prior_range"]:
            previous_total += 1
            previous_inside += item["prior_range"][0] <= item["trend"] <= item["prior_range"][2]

    return {
        "cutoff": cutoff,
        "train_prints": len(train),
        "test_prints": len(errors),
        "median_error_multiple": round(math.exp(median(errors)), 2),
        "range_coverage": round(inside / len(errors), 3),
        "target_coverage": 0.5,
        "prior_only_error_multiple": round(math.exp(median(prior_errors)), 2) if prior_errors else None,
        "previous_range_coverage": round(previous_inside / previous_total, 3) if previous_total else None,
    }


def build_model(rows: list[dict]) -> dict:
    items = observations(rows)
    return {**fit_model(items), "backtest": backtest(items)}
