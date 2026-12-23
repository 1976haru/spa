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
from shopsource.design_presets import contrast_ratio
from shopsource.db import connect, init_db, upsert_store
from shopsource.niche_templates import build_profile
from shopsource.pricing import channel_scope, compute_price, cost_breakdown, estimate_profit, get_policy, resolve_price, save_policy, validate_policy
from shopsource.ui.hub import next_step


@pytest.fixture
def db(monkeypatch):
    root = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    root.mkdir(parents=True)
    monkeypatch.setattr("shopsource.brand_automation.EXPORT_DIR", root / "exports")
    path = root / "channels.sqlite3"
    init_db(path)
    return path


def test_amazon_goods_only_go_to_shopify_while_every_mall_has_a_desk():
    assert set(ROUTES) == {"SPARK", "SHOPIFY_DRAFT"}
    assert all(channel.ready for channel in CHANNELS.values())
    assert {key: channel.desk for key, channel in CHANNELS.items() if channel.desk} == {
        "shopee": "SHEET", "qoo10": "SHEET", "coupang": "API", "smartstore": "API", "ai_group": "BROKER", "health": "CONSIGN", "beauty": "CONSIGN", "farm": "CONSIGN", "danggeun": "GROUP"}
    assert find_route("SPARK")[1].live is False and find_route("SHOPIFY_DRAFT")[1].live is True
    with pytest.raises(ValueError):
        find_route("smartstore")


STREET = ["쇼피파이", "쇼피", "큐텐 재팬", "쿠팡", "스마트스토어", "AI 공동구매", "건강식품", "화장품", "농수산물"]


def test_every_mall_stands_on_the_street_from_the_start(db):
    malls = list_malls(db)
    assert [mall["label"] for mall in malls] == STREET
    assert all(len(mall["stages"]) == 4 for mall in malls) and len({mall["color"] for mall in malls}) == 9
    assert all(contrast_ratio(mall["color"], "#FFFFFF") >= 4.5 for mall in malls)


def test_malls_can_be_added_named_and_removed(db):
    assert set(addable_malls(db)) == {"danggeun"}
    assert add_mall("danggeun", db=db)["desk"] == "GROUP"
    mine = add_mall(name=" 새로운   강의몰/1 ", db=db)
    assert mine["label"] == "새로운 강의몰/1" and mine["key"].replace("_", "").isalnum()
    for bad in ({"key": "coupang"}, {"key": "nope"}, {"name": "새로운 강의몰/1"}, {"name": "쇼피파이"}, {"name": " "}):
        with pytest.raises(ValueError):
            add_mall(**bad, db=db)
    remove_mall("danggeun", db=db)
    assert [mall["label"] for mall in list_malls(db)] == STREET + ["새로운 강의몰/1"]
    with pytest.raises(ValueError):
        remove_mall("coupang", db=db)


def test_one_mall_can_have_its_own_price_rule(db):
    save_policy({"currency": "KRW"}, db=db)
    save_policy({"currency": "KRW", "platform_fee_percent": 12}, store_id=channel_scope("coupang"), db=db)
    fee = lambda channel: get_policy("s", currency="KRW", channel=channel, db=db)["platform_fee_percent"]
    assert fee("coupang") == 12 and fee("smartstore") == 8


def test_money_parts_add_up_to_the_price():
    policy = validate_policy({"currency": "KRW", "extra_cost": 2500})
    price = compute_price(10000, policy, "KRW")
    parts = cost_breakdown(10000, price, policy)
    assert sum(parts.values()) == pytest.approx(price) and parts["profit"] == pytest.approx(estimate_profit(10000, price, policy))


def test_the_banner_shows_the_most_urgent_thing():
    ready = {"price": True, "chrome": True}
    run = lambda status="RUNNING", **counts: {"status": status, "counts": counts, "total": 3, "remaining": 2,
                                             "extension_needed": False, "estimated_minutes": 90}
    path = lambda *args: next_step(*args).path
    assert path(None, {"price": False, "chrome": False}, 0) == "/design" and path(None, {"price": False, "chrome": False}, 1) == "/setup"
    assert path(None, ready, 0) == "/design"
    assert path(None, ready, 3) == "/mall/shopify"
    assert path(None, {"price": True, "chrome": False}, 3) == "/spark" and path(None, {"price": True, "chrome": False, "collected": True}, 3) == "/mall/shopify"
    assert "사람인지" in next_step(run(NEEDS_USER=1, UPLOAD_NEEDED=1), ready, 3).title
    assert path(run("FINISHED", UPLOAD_NEEDED=2), ready, 3) == "/spark"
    assert path(None, ready, 3, {"alerts": 1, "orders": {}}) == "/orders"
    assert "2건" in next_step(None, ready, 3, {"alerts": 0, "orders": {"coupang": {"NEW": 2}}}).title
    assert "1개를 끝냈습니다" in next_step(run(COLLECTING=1), ready, 3).title


def test_a_new_mall_plugs_in_without_touching_the_engine(db, monkeypatch):
    sent = []

    def deliver(context, store_id, products, options):
        assert context.db == db
        sent.extend(products)
        return Delivery(products, "NEW_1", "보냈습니다.")

    monkeypatch.setitem(channels.CHANNELS, "newmall", Channel("newmall", "새 몰", "KRW", "", routes=(Route("NEW", "새 몰", deliver),)))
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
    assert next(mall for mall in list_malls(db) if mall["key"] == "newmall")["products"] == 1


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
