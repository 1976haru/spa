from __future__ import annotations

import hashlib
import hmac
import io
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("openpyxl")
bcrypt = pytest.importorskip("bcrypt")

from openpyxl import load_workbook  # noqa: E402

from shopsource.pricing import channel_scope, save_policy  # noqa: E402
from shopsource.trade import groupbuy, sheets, shopee, store  # noqa: E402
from shopsource.trade.coupang import Coupang  # noqa: E402
from shopsource.trade.http import MallError, NeedsInput  # noqa: E402
from shopsource.trade.rules import STOP, blocked, claim_findings, goods_findings  # noqa: E402
from shopsource.trade.service import Trade  # noqa: E402
from shopsource.trade.smartstore import SmartStore  # noqa: E402

NOW = datetime(2026, 12, 22, 3, 0, tzinfo=timezone.utc).timestamp()


@pytest.fixture
def db():
    root = Path.cwd() / "exports" / ".test_scratch" / uuid.uuid4().hex
    root.mkdir(parents=True)
    path = root / "trade.sqlite3"
    store.install(path)
    for channel in ("coupang", "smartstore", "shopee"):
        save_policy({"currency": "KRW"}, store_id=channel_scope(channel), db=path)
    return path


def tangerine(db, **values):
    return store.save_goods({"name": "제주 감귤 5kg", "kind": store.FARM, "supplier": "제주농장", "cost": 15000, "ship_cost": 3000, "stock": 10,
                             "images": ["https://img.test/1.jpg"], "extra": {"origin": "국내산 제주", "maker": "제주농장", "capacity": "5kg",
                             "expiry": "받은 뒤 7일", "storage": "서늘한 곳", "smartstore_category": "50002194"}, **values}, db=db)


class FakeMall:
    """Stands in for a connector so the shared flow can be followed step by step."""
    batch, label = 50, "가짜몰"

    def __init__(self):
        self.lines, self.sent, self.stock, self.fail = {}, [], [], None
        self.created = 0

    def order(self, number, **values):
        self.lines[f"L{number}"] = {"line_id": f"L{number}", "order_no": str(number), "seller_code": "SSG1", "product_name": "감귤", "quantity": 1,
                                    "amount": 30000, "status": store.NEW, "receiver": f"손님{number}", "phone": "010-1111-2222", "address": "서울 1", **values}

    def create(self, goods, price):
        self.created += 1
        if self.fail:
            raise self.fail
        return {"remote_id": "77", "item_id": "88", "status": store.WAITING, "message": "올림"}

    def collect(self, cursor):
        return list(self.lines.values()), "2026-12-22"

    def refresh(self, orders):
        return [self.lines[order["line_id"]] for order in orders if order["line_id"] in self.lines]

    def confirm(self, orders):
        for order in orders:
            self.lines[order["line_id"]]["status"] = store.CONFIRMED
        return {order["line_id"]: "" for order in orders}

    def ship(self, orders):
        self.sent += [(order["line_id"], order["courier"], order["invoice"]) for order in orders]
        return {order["line_id"]: "" for order in orders}

    def set_stock(self, listing, quantity):
        self.stock.append(quantity)


def shop(db, mall):
    return Trade(db, client_factory=lambda keys, settings: mall, keys=lambda channel: {"access": "a", "secret": "b"}, export_root=db.parent / "orders")


