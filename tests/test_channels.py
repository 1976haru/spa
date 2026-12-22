from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from shopsource import channels
from shopsource.autopilot import DONE, ROUTES, UPLOAD_NEEDED, Autopilot
from shopsource.channels import (CHANNELS, Channel, Route, add_mall, addable_malls, find_route, list_malls,
                                 remove_mall)
from shopsource.channels.shopify import Delivery
from shopsource.db import connect, init_db, upsert_store
from shopsource.niche_templates import build_profile
from shopsource.pricing import compute_price, estimate_profit, get_policy, resolve_price, save_policy, validate_policy


@pytest.fixture
def db(monkeypatch):
    root = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    root.mkdir(parents=True)
    monkeypatch.setattr("shopsource.brand_automation.EXPORT_DIR", root / "exports")
    path = root / "channels.sqlite3"
    init_db(path)
    return path


def test_only_shopify_can_be_sent_to_today():
    assert set(ROUTES) == {"SPARK", "SHOPIFY_DRAFT"}
    assert [key for key, channel in CHANNELS.items() if channel.ready] == ["shopify"]
    assert find_route("SPARK")[1].live is False and find_route("SHOPIFY_DRAFT")[1].live is True
    with pytest.raises(ValueError):
        find_route("smartstore")


def test_malls_can_be_added_named_and_removed(db):
    assert [mall["key"] for mall in list_malls(db)] == ["shopify"]
    assert add_mall("coupang", db=db)["ready"] is False
    assert "coupang" not in addable_malls(db)
    assert add_mall(name=" 새로운   강의몰 ", db=db)["label"] == "새로운 강의몰"
    assert add_mall(name="스마트스토어", db=db)["key"] == "smartstore"  # a typed name finds the planned mall
    for bad in ({"key": "coupang"}, {"key": "shopify"}, {"key": "nope"}, {"name": "새로운 강의몰"}, {"name": "쇼피파이"}, {"name": " "}):
        with pytest.raises(ValueError):
            add_mall(**bad, db=db)
    remove_mall("coupang", db=db)
    assert [mall["label"] for mall in list_malls(db)] == ["쇼피파이", "새로운 강의몰", "스마트스토어"]
    with pytest.raises(ValueError):
        remove_mall("shopify", db=db)


def test_a_new_mall_plugs_in_without_touching_the_engine(db, monkeypatch):
    sent = []

    def deliver(context, store_id, products, options):
        assert context.db == db
        sent.extend(products)
        return Delivery(products, "NEW_1", "보냈습니다.")

    monkeypatch.setitem(channels.CHANNELS, "newmall", Channel("newmall", "새 몰", "KRW", "", (Route("NEW", "새 몰", deliver),)))
    upsert_store({**build_profile("car", 0, "201"), "sales_channel": "newmall",
                  "price_bands": [{"name": "won", "min": 0, "max": None, "status": "PRIMARY"}]}, db)
    upsert_store(build_profile("car", 1, "202"), db)
    with connect(db) as con:
        for number, currency in ((1, "KRW"), (2, "USD")):
            con.execute("""INSERT INTO products(asin,title,price,currency,raw_json,first_seen_at,last_seen_at)
                VALUES(?,?,?,?,?,'now','now')""", (f"B{number:09d}", f"trunk organizer {number}", 10000, currency,
                                                 json.dumps({"shopify_selling_price": 77})))
    save_policy({"currency": "KRW"}, db=db)
    pilot = Autopilot(db)
    with pytest.raises(ValueError):
        pilot.start(["202"], route="NEW")  # a Shopify shop never goes to another mall
    run = pilot.start(["201"], route="NEW", products_per_shop=1)
    while pilot.tick():
        pass
    shop = pilot.summary(run["run_id"])["shops"][0]
    assert (shop["status"], shop["message"]) == (DONE, "보냈습니다.") and shop["status"] != UPLOAD_NEEDED
    assert [item["asin"] for item in sent] == ["B000000001"]  # dollars are never mixed in
    assert sent[0]["selling_price"] == compute_price(10000, get_policy(currency="KRW", db=db), "KRW")
    assert list_malls(db)[-1]["products"] == 1


@pytest.mark.parametrize("cost", [990, 10000, 29900, 1_250_000])
@pytest.mark.parametrize("ending", [900, 500, 0])
def test_won_prices_keep_margin_and_look_like_won_prices(cost, ending):
    policy = validate_policy({"currency": "KRW", "ending": ending})
    price = compute_price(cost, policy, "KRW")
    assert price % 1000 == ending
    profit = estimate_profit(cost, price, policy)
    assert profit >= 3000 - 0.01 and profit >= price * 0.2 - 0.01


def test_won_and_dollar_rules_stay_apart(db):
    save_policy({"currency": "KRW"}, db=db)
    assert get_policy("s", db=db) is None  # Shopify still asks for its own rule
    save_policy({"margin_percent": 30}, db=db)
    won, dollar = get_policy("s", currency="KRW", db=db), get_policy("s", db=db)
    assert won["margin_percent"] == 20 and dollar["margin_percent"] == 30
    assert compute_price(10, won, "USD") is None and compute_price(10000, dollar, "KRW") is None
    assert resolve_price({"shopify_selling_price": 77}, 10000, won, "KRW") > 10000
    with pytest.raises(ValueError):
        validate_policy({"currency": "EUR"})


def test_rules_saved_before_won_prices_still_load(db):
    save_policy({"margin_percent": 25}, db=db)
    with connect(db) as con:
        old = json.loads(con.execute("SELECT policy_json FROM store_pricing_policies").fetchone()[0])
        old.pop("currency")
        con.execute("UPDATE store_pricing_policies SET policy_json=?", (json.dumps(old),))
    assert get_policy("s", db=db)["margin_percent"] == 25
