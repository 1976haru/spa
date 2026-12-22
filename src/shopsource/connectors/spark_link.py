"""The easy path between this program and Spark Desktop, using only Spark's own data folders and list files.

What Spark 1.0.4 does with them was read from the installed program: it lists every folder under
``storage/datasets``, skips products without a positive ``quantity``, and accepts a CSV of Amazon search
links (category in the column left of the link, a limit in a column headed ``max``).
"""
from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from urllib.parse import quote_plus

from ..classifier import classify_store
from ..db import connect, get_store
from ..importer import import_products
from ..paths import EXPORT_DIR
from ..pricing import compute_price
from .base import ProductSourceConnector
from .spark_desktop_staging import spark_desktop_datasets_root

ITEM = re.compile(r"\d{9}\.json")


class SparkFolderConnector(ProductSourceConnector):
    """Reads one Spark dataset folder."""

    def iter_products(self, source: Path):
        for path in sorted(Path(source).iterdir()):
            if not ITEM.fullmatch(path.name):
                continue
            meta = {"job_id": Path(source).name, "source_file": path.name}
            try:
                payload = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(payload, dict):
                    raise ValueError("product is not an object")
            except (OSError, ValueError) as exc:
                yield {"_invalid": str(exc)}, {**meta, "error_code": "MALFORMED_JSON"}
                continue
            yield payload, {**meta, "collected_at": payload.get("_collectedAt"), "source_url": payload.get("_sourceUrl"),
                            "list_page": payload.get("_listPage")}


def dataset_name(shop_name: str, count: int, when: datetime | None = None) -> str:
    """Spark shows only the folder name, newest name first, so the name has to say what is inside."""
    name = re.sub(r"[^A-Za-z0-9]+", "-", shop_name).strip("-")[:40] or "shop"
    return f"{(when or datetime.now()):%Y%m%d-%H%M%S}_{name}_{count}"


def missing_stock(folder: str | Path) -> list[str]:
    """ASINs Spark would leave out or upload as sold out."""
    missing = []
    for path in sorted(Path(folder).glob("*.json")):
        item = json.loads(path.read_text(encoding="utf-8-sig"))
        amount = item.get("quantity")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
            missing.append(str(item.get("asin")))
    return missing


def spark_price_numbers(policy: dict, cheapest: float = 0) -> dict:
    """Spark sells at cost + percent + a fixed amount; for goods costing
    ``cheapest`` or more these two never earn less than our own price rule."""
    number = {key: Decimal(str(value)) for key, value in policy.items() if key != "currency"}
    fees = (number["payment_fee_percent"] + number["platform_fee_percent"] + number["refund_buffer_percent"]) / 100
    keep = 1 - fees - number["margin_percent"] / 100
    base = number["extra_cost"] + number["payment_fee_fixed"]
    percent = ((1 / keep - 1) * 100).to_integral_value(rounding=ROUND_CEILING)
    low, slope = Decimal(str(cheapest or 0)), 1 + percent / 100
    flat = max(base / keep, (low + base + number["min_profit"]) / (1 - fees) - low * slope, Decimal(0)).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    example = Decimal(30)
    return {"percent": int(percent), "flat": float(flat), "cheapest": float(low), "example_cost": 30.0,
            "example_spark": float((example * (1 + percent / 100) + flat).quantize(Decimal("0.01"))),
            "example_ours": compute_price(30, policy)}


def sourcing_list(store_id: str, per_search: int = 20, db=None) -> Path:
    """A list file for Spark's own Amazon collecting: one search per keyword of this shop."""
    profile = get_store(store_id, db)
    words = [str(row.get("keyword") or "").strip() for row in (profile.get("sourcing") or {}).get("recipes") or [] if isinstance(row, dict)]
    words = list(dict.fromkeys(word for word in words if word))
    if not words:
        raise ValueError("이 샵에는 정해 둔 검색어가 없습니다.")
    if not 1 <= int(per_search) <= 200:
        raise ValueError("검색어마다 모을 상품 수는 1개에서 200개 사이로 정해 주세요.")
    sourcing = profile["sourcing"]
    low, high = sourcing.get("price_min"), sourcing.get("price_max")
    # Amazon's own price filter, in cents. Spark splits lines on plain commas, so no cell may contain one.
    limits = f"&rh=p_36%3A{int(float(low) * 100)}-{int(float(high) * 100)}" if low is not None and high is not None else ""
    path = EXPORT_DIR / "spark_lists" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', store_id)}_{datetime.now():%Y%m%d-%H%M%S}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["category", "link", "max"])
        for word in words:
            writer.writerow([re.sub(r"[,\"\r\n]+", " ", word).title().strip(), f"https://www.amazon.com/s?k={quote_plus(word)}{limits}", int(per_search)])
    return path


def spark_folders(datasets_root: str | Path | None = None, db=None) -> list[dict]:
    """Folders inside Spark that hold products, newest first; the ones this program put there are marked."""
    root = Path(datasets_root) if datasets_root else spark_desktop_datasets_root()
    if not root.is_dir():
        return []
    with connect(db) as con:
        ours = {row["desktop_dataset_id"] for row in con.execute("SELECT desktop_dataset_id FROM export_runs WHERE desktop_dataset_id IS NOT NULL")}
    rows = []
    for folder in root.iterdir():
        if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
            continue
        count = sum(1 for path in folder.iterdir() if ITEM.fullmatch(path.name))
        if count:
            rows.append({"name": folder.name, "count": count, "ours": folder.name in ours, "changed": folder.stat().st_mtime})
    return sorted(rows, key=lambda row: row["changed"], reverse=True)


def bring_in(name: str, store_id: str, *, datasets_root: str | Path | None = None, db=None) -> dict:
    """Read one Spark folder (never changing it) and sort its products for this shop."""
    root = (Path(datasets_root) if datasets_root else spark_desktop_datasets_root()).resolve()
    folder = (root / name).resolve()
    if folder.parent != root or not folder.is_dir():
        raise ValueError("스파크에서 이 폴더를 찾지 못했습니다.")
    get_store(store_id, db)
    asins = set()
    for path in folder.iterdir():
        if not ITEM.fullmatch(path.name):
            continue
        try:
            item = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(item, dict) and item.get("asin"):
            asins.add(str(item["asin"]).strip().upper())
    if not asins:
        raise ValueError("이 폴더에는 읽을 수 있는 상품이 없습니다.")
    stats = import_products(folder, SparkFolderConnector(), "SPARK_STORAGE", db)
    classify_store(store_id, db)
    with connect(db) as con:
        fit = {row["asin"] for row in con.execute("""SELECT p.asin FROM products p JOIN store_product_decisions d ON d.product_id=p.id
            WHERE d.store_id=? AND d.final_status='PRIMARY' AND p.archived=0""", (store_id,))}
    return {"read": len(asins), "fit": len(asins & fit), "again": bool(stats.get("skipped"))}


