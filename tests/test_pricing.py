from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from shopsource.db import connect, init_db, upsert_store
from shopsource.design_presets import PRESETS, apply_preset, contrast_ratio
from shopsource.pricing import (DEFAULT_POLICY, compute_price, estimate_profit, get_policy, resolve_price,
                                save_policy, validate_policy)
from shopsource.shopify_products import DirectShopifyProductPublisher, SparkFallbackPublisher


@pytest.fixture
def db():
    root = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    root.mkdir(parents=True)
    path = root / "price.sqlite3"
    init_db(path)
    upsert_store({"store_id": "s", "store_name": "S", "category": "c"}, path)
    with connect(path) as con:
        for index, (status, raw) in enumerate((("PRIMARY", {}), ("PRIMARY", {"shopify_selling_price": 77}),
                                               ("RESTRICTED", {}), ("REVIEW", {})), 1):
            con.execute("""INSERT INTO products(id,asin,title,price,raw_json,first_seen_at,last_seen_at)
                VALUES(?,?,?,?,?,'now','now')""", (index, f"B{index:09d}", f"Item {index}", 30, json.dumps(raw)))
            con.execute("""INSERT INTO store_product_decisions(store_id,product_id,price_status,risk_status,auto_status,final_status,classified_at)
                VALUES('s',?,'PRIMARY','SAFE',?,?,'now')""", (index, status, status))
    return path


@pytest.mark.parametrize("cost", [1, 9.99, 25, 30, 49.5, 120, 999.99])
@pytest.mark.parametrize("ending", [0.99, 0.95, 0])
def test_price_always_keeps_margin_and_minimum_profit(cost, ending):
    policy = validate_policy({"ending": ending})
    price = compute_price(cost, policy)
    profit = estimate_profit(cost, price, policy)
    assert round(price % 1, 2) == ending
    assert profit >= policy["min_profit"] - 0.01
    assert profit >= price * policy["margin_percent"] / 100 - 0.01


@pytest.mark.parametrize("cost", [None, 0, -5, "abc", float("nan"), float("inf")])
def test_unusable_cost_gives_no_price(cost):
    assert compute_price(cost, dict(DEFAULT_POLICY)) is None


def test_other_currency_gives_no_price():
    assert compute_price(30, dict(DEFAULT_POLICY), "CAD") is None


@pytest.mark.parametrize("bad", [{"margin_percent": 80, "payment_fee_percent": 20}, {"margin_percent": "x"},
                                 {"margin_percent": -1}, {"nope": 1}, {"ending": 5}, {"min_profit": float("nan")}])
def test_impossible_rules_are_rejected(bad):
    with pytest.raises(ValueError):
        validate_policy(bad)


def test_nothing_is_priced_before_the_operator_confirms(db):
    assert get_policy("s", db=db) is None
    assert resolve_price({}, 30, None) is None
    save_policy({"margin_percent": 10}, db=db)
    assert get_policy("s", db=db)["margin_percent"] == 10
    save_policy({"margin_percent": 40}, store_id="s", db=db)
    assert get_policy("s", db=db)["margin_percent"] == 40 and get_policy("other", db=db)["margin_percent"] == 10


def test_reading_the_rule_never_waits_for_an_open_write(db):
    with connect(db) as con:
        con.execute("UPDATE products SET title='x' WHERE id=1")
        assert get_policy("s", db=db) is None


def test_catalog_uses_the_rule_but_an_explicit_price_wins(db):
    publisher = DirectShopifyProductPublisher(db=db)
    prices = lambda: [row["selling_price"] for row in publisher._catalog_rows("s")][:2]
    assert prices() == [None, 77]
    save_policy(db=db)
    assert prices() == [compute_price(30, dict(DEFAULT_POLICY)), 77]
    with connect(db) as con:
        assert con.execute("SELECT price,raw_json FROM products WHERE id=1").fetchone()[:] == (30, "{}")


def test_spark_fallback_preview_counts_without_writing(db):
    preview = SparkFallbackPublisher().preview("s", limit=2, db=db)["package_preview"]
    assert preview == {"counts": {"PRIMARY": 2, "REVIEW": 1}, "available": 3, "product_count": 2}


def test_presets_are_readable_and_reach_the_brand_profile():
    for key, preset in PRESETS.items():
        colors = preset["colors"]
        assert contrast_ratio(colors["primary"], colors["secondary"]) >= 7, key
        assert contrast_ratio(colors["accent"], "#FFFFFF") >= 4.5, key
        assert apply_preset({}, key)["brand_colors"] == colors
    with pytest.raises(ValueError):
        apply_preset({}, "missing")