def test_one_order_travels_from_the_mall_to_the_supplier_and_back(db):
    goods_id, mall = tangerine(db), FakeMall()
    trade = shop(db, mall)
    trade.send(goods_id, "smartstore")
    mall.order(1, quantity=2)
    mall.order(2)
    trade.sync("smartstore")
    trade.sync("smartstore")  # reading twice changes nothing
    assert store.get_goods(goods_id, db)["stock"] == 7 and mall.stock == [7]
    assert trade.confirm([order["order_id"] for order in store.list_orders(db=db)])["done"] == 2
    result = trade.supplier_sheets()
    assert result["orders"] == 2 and len(result["files"]) == 1
    book = load_workbook(result["files"][0])
    keys = [row[0].value for row in book.active.iter_rows(min_row=2)]
    for row in book.active.iter_rows(min_row=2):
        row[10].value, row[11].value = "CJ대한통운", "1234-5678-9012"
    buffer = io.BytesIO()
    book.save(buffer)
    assert keys == ["A1", "A2"] and trade.read_invoice_file(buffer.getvalue(), "a.xlsx")["done"] == 2
    mall.lines["L2"]["status"] = store.CANCELLED  # cancelled at the last moment
    sent = trade.ship()
    assert mall.sent == [("L1", "CJGLS", "123456789012")] and sent["done"] == 1 and len(sent["problems"]) == 1
    states = {order["line_id"]: order for order in store.list_orders(tuple(store.STATUS_KO), db=db)}
    assert states["L1"]["status"] == store.SHIPPED and states["L2"]["status"] == store.CANCELLED
    assert "보내지 말라고" in states["L2"]["alert"] and store.get_goods(goods_id, db)["stock"] == 8


def test_a_changed_address_stops_the_invoice_until_seen(db):
    tangerine(db)
    mall = FakeMall()
    trade = shop(db, mall)
    mall.order(1)
    trade.collect("smartstore")
    trade.confirm([1])
    trade.supplier_sheets()
    store.set_invoice(1, "한진택배", "1234567890", db)
    mall.lines["L1"]["address"] = "부산 9"
    assert trade.ship()["done"] == 0 and mall.sent == []
    store.clear_alert(1, db)
    assert trade.ship()["done"] == 1


def test_a_product_is_never_created_twice(db):
    goods_id, mall = tangerine(db), FakeMall()
    trade = shop(db, mall)
    mall.fail = MallError("끊김", unsure=True)
    for _ in range(2):
        with pytest.raises(MallError):
            trade.send(goods_id, "coupang")
    assert mall.created == 1  # nobody knows whether the first try arrived
    store.forget_listing(goods_id, "coupang", db)
    mall.fail = MallError("이름이 너무 깁니다")
    with pytest.raises(MallError):
        trade.send(goods_id, "coupang")
    mall.fail = None
    trade.send(goods_id, "coupang")
    with pytest.raises(MallError):
        trade.send(goods_id, "coupang")
    assert mall.created == 3


def test_background_round_stops_knocking_after_a_refusal(db):
    class Refusing(FakeMall):
        calls = 0

        def collect(self, cursor):
            Refusing.calls += 1
            raise MallError("막힘", status=403)

    trade = shop(db, Refusing())
    trade.save_settings("coupang", {"connected": True})
    trade.auto_round()
    assert Refusing.calls == 0  # off until the operator switches it on
    trade.save_settings("seller", {"auto": True})
    trade.auto_round()
    trade.auto_round()
    assert Refusing.calls == 1 and trade.state("coupang")["stopped"] == "막힘"


def test_editing_a_product_never_overwrites_a_moving_stock_count(db):
    goods_id = tangerine(db, stock=1)
    store.save_orders("shopee", [{"line_id": "x", "goods_id": goods_id, "quantity": 3, "status": store.NEW}], db)
    store.save_goods({"name": "새 이름"}, goods_id, db)
    assert store.get_goods(goods_id, db)["stock"] == -2
    store.save_goods({"stock": 5}, goods_id, db)
    assert store.get_goods(goods_id, db)["stock"] == 5


