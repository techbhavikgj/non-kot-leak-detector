"""Load one night of exports and run the four reconciliation checks."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


class DataError(Exception):
    """Raised when a night folder is missing files or has unreadable rows."""


REQUIRED_FILES = (
    "config.json",
    "recipes.csv",
    "pos_bills.csv",
    "pos_items.csv",
    "kitchen_issues.csv",
    "parcel_containers.csv",
    "covers.csv",
    "kot_log.csv",
    "cash_close.csv",
)

DIGITAL_MODES = {"upi", "card", "delivery_app"}
PARCEL_TYPES = {"parcel", "delivery_app"}


def read_csv(path: Path) -> list[dict[str, str]]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))
    except OSError as exc:
        raise DataError(f"cannot read {path.name}: {exc}") from exc


def load_night(data_dir: Path) -> dict[str, Any]:
    if not data_dir.is_dir():
        raise DataError("folder does not exist")
    missing = [name for name in REQUIRED_FILES if not (data_dir / name).is_file()]
    if missing:
        raise DataError("missing " + ", ".join(missing))
    try:
        config = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataError(f"cannot read config.json: {exc}") from exc

    recipes: dict[str, dict[str, float]] = defaultdict(dict)
    prices: dict[str, int] = {}
    for row in read_csv(data_dir / "recipes.csv"):
        dish = row["dish"]
        recipes[dish][row["ingredient"]] = float(row["grams_per_plate"])
        prices[dish] = int(row["price_inr"])

    bills = read_csv(data_dir / "pos_bills.csv")
    items = read_csv(data_dir / "pos_items.csv")
    issues = {
        row["ingredient"]: float(row["issued_kg"]) * 1000.0
        for row in read_csv(data_dir / "kitchen_issues.csv")
    }
    parcel_rows = read_csv(data_dir / "parcel_containers.csv")
    if not parcel_rows:
        raise DataError("parcel_containers.csv has no rows")
    covers = {
        (row["captain"], row["shift"]): int(row["covers_served"])
        for row in read_csv(data_dir / "covers.csv")
    }
    cash_rows = read_csv(data_dir / "cash_close.csv")
    if not cash_rows:
        raise DataError("cash_close.csv has no rows")

    return {
        "config": config,
        "recipes": recipes,
        "prices": prices,
        "bills": bills,
        "items": items,
        "issues_g": issues,
        "parcel": parcel_rows[0],
        "covers": covers,
        "kots": read_csv(data_dir / "kot_log.csv"),
        "declared_cash": int(cash_rows[0]["declared_cash_inr"]),
        "data_dir": str(data_dir),
    }


def rupees(amount: float) -> str:
    return f"₹{amount:,.0f}"


def kg(grams: float) -> str:
    return f"{grams / 1000.0:.2f} kg"


def check_ingredients(night: dict[str, Any]) -> list[dict[str, Any]]:
    config = night["config"]
    tolerance = float(config["kitchen_waste_tolerance_pct"]) / 100.0
    theoretical: dict[str, float] = defaultdict(float)
    for item in night["items"]:
        dish = item["dish"]
        qty = int(item["qty"])
        recipe = night["recipes"].get(dish)
        if recipe is None:
            raise DataError(f"no recipe for billed dish {dish}")
        for ingredient, grams in recipe.items():
            theoretical[ingredient] += grams * qty

    exceptions = []
    signatures = config["signature_dish_for_ingredient"]
    for ingredient in config["key_ingredients"]:
        issued = night["issues_g"].get(ingredient)
        if issued is None:
            raise DataError(f"kitchen issue missing for {ingredient}")
        needed = theoretical.get(ingredient, 0.0)
        allowed = needed * (1.0 + tolerance)
        if issued <= allowed:
            continue
        extra = issued - needed
        dish = signatures[ingredient]
        grams_per_plate = night["recipes"][dish][ingredient]
        plates = extra / grams_per_plate
        gap = plates * night["prices"][dish]
        exceptions.append(
            {
                "check": "ingredient_recipe",
                "severity": "high",
                "title": f"{ingredient.replace('_', ' ').title()} issued above billed recipes",
                "detail": (
                    f"Kitchen issued {kg(issued)} of {ingredient.replace('_', ' ')}, "
                    f"but billed dishes need {kg(needed)} "
                    f"(waste band {config['kitchen_waste_tolerance_pct']:.0f}%). "
                    f"Using {dish} as the signature dish "
                    f"({grams_per_plate:.0f} g per plate), the extra {kg(extra)} is "
                    f"equivalent to about {plates:.1f} unbilled plates. "
                    f"Estimated revenue gap {rupees(gap)}."
                ),
                "estimated_gap_inr": round(gap),
                "evidence": {
                    "ingredient": ingredient,
                    "issued_kg": round(issued / 1000.0, 3),
                    "theoretical_kg": round(needed / 1000.0, 3),
                    "variance_pct": round(((issued - needed) / needed) * 100.0, 2) if needed else None,
                    "estimated_unbilled_plates": round(plates, 1),
                    "signature_dish": dish,
                },
            }
        )
    return exceptions


def check_parcels(night: dict[str, Any]) -> list[dict[str, Any]]:
    billed = [bill for bill in night["bills"] if bill["order_type"] in PARCEL_TYPES]
    billed_count = len(billed)
    issued = int(night["parcel"]["containers_issued"])
    damaged = int(night["parcel"]["containers_damaged"])
    usable = issued - damaged
    gap = usable - billed_count
    tolerance = int(night["config"]["parcel_container_tolerance"])
    if gap <= tolerance:
        return []
    avg_ticket = (
        sum(int(bill["amount_inr"]) for bill in billed) / billed_count if billed_count else 0
    )
    estimated = gap * avg_ticket
    parcel_n = sum(1 for bill in billed if bill["order_type"] == "parcel")
    app_n = billed_count - parcel_n
    return [
        {
            "check": "parcel_containers",
            "severity": "high",
            "title": "Parcel containers issued above billed takeaway and delivery-app orders",
            "detail": (
                f"Parcel counter issued {issued} containers ({damaged} damaged). "
                f"POS shows {parcel_n} parcel bills and {app_n} delivery-app orders "
                f"({billed_count} total). {gap} containers have no matching bill. "
                f"At the average parcel ticket of {rupees(avg_ticket)}, "
                f"estimated revenue gap {rupees(estimated)}."
            ),
            "estimated_gap_inr": round(estimated),
            "evidence": {
                "containers_issued": issued,
                "containers_damaged": damaged,
                "billed_parcel_orders": parcel_n,
                "billed_delivery_app_orders": app_n,
                "unexplained_containers": gap,
            },
        }
    ]


def captain_shift_stats(night: dict[str, Any]) -> dict[tuple[str, str], dict[str, float]]:
    stats: dict[tuple[str, str], dict[str, float]] = {}
    for bill in night["bills"]:
        if bill["order_type"] != "dine_in":
            continue
        key = (bill["captain"], bill["shift"])
        row = stats.setdefault(
            key,
            {
                "bills": 0,
                "billed_covers": 0,
                "revenue": 0,
                "cash": 0,
                "upi": 0,
            },
        )
        amount = int(bill["amount_inr"])
        row["bills"] += 1
        row["billed_covers"] += int(bill["covers"])
        row["revenue"] += amount
        if bill["payment_mode"] == "cash":
            row["cash"] += amount
        elif bill["payment_mode"] == "upi":
            row["upi"] += amount
    for key, served in night["covers"].items():
        row = stats.setdefault(
            key,
            {"bills": 0, "billed_covers": 0, "revenue": 0, "cash": 0, "upi": 0},
        )
        row["covers_served"] = served
    for row in stats.values():
        row.setdefault("covers_served", row["billed_covers"])
        served = row["covers_served"] or 1
        row["bill_per_cover"] = row["revenue"] / served
        denom = row["cash"] + row["upi"]
        row["cash_share"] = (row["cash"] / denom) if denom else 0.0
        row["unbilled_covers"] = row["covers_served"] - row["billed_covers"]
    return stats


def check_covers(night: dict[str, Any]) -> list[dict[str, Any]]:
    config = night["config"]
    stats = captain_shift_stats(night)
    exceptions = []
    by_shift: dict[str, list[tuple[str, dict[str, float]]]] = defaultdict(list)
    for (captain, shift), row in stats.items():
        by_shift[shift].append((captain, row))

    flagged: set[tuple[str, str]] = set()
    for (captain, shift), row in sorted(stats.items()):
        reasons = []
        gap = 0.0
        unbilled = row["unbilled_covers"]
        if unbilled >= int(config["unbilled_covers_threshold"]):
            reasons.append(
                f"{int(row['covers_served'])} covers served but only "
                f"{int(row['billed_covers'])} covers billed "
                f"({int(unbilled)} guests with no matching bill)"
            )

        peers = [peer for peer in by_shift[shift] if peer[0] != captain]
        if peers:
            peer_rpc = sum(peer[1]["bill_per_cover"] for peer in peers) / len(peers)
            peer_cash = sum(peer[1]["cash_share"] for peer in peers) / len(peers)
            low_pct = float(config["bill_per_cover_low_pct"]) / 100.0
            if peer_rpc and row["bill_per_cover"] < peer_rpc * (1.0 - low_pct):
                reasons.append(
                    f"average bill per cover {rupees(row['bill_per_cover'])} vs "
                    f"shift peer average {rupees(peer_rpc)}"
                )
                gap = max(gap, (peer_rpc - row["bill_per_cover"]) * row["covers_served"])
            high_pp = float(config["cash_share_high_pp"]) / 100.0
            if row["cash_share"] > peer_cash + high_pp:
                reasons.append(
                    f"cash-to-UPI share {row['cash_share'] * 100:.0f}% vs "
                    f"shift peer average {peer_cash * 100:.0f}%"
                )

        if not reasons:
            continue
        flagged.add((captain, shift))
        exceptions.append(
            {
                "check": "covers_captain",
                "severity": "high",
                "title": f"{captain} is an outlier on the {shift.replace('_', ' ')} shift",
                "detail": (
                    f"{captain} raised {int(row['bills'])} dine-in bills for "
                    f"{rupees(row['revenue'])}. " + "; ".join(reasons) + "."
                ),
                "estimated_gap_inr": round(gap),
                "evidence": {
                    "captain": captain,
                    "shift": shift,
                    "covers_served": int(row["covers_served"]),
                    "billed_covers": int(row["billed_covers"]),
                    "bills_raised": int(row["bills"]),
                    "billed_revenue_inr": int(row["revenue"]),
                    "bill_per_cover_inr": round(row["bill_per_cover"], 2),
                    "cash_share": round(row["cash_share"], 3),
                    "unbilled_covers": int(unbilled),
                },
            }
        )
    return exceptions


def check_kot_and_cash(night: dict[str, Any]) -> list[dict[str, Any]]:
    exceptions = []
    for kot in night["kots"]:
        action = kot["action"].strip().lower()
        if action not in {"deleted", "voided"}:
            continue
        if kot.get("approved_by", "").strip():
            continue
        dish = kot["dish"]
        qty = int(kot["qty"])
        price = night["prices"].get(dish, 0)
        gap = qty * price
        exceptions.append(
            {
                "check": "kot_deletion",
                "severity": "high",
                "title": f"{kot['kot_id']} deleted without manager approval",
                "detail": (
                    f"{kot['kot_id']} ({dish} x{qty}) was {action} at {kot['time']} "
                    f"on the {kot['shift'].replace('_', ' ')} shift by captain "
                    f"{kot['captain']}, with no manager approval and no bill. "
                    f"Estimated revenue gap {rupees(gap)}."
                ),
                "estimated_gap_inr": gap,
                "evidence": {
                    "kot_id": kot["kot_id"],
                    "dish": dish,
                    "qty": qty,
                    "time": kot["time"],
                    "captain": kot["captain"],
                    "shift": kot["shift"],
                    "approved_by": kot.get("approved_by", ""),
                },
            }
        )

    billed_sales = sum(int(bill["amount_inr"]) for bill in night["bills"])
    digital = sum(
        int(bill["amount_inr"])
        for bill in night["bills"]
        if bill["payment_mode"] in DIGITAL_MODES
    )
    expected_cash = billed_sales - digital
    declared = night["declared_cash"]
    shortfall = expected_cash - declared
    tolerance = int(night["config"]["cash_shortfall_tolerance_inr"])
    if shortfall > tolerance:
        exceptions.append(
            {
                "check": "cash_close",
                "severity": "high",
                "title": "Declared cash is short of billed cash sales",
                "detail": (
                    f"Billed sales {rupees(billed_sales)} minus UPI, card, and "
                    f"delivery-app settlements {rupees(digital)} leaves expected cash "
                    f"{rupees(expected_cash)}. Counter declared {rupees(declared)}. "
                    f"Shortfall {rupees(shortfall)}."
                ),
                "estimated_gap_inr": shortfall,
                "evidence": {
                    "billed_sales_inr": billed_sales,
                    "digital_settlements_inr": digital,
                    "expected_cash_inr": expected_cash,
                    "declared_cash_inr": declared,
                    "shortfall_inr": shortfall,
                },
            }
        )
    return exceptions


def run_reconciliation(data_dir: Path | str) -> dict[str, Any]:
    night = load_night(Path(data_dir))
    exceptions = []
    exceptions.extend(check_ingredients(night))
    exceptions.extend(check_parcels(night))
    exceptions.extend(check_covers(night))
    exceptions.extend(check_kot_and_cash(night))
    config = night["config"]
    date = datetime.strptime(config["business_date"], "%Y-%m-%d")
    return {
        "restaurant_name": config["restaurant_name"],
        "business_date": config["business_date"],
        "business_date_label": date.strftime("%A, %d %b %Y"),
        "data_dir": night["data_dir"],
        "checks_run": [
            "ingredient_recipe",
            "parcel_containers",
            "covers_captain",
            "kot_deletion",
            "cash_close",
        ],
        "exception_count": len(exceptions),
        "exceptions": exceptions,
        "estimated_gap_inr": sum(item["estimated_gap_inr"] for item in exceptions),
        "all_clear": not exceptions,
    }


def render_text(report: dict[str, Any]) -> str:
    lines = [
        "NIGHTLY OWNER EXCEPTION DIGEST",
        f"Restaurant: {report['restaurant_name']}",
        f"Date: {report['business_date_label']}",
        f"Source folder: {report['data_dir']}",
        "",
    ]
    if report["all_clear"]:
        lines.extend(
            [
                "All checks are green. Kitchen stock, parcel containers, covers,",
                "KOT deletions, and cash close sit inside tonight's tolerances.",
                "No owner action needed.",
            ]
        )
        return "\n".join(lines) + "\n"

    lines.append(
        f"{report['exception_count']} exceptions need your review tonight."
    )
    lines.append(
        "These signals overlap, so do not add the rupee gaps into one loss figure."
    )
    lines.append("Review exceptions, not ledgers.")
    lines.append("")
    for index, item in enumerate(report["exceptions"], start=1):
        lines.append(f"{index}. {item['title']}")
        lines.append(f"   {item['detail']}")
        lines.append("")
    lines.append(
        "A small gap caught tonight is cheaper than a large fraud next year."
    )
    return "\n".join(lines) + "\n"


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Nightly Owner Exception Digest",
        "",
        f"**Restaurant:** {report['restaurant_name']}  ",
        f"**Date:** {report['business_date_label']}  ",
        f"**Source folder:** `{report['data_dir']}`",
        "",
    ]
    if report["all_clear"]:
        lines.append(
            "All checks are green. Kitchen stock, parcel containers, covers, "
            "KOT deletions, and cash close sit inside tonight's tolerances."
        )
        return "\n".join(lines) + "\n"

    lines.append(
        f"**{report['exception_count']} exceptions** need review. "
        "Signals overlap, so do not add the rupee gaps into one loss figure."
    )
    lines.append("")
    for item in report["exceptions"]:
        lines.append(f"## {item['title']}")
        lines.append("")
        lines.append(item["detail"])
        lines.append("")
    lines.append("_Review exceptions, not ledgers._")
    return "\n".join(lines) + "\n"


def render_digest(report: dict[str, Any], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(report, indent=2, ensure_ascii=False)
    if fmt == "markdown":
        return render_markdown(report)
    if fmt == "text":
        return render_text(report)
    raise ValueError(f"unknown format {fmt}")
