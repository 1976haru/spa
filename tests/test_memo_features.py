"""Settlement, tax, collecting, pictures, Qoo10, boost, Printful, promotion and buyers."""
import io
import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")
from PIL import Image

from shopsource.db import connect
from shopsource.pricing import channel_scope, save_policy
from shopsource.trade import abroad, collect, customers, ledger, orderdesk, picture, printful, promo, store


@pytest.fixture
def db():
    root = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    root.mkdir(parents=True)
    store.install(root / "t.sqlite3")
    return root / "t.sqlite3"


def basket(db, **extra):
    return store.save_goods({"name": "접이식 바구니", "cost": 5000, "ship_cost": 3000, "stock": 50, "description": "가벼운 바구니\n■ 특징\n- 접으면 얇습니다",
                             "images": ["https://img.test/1.jpg"], "extra": {"origin": "국내산", "name_en": "Foldable basket", "name_ja": "折りたたみバスケット", "weight_kg": .5, **extra}}, db=db)


def order(number, **values):
    return {"line_id": f"L{number}", "order_no": str(number), "product_name": "바구니 2개 세트", "quantity": 1, "amount": 20000, "status": store.NEW, "receiver": f"손님{number}", "phone": "010-1111-2222", "address": "서울", **values}


def test_match_is_remembered_and_counts_units(db):
    goods = basket(db)
    store.save_orders("smartstore", [order(1), order(2)], db)
    first = store.list_orders(db=db)[0]
    assert store.assign_goods(first["order_id"], goods, db, units=2) == 2
    store.save_orders("smartstore", [order(3)], db)
    assert all(row["goods_id"] == goods and row["units"] == 2 for row in store.list_orders(db=db))
    assert store.get_goods(goods, db)["stock"] == 44
    assert len(orderdesk.find("open", words="손님3", db=db)) == 1
    assert "손님1" in orderdesk.slips(store.list_orders(db=db), {}, {})


def test_margin_settlement_and_vat(db):
    assert ledger.margin(10000, 4000, 1000, 10, vat=False)["left"] == 4000
    ledger.save_settlements("smartstore", ledger.read_settlements("주문번호,상품명,결제금액,수수료,정산금액,정산일\n9,바구니,20000,1000,19000,2026-12-20\n".encode("utf-8-sig"), "a.csv"), db)
    assert ledger.compare("smartstore", db)["strange"] == ["9"]
    ledger.add_spending("2026-12-01", "포장재", 11000, "TAX", True, db)
    assert ledger.vat(date(2026, 7, 1), date(2026, 12, 31), "GENERAL", db)["in"] == 1000


def test_foreign_goods_are_landed_and_saved(db):
    rows = collect.read_pasted("折叠篮 | 12.5 | https://detail.1688.com/a")
    rows, count = collect.apply_translation(rows, "1 | 접이식 바구니")
    sums = {"rate": 200, "local_ship": 0, "abroad_ship": 1000, "duty": 0, "vat": 10, "agent": 0}
    assert count == 1 and collect.landed(12.5, **sums)["total"] == 3850
    assert collect.keep_foreign(rows, "CNY", sums, db)["added"] == 1


def test_pictures(db):
    goods = store.get_goods(basket(db), db)
    data = picture.page(goods)
    assert Image.open(io.BytesIO(data)).width == picture.WIDTH and picture.pieces(data)
    for style in picture.LOGO_STYLES:
        assert Image.open(io.BytesIO(picture.logo_png("Tidy Nest", style, "#1f4e79"))).mode == "RGBA"
    assert "<script" not in picture.logo_svg("<script>", "word", "#1f4e79")


def test_japan_table_orders_and_boost(db):
    goods = basket(db)
    save_policy({"currency": "KRW"}, store_id=channel_scope("qoo10"), db=db)
    abroad.save_japan({"rate": 9, "shipping": 5000, "commission": 10, "payment": 0, "other": 2}, db)
    price = abroad.yen(store.get_goods(goods, db), db)
    assert price and price % 10 == 0
    assert abroad.japan_table([goods], db, db.parent)["count"] == 1
    assert abroad.foreign_orders([order(1, amount=1000)], "qoo10", "", db)[0]["amount"] == 9000
    now = datetime(2026, 12, 23, 10)
    assert abroad.boost_plan("SG", db, now)["ready"]
    abroad.boosted("SG", [goods], db, now)
    assert not abroad.boost_plan("SG", db, now + timedelta(hours=3))["ready"]
    assert abroad.boost_due(db, now + timedelta(hours=5))


def test_printful(db):
    answer = {"code": 200, "result": [{"id": 1, "title": "White Mug", "type_name": "Mug", "variant_count": 1, "is_discontinued": False}]}
    rows = printful.catalog(db, lambda *_: (200, json.dumps(answer).encode()))
    assert len(printful.choose(rows, "Mug")) == 1
    assert printful.left({"low": 5, "high": 7}, 20, 5)["worst"] == 7.12


def test_promotion(db):
    goods = store.get_goods(basket(db), db)
    for mall in ("smartstore", "shopify", "qoo10"):
        assert 1 <= len(promo.hashtags(goods, mall)) <= 5
        assert len(promo.calendar([goods], mall, date(2026, 12, 23))) == 14
        assert len(promo.seo(goods, mall, "Tidy")["title"]) <= 60
        for kind in promo.MAILS:
            assert promo.mail(kind, mall, "Tidy", goods)["text"]
    assert promo.mail("cart", "smartstore", "", goods)["subject"].startswith("(광고)")
    assert "00:00:02,500" in promo.srt(promo.script(goods, "smartstore"))
    assert promo.link("shop.test/a?x=1", "reels", "12 23") == "https://shop.test/a?x=1&utm_source=reels&utm_medium=social&utm_campaign=12-23"


def test_questions_and_buyers(db):
    basket(db)
    store.save_orders("smartstore", [order(1), order(2, receiver="손님1")], db)
    row = store.list_orders(db=db)[0]
    customers.add_question("언제 오나요?", row["order_id"], db=db)
    asked = customers.questions(db=db)[0]
    assert asked["topic"] == "track" and "손님" in asked["draft"]
    customers.close_question(asked["question_id"], "답", db)
    assert customers.waiting(db) == 0 and customers.review_list(db) == []


def test_profit_abroad_counts_the_fare_once_per_parcel(db):
    basket(db)
    abroad.save_japan({"rate": 10, "shipping": 5000, "commission": 10, "payment": 0, "other": 0}, db)
    day = date.today()
    store.save_orders("qoo10", abroad.foreign_orders([order(1, amount=2000), {**order(1, amount=2000), "line_id": "L1b"}], "qoo10", "", db), db)
    with connect(db) as con:
        con.execute("UPDATE trade_orders SET status='SHIPPED'")
    assert ledger.report(day - timedelta(days=2), day + timedelta(days=2), db)["total"]["spent"] == 5000