def test_files_are_read_the_way_people_write_them(db):
    text = "공급처 목록\n상품명,공급가 (원),배송비,재고,공급처,상품코드,판매가\n감귤,\"15,000원\",3000,7,농장,A1,99999\n,,,,,,\n"
    rows = sheets.read_goods(text.encode("cp949"), "a.csv")
    assert store.import_goods(rows, store.FARM, db)["added"] == 1
    goods = store.list_goods(db=db)[0]
    assert (goods["cost"], goods["stock"], goods["price"]) == (15000, 7, None)
    store.save_goods({"name": "내가 고친 이름"}, goods["goods_id"], db)
    assert store.import_goods([{**rows[0], "stock": "9"}], db=db)["updated"] == 1
    assert (store.list_goods(db=db)[0]["name"], store.list_goods(db=db)[0]["stock"]) == ("내가 고친 이름", 9)

    orders = sheets.read_orders("주문번호,상품명,수량,수취인명,수취인주소\n1,감귤,2,=HYPERLINK(1),서울\n1,사과,1,김,서울\n".encode(), "o.csv")
    assert store.save_orders("shopee", orders, db)["new"] == 2
    first = store.list_orders(db=db)[0]
    store.set_status([first["order_id"]], store.CANCELLED, db)
    assert store.save_orders("shopee", orders, db)["new"] == 0
    assert len(store.list_orders(db=db)) == 1  # the old file does not bring the cancelled order back
    path = sheets.supplier_sheet(db.parent / "s.xlsx", [first], "농장")
    assert load_workbook(path).active["B2"].data_type == "s"
    with pytest.raises(ValueError):
        sheets.read_goods(b"\x00\x01", "a.xlsx")


# ---- rules -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,level", [("당뇨에 효과가 좋아요", STOP), ("암 예방", STOP), ("관절염을 낫게", STOP), ("달콤하고 아삭한 사과", None),
                                        ("부작용이 없습니다", "WARN"), ("암소 한우 등심", None)])
def test_food_claims(text, level):
    found = claim_findings(text)
    assert (found[0].level if found else None) == level


def test_health_food_needs_a_licence(db):
    goods = store.get_goods(tangerine(db, name="홍삼정", kind=store.HEALTH), db)
    goods["extra"] |= {"ingredients": "홍삼", "food_kind": "FUNCTIONAL", "report_no": "1"}
    assert "판매업 신고번호" in blocked(goods_findings(goods, "coupang", {}, db))
    assert blocked(goods_findings(goods, "coupang", {"health_no": "1"}, db)) == ""
    goods["extra"]["food_kind"] = "PLAIN"
    goods["description"] = "건강기능식품입니다"
    assert "일반 식품" in blocked(goods_findings(goods, "coupang", {}, db))


# ---- Coupang ----------------------------------------------------------------------------------------------

