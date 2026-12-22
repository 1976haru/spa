"""Shopify deliveries: a Spark Center upload folder, or hidden drafts in a connected shop."""
from __future__ import annotations

import csv
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..db import connect
from ..pricing import estimate_profit, get_policy
from ..security import redact_text

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Delivery:
    """What a route did with one shop's products."""
    shipped: list[dict]             # products that must not be sent again
    reference: str                  # package or sync run that holds them
    message: str
    needs_upload: bool = False      # the operator still has to upload the package
    result: dict = field(default_factory=dict)


def deliver_spark(context, store_id: str, products: list[dict], options: dict) -> Delivery:
    from ..connectors.spark_center_package import stage_package_for_spark_desktop
    from ..connectors.spark_link import dataset_name, missing_stock
    package, dropped = _create_package(context, store_id, [item["asin"] for item in products])
    shipped = [item for item in products if item["asin"] not in dropped]
    _write_price_guide(package, shipped, get_policy(store_id, db=context.db))
    dataset, note, no_stock = "", "", missing_stock(package.folder)
    if options["copy_to_spark"]:
        try:
            dataset = stage_package_for_spark_desktop(
                package.package_id, db=context.db, datasets_root=context.datasets_root,
                dataset_id=dataset_name(package.store_name, len(shipped)))["dataset_id"]
            note = " 스파크 프로그램에 넣었습니다."
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("Spark staging skipped for %s: %s", package.package_id, redact_text(exc, limit=300))
            note = " 스파크 프로그램 폴더를 찾지 못해 묶음 폴더만 만들었습니다."
    if no_stock:
        note += f" {len(no_stock)}개는 재고를 확인하지 못해 스파크에서 빠지거나 품절로 올라갈 수 있습니다."
    return Delivery(shipped, package.package_id, f"상품 {len(shipped)}개 묶음을 만들었습니다.{note}", needs_upload=True,
                    result={"folder": str(package.folder), "dataset_id": dataset, "skipped": len(dropped), "no_stock": len(no_stock)})


def _create_package(context, store_id: str, asins: list[str]):
    """Build a package; products that Spark's format cannot hold are left out once."""
    from ..connectors.spark_center_package import SparkCenterPackageService
    from ..connectors.spark_handoff import HandoffValidationError
    service = SparkCenterPackageService()
    try:
        return service.create(store_id=store_id, statuses=["PRIMARY"], limit=len(asins), asins=asins,
                              out_root=context.package_root, db=context.db), set()
    except HandoffValidationError as exc:
        report = Path(exc.result.validation_report_path) if exc.result else None
        errors = json.loads(report.read_text(encoding="utf-8"))["errors"] if report and report.is_file() else []
        bad = {asin for asin in asins if any(re.search(rf"\b{re.escape(asin)}\b", str(error)) for error in errors)}
        good = [asin for asin in asins if asin not in bad]
        if not bad or not good:
            raise
    return service.create(store_id=store_id, statuses=["PRIMARY"], limit=len(good), asins=good,
                          out_root=context.package_root, db=context.db), bad


def _write_price_guide(package, products: list[dict], policy: dict | None) -> None:
    """Suggested prices next to (never inside) the upload folder, which must stay JSON only."""
    path = package.manifest_path.with_name(f"{package.package_id}.prices.csv")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["ASIN", "상품명", "아마존 가격($)", "추천 판매가($)", "예상 이익($)"])
        for item in products:
            price = item["selling_price"]
            profit = estimate_profit(item["price"], price, policy) if policy and price is not None else ""
            title = str(item["title"])
            # A leading =,+,-,@ would run as a formula when the file is opened in Excel.
            writer.writerow([item["asin"], "'" + title if title[:1] in "=+-@" else title,
                             item["price"], price if price is not None else "", profit])


def is_connected(store_id: str, db=None) -> bool:
    from ..shopify_collections import get_connection
    return get_connection(store_id, db=db) is not None


def deliver_draft(context, store_id: str, products: list[dict], options: dict) -> Delivery:
    from ..shopify_products import DirectShopifyProductPublisher
    if context.publisher_factory is None and not is_connected(store_id, context.db):
        raise ValueError("이 샵은 아직 쇼피파이에 연결되지 않았습니다.")
    publisher = (context.publisher_factory or DirectShopifyProductPublisher)(db=context.db)
    by_id = {item["id"]: item for item in products}
    preview = publisher.preview(store_id, publish_status="DRAFT", master_product_ids=list(by_id))
    result = publisher.sync(preview["run_id"], confirmed=True, expected_input_hash=preview["input_hash"])
    with connect(context.db) as con:
        items = con.execute("SELECT master_product_id,status,error FROM shopify_product_sync_items WHERE run_id=?",
                            (preview["run_id"],)).fetchall()
    sent = [by_id[item["master_product_id"]] for item in items
            if item["status"] in {"SYNCED", "SYNCED_WITH_WARNINGS", "NO CHANGE"}]
    if not sent:
        reason = next((item["error"] for item in items if item["error"]), result.get("status", ""))
        raise RuntimeError(f"쇼피파이에 올라간 상품이 없습니다. {reason}")
    problems = len(products) - len(sent)
    return Delivery(sent, preview["run_id"], f"비공개 초안 {len(sent)}개를 올렸습니다."
                    + (f" {problems}개는 올리지 못했습니다." if problems else ""))