class Wire:
    """Answers requests from a list of (method, path part, reply) and remembers what was asked."""

    def __init__(self, *routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        for wanted, part, reply in self.routes:
            if wanted == method and part in url:
                reply = reply(url, body) if callable(reply) else reply
                status, data = reply if isinstance(reply, tuple) else (200, reply)
                return status, data if isinstance(data, bytes) else json.dumps(data).encode()
        raise AssertionError(f"unexpected {method} {url}")


COUPANG = {"vendor_id": "A0001", "vendor_user_id": "wing", "phone": "02-1", "outbound": "7", "return_fee": 3000,
           "return": {"code": "9", "name": "반품지", "phone": "02-1", "zip": "1", "address": "서울", "detail": ""}}
KEYS = {"access": "AK", "secret": "SK"}
META = {"data": {"attributes": [{"attributeTypeName": "수량", "required": "MANDATORY", "groupNumber": "NONE", "usableUnits": ["개"]},
                                {"attributeTypeName": "총 중량", "required": "MANDATORY", "groupNumber": "1", "usableUnits": ["g", "kg"]},
                                {"attributeTypeName": "총 용량", "required": "MANDATORY", "groupNumber": "1", "usableUnits": ["ml"]}],
                 "noticeCategories": [{"noticeCategoryName": "농수축산물", "noticeCategoryDetailNames": [
                     {"noticeCategoryDetailName": "원산지"}, {"noticeCategoryDetailName": "기타"}]}]}}


def coupang(*routes):
    wire = Wire(*routes)
    return Coupang(KEYS, COUPANG, wire, lambda: NOW), wire


def test_coupang_signature_covers_method_path_and_query():
    client, wire = coupang(("GET", "/ordersheets", {"code": 200, "data": []}))
    client.collect(None)
    method, url, headers, _body = wire.calls[0]
    parts = urlsplit(url)
    expected = hmac.new(b"SK", f"261222T030000Z{method}{parts.path}{parts.query}".encode(), hashlib.sha256).hexdigest()
    assert headers["Authorization"].endswith(f"signed-date=261222T030000Z, signature={expected}")
    assert "SK" not in url and parse_qs(parts.query)["createdAtTo"] == ["2026-12-22+09:00"]


def test_coupang_product_is_only_a_draft(db):
    goods = store.get_goods(tangerine(db), db)
    client, wire = coupang(("POST", "/predict", {"data": {"autoCategorizationPredictionResultType": "SUCCESS", "predictedCategoryId": "5"}}),
                           ("GET", "/category-related-metas/", META), ("POST", "/seller-products", {"code": "SUCCESS", "data": 123}))
    assert client.create(goods, 30000)["remote_id"] == "123"
    body = json.loads(wire.calls[-1][3])
    item = body["items"][0]
    assert body["requested"] is False and item["salePrice"] == 30000 and item["externalVendorSku"] == f"SSG{goods['goods_id']}"
    assert [row["attributeValueName"] for row in item["attributes"]] == ["1개", "5kg"]
    assert item["notices"][0]["content"] == "국내산 제주"
    goods["extra"]["capacity"] = "한 상자"
    with pytest.raises(NeedsInput) as needs:
        client.create(goods, 30000)
    assert needs.value.fields[0]["name"] == "총 중량"


def test_coupang_orders_split_cancelled_and_waiting_lines():
    box = lambda number, **item: {"shipmentBoxId": number, "orderId": 1, "status": "ACCEPT", "receiver": {"name": "김", "addr1": "서울", "safeNumber": "0"},
                                  "orderItems": [{"vendorItemId": 3, "shippingCount": 2, "cancelCount": 0, "holdCountForCancel": 0,
                                                  "externalVendorSkuCode": "SSG1", "orderPrice": 1000, **item}]}
    boxes = [box(1), box(2, holdCountForCancel=2), box(3, cancelCount=2), box(4, cancelCount=1)]
    client, _wire = coupang(("GET", "status=ACCEPT", {"data": boxes}), ("GET", "status=INSTRUCT", {"data": []}))
    lines, _cursor = client.collect(None)
    assert [(line["status"], line["quantity"]) for line in lines] == [(store.NEW, 2), (store.HOLD, 2), (store.CANCELLED, 1), (store.NEW, 1)]


def test_coupang_reports_each_failed_box():
    client, _wire = coupang(("PATCH", "/acknowledgement", {"data": {"responseList": [
        {"shipmentBoxId": 1, "succeed": True}, {"shipmentBoxId": 2, "succeed": False, "resultMessage": "취소됨"}]}}))
    assert client.confirm([{"line_id": "a", "shipment_id": "1"}, {"line_id": "b", "shipment_id": "2"}]) == {"a": "", "b": "취소됨"}


# ---- SmartStore ---------------------------------------------------------------------------------------------

def smartstore(*routes):
    SmartStore._tokens.clear()
    wire = Wire(("POST", "/oauth2/token", {"access_token": "T", "expires_in": 10800}), *routes)
    keys = {"access": "app", "secret": bcrypt.gensalt(4, b"2a").decode()}
    return SmartStore(keys, {"phone": "02-1"}, wire, lambda: NOW, lambda seconds: None), wire


def picture() -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, "PNG")
    return buffer.getvalue()


def test_naver_token_request_has_exactly_the_published_format():
    client, wire = smartstore()
    client.check()
    method, url, headers, body = wire.calls[0]
    fields = parse_qs(body.decode())
    assert method == "POST" and "?" not in url and headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert set(fields) == {"client_id", "timestamp", "grant_type", "client_secret_sign", "type"} and fields["type"] == ["SELF"]


def test_naver_product_is_hidden_from_customers(db):
    goods = store.get_goods(tangerine(db), db)
    goods["extra"]["fresh"] = True
    client, wire = smartstore(("GET", "img.test", picture()), ("POST", "/product-images/upload", {"images": [{"url": "https://n/1"}]}),
                              ("POST", "/v2/products", {"originProductNo": 5, "smartstoreChannelProductNo": 6}))
    made = client.create(goods, 30000)
    body = json.loads(wire.calls[-1][3])
    assert made["remote_id"] == "5" and body["smartstoreChannelProduct"]["channelProductDisplayStatusType"] == "SUSPENSION"
    product = body["originProduct"]
    assert product["images"]["representativeImage"]["url"] == "https://n/1" and product["stockQuantity"] == 10
    assert product["detailAttribute"]["productInfoProvidedNotice"]["productInfoProvidedNoticeType"] == "FOOD"
    assert b'name="imageFiles"' in wire.calls[-2][3]


def test_naver_orders_are_read_in_touching_day_windows():
    def changed(url, _body):
        query = parse_qs(urlsplit(url).query)
        windows.append((query["lastChangedFrom"][0], query["lastChangedTo"][0]))
        if "moreSequence" in query:
            return {"data": {"lastChangeStatuses": [{"productOrderId": "2"}]}}
        more = {"more": {"moreFrom": query["lastChangedFrom"][0], "moreSequence": "9"}} if len(windows) == 1 else {}
        return {"data": {"lastChangeStatuses": [{"productOrderId": "1"}], **more}}

    windows = []
    detail = lambda number, **item: {"order": {"orderId": "o"}, "productOrder": {"productOrderId": number, "productOrderStatus": "PAYED", "quantity": 3,
                                     "shippingAddress": {"baseAddress": "서울", "name": "김"}, **item}}
    client, wire = smartstore(("GET", "/last-changed-statuses", changed), ("POST", "/query", {"data": [
        detail("1", remainQuantity=2, placeOrderStatus="NOT_YET"), detail("2", claimStatus="CANCEL_REQUEST"), detail("3", shippingAddress=None),
        detail("4", productOrderStatus="PAYMENT_WAITING")]}))
    lines, cursor = client.collect((datetime.fromtimestamp(NOW, timezone.utc) - timedelta(hours=30)).isoformat())
    assert windows[0] == windows[1] and windows[1][1] == windows[2][0] and len(windows) == 3
    assert json.loads(wire.calls[-1][3])["productOrderIds"] == ["1", "2"]
    assert [(line["status"], line["quantity"]) for line in lines] == [(store.NEW, 2), (store.HOLD, 3), (store.HOLD, 3)]
    assert datetime.fromisoformat(cursor).timestamp() == NOW - 5


def test_naver_silence_about_an_order_is_not_success():
    client, _wire = smartstore(("POST", "/confirm", {"data": {"successProductOrderInfos": [{"productOrderId": "1"}],
                                                             "failProductOrderInfos": [{"productOrderId": "2", "message": "안 됨"}]}}))
    result = client.confirm([{"line_id": "1"}, {"line_id": "2"}, {"line_id": "3"}])
    assert result["1"] == "" and result["2"] == "안 됨" and result["3"]


def test_only_a_lost_product_creation_is_called_unsure():
    client, _wire = smartstore(("PATCH", "/multi-update", (500, {"message": "x"})), ("POST", "/v2/products", (500, {"message": "x"})))
    with pytest.raises(MallError) as stock:
        client.set_stock({"remote_id": "1"}, 3)
    with pytest.raises(MallError) as product:
        client._call("POST", "/v2/products", body={}, creates=True)
    assert stock.value.unsure is False and product.value.unsure is True


# ---- group purchases -------------------------------------------------------------------------------------------

def gather(db, goal=3, **values):
    goods_id = tangerine(db)
    return goods_id, groupbuy.create({"goods_id": goods_id, "price": 29800, "goal": goal, "deadline": (date.today() + timedelta(days=3)).isoformat(), **values}, db)


def test_people_are_read_from_pasted_messages():
    rows = groupbuy.parse_people("홍길동 010-1234-5678 서울시 중구 세종대로 1, 101호 2개\n김철수 / 01098765432 / (06236) 서울 강남구 테헤란로 5\n\n"
                                 "이름: 이영희\n연락처: 010 2222 3333\n주소: 부산 해운대구 1\n수량: 3\n입금자명: 이아빠\n\n그냥 문의드려요")
    assert [(row["receiver"], row["phone"], row["quantity"]) for row in rows[:3]] == [
        ("홍길동", "010-1234-5678", 2), ("김철수", "010-9876-5432", 1), ("이영희", "010-2222-3333", 3)]
    assert "세종대로 1" in rows[0]["address"] and "101호" in rows[0]["address"]
    assert rows[1]["zipcode"] == "06236" and rows[2]["buyer"] == "이아빠" and rows[3]["problem"]


def test_group_purchase_reaches_its_goal(db):
    goods_id, group_id = gather(db, partner="모임장", partner_percent=10)
    people = groupbuy.parse_people("홍길동 010-1234-5678 서울 1 2개\n김철수 010-1111-2222 서울 2 1개\n박민수 010-1111-3333 서울 3 1개")
    assert groupbuy.add_people(group_id, people, db) == {"added": 3, "repeated": 0}
    assert groupbuy.add_people(group_id, people, db)["repeated"] == 3
    found = groupbuy.match_payments(group_id, "12/22 홍길동 59,600\n12/22 김철수 29,800\n12/22 모르는이 29,800\n안녕하세요", db)
    assert [row["name"] for row in found["matched"]] == ["홍길동", "김철수"] and len(found["unclear"]) == 1
    groupbuy.mark_paid([row["order_id"] for row in found["matched"]], db)
    assert store.list_orders(db=db) == []  # nothing goes to the supplier while people are still gathering
    assert groupbuy.close(group_id, db)["success"] is True
    assert len(store.list_orders((store.NEW,), db=db)) == 2 and store.get_goods(goods_id, db)["stock"] == 7
    money = groupbuy.settlement(group_id, db)
    assert money["profit"] == 89400 - 45000 - 6000 - 8940
    with pytest.raises(ValueError):
        groupbuy.close(group_id, db)


def test_group_purchase_that_misses_its_goal_lists_refunds(db):
    goods_id, group_id = gather(db, goal=50)
    groupbuy.add_people(group_id, groupbuy.parse_people("홍길동 010-1234-5678 서울 1 2개"), db)
    groupbuy.mark_paid([1], db)
    assert groupbuy.close(group_id, db)["refunds"] == 1 and store.get_goods(goods_id, db)["stock"] == 10
    groupbuy.refunded(1, db)
    assert groupbuy.list_groups(db=db)[0]["refunds"] == 0
    assert "목표 수량이 안 모이면" in groupbuy.notice(group_id, db)


# ---- Shopee ------------------------------------------------------------------------------------------------------

def test_shopee_prices_cover_fees_and_profit(db):
    goods_id = tangerine(db)
    store.save_goods({"extra": {"name_en": "Jeju Tangerine", "weight_kg": 5.5}}, goods_id, db)
    with pytest.raises(ValueError):
        shopee.upload_table([goods_id], ["SG"], db, db.parent)
    rates = {row[1]: 0.001 for row in shopee.COUNTRIES.values()}
    shopee.fetch_rates(db, Wire(("GET", "open.er-api.com", {"result": "success", "rates": rates, "time_last_update_utc": "Tue, 22 Dec 2026 00"})))
    current = shopee.country_settings(db)
    shopee.save_countries({code: {**row, "shipping": 9000} for code, row in current.items()}, db)
    price = shopee.prices(store.get_goods(goods_id, db), db)["SG"]
    sales = price * 1000
    policy_cost = 15000 + 3000 + 9000
    assert sales * (1 - 0.2415) - policy_cost >= 3000  # fees alone leave at least the minimum profit
    result = shopee.upload_table([goods_id], ["SG", "TW"], db, db.parent)
    assert result["count"] == 1 and load_workbook(result["file"]).active["F2"].value == price
