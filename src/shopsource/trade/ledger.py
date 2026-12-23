"""Where the money went: what is left, what the mall paid, and a first estimate of the VAT.

Every tax figure is an estimate for planning, not a return.  Who counts as a zero-rated seller,
which day's exchange rate applies and which papers are needed must be checked with 홈택스 or a tax
adviser; the screens say so.  Percentages that are only guesses are marked as guesses.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

from ..db import connect, utc_now
from ..paths import EXPORT_DIR
from ..pricing import channel_scope, get_policy
from . import orderdesk, shopee, store
from .guides import FEE_GUESS
from .sheets import read_rows, write_xlsx

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_settlements (
    channel TEXT NOT NULL,
    order_no TEXT NOT NULL,
    part INTEGER NOT NULL DEFAULT 1,
    product_name TEXT NOT NULL DEFAULT '',
    sale REAL NOT NULL DEFAULT 0,
    fee REAL NOT NULL DEFAULT 0,
    paid REAL NOT NULL DEFAULT 0,
    paid_on TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(channel,order_no,part)
);
CREATE TABLE IF NOT EXISTS trade_spending (
    spend_id INTEGER PRIMARY KEY AUTOINCREMENT,
    spent_on TEXT NOT NULL,
    what TEXT NOT NULL,
    amount INTEGER NOT NULL,
    proof TEXT NOT NULL,
    has_vat INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
"""
HEADINGS = {
    "order_no": ("상품주문번호", "주문번호", "주문상세번호", "orderid", "ordersn", "주문id"), "product_name": ("상품명", "노출상품명", "productname", "품명"),
    "sale": ("판매금액", "판매액", "결제금액", "정산기준금액", "매출금액", "주문금액", "productprice", "saleamount"),
    "fee": ("수수료", "판매수수료", "수수료합계", "총수수료", "네이버페이주문관리수수료", "commissionfee", "판매이용수수료"),
    "paid": ("정산금액", "정산예정금액", "지급금액", "정산대상액", "최종지급액", "입금액", "정산액", "amountreleased", "totalreleasedamount", "payoutamount"),
    "paid_on": ("정산일", "정산완료일", "정산예정일", "지급일", "입금일", "releasedate", "payoutcompleteddate")}
PROOF = {"TAX": "세금계산서", "CARD": "사업자 카드", "CASH": "지출증빙 현금영수증", "NONE": "증빙 없음"}
KINDS = {"GENERAL": "일반과세자", "SIMPLE": "간이과세자"}
SIMPLE_RATE = 15                # our starting value for the retail added-value rate; shown as something to check
SIMPLE_FREE = 48_000_000        # a year's sales below this: a simple payer files but does not pay
OVERSEAS = orderdesk.ABROAD
SOURCES = (("영세율 서류 안내 (watax)", "https://watax.kr/vat/export-zero-rate-documents"), ("홈택스", "https://hometax.go.kr"))


def install(db=None) -> None:
    store.install(db)
    with connect(db) as con:
        con.executescript(SCHEMA)


def amount(text) -> float:
    """'-1,200원', '(1,200)' and '1200' as a number."""
    raw = str(text or "").strip()
    digits = re.sub(r"[^\d.]", "", raw)
    try:
        value = float(digits) if digits else 0.0
    except ValueError:
        raise ValueError(f"금액을 읽지 못했습니다: {raw[:20]}") from None
    return -value if raw.startswith(("-", "(", "△", "▲")) else value


# ---- one sale ----------------------------------------------------------------------------------------------------

def fee_percent(channel: str, db=None) -> tuple[float, bool]:
    """The mall's fee from the operator's price rule; True when it is only our guess."""
    policy = get_policy(channel_scope(channel), currency="KRW", channel=channel, db=db) if channel != "shopify" else None
    if policy:
        return policy["platform_fee_percent"] + policy["payment_fee_percent"], False
    return FEE_GUESS.get(channel, 10.0), True


def margin(price: float, cost: float, ship: float, fee: float, *, ads: float = 0, other: float = 0, vat: bool = True) -> dict:
    """What one sale leaves.  Prices, costs and fees are taken with VAT inside; a general payer passes on the difference."""
    if price <= 0 or min(cost, ship, fee, ads, other) < 0 or fee > 90:
        raise ValueError("판매가는 0보다 크게, 나머지는 0 이상으로 넣어 주세요. 수수료는 90%까지입니다.")
    fees = price * fee / 100
    before = price - cost - ship - fees - ads - other
    tax = (price - cost - ship - fees - ads) / 11 if vat else 0
    left = before - max(0, tax)
    return {"fee": round(fees), "vat": round(max(0, tax)), "left": round(left), "share": round(left / price * 100, 1), "times": round(price / cost, 2) if cost else None}


def lowest_price(cost: float, ship: float, fee: float, want: float, *, ads: float = 0, vat: bool = True) -> int:
    """The smallest price in steps of 100 won that leaves ``want`` percent."""
    for price in range(100, 5_000_100, 100):
        if margin(price, cost, ship, fee, ads=ads, vat=vat)["share"] >= want:
            return price
    raise ValueError("이 조건으로는 원하는 만큼 남길 수 없습니다. 남길 비율이나 수수료를 낮춰 보세요.")


# ---- sales of a period ----------------------------------------------------------------------------------------------

def _abroad_ship(row: dict, db=None) -> float:
    """What it costs to send one parcel abroad, from the values saved for that mall."""
    if row["channel"] == "qoo10":
        return float(store.cache_get("qoo10:japan", {}, db).get("shipping") or 0)
    if row["channel"] == "shopee":
        return float(next((country["shipping"] for country in shopee.country_settings(db).values() if country["label"] == row["shop"]), 0) or 0)
    return 0.0


def sales(start: date, end: date, db=None) -> list[dict]:
    """Sent orders with their cost and fee.  A settled order uses what the mall really paid."""
    install(db)
    paid = settled(db)
    rows, parcels = [], set()
    for row in orderdesk.sent_between(start, end, db):
        pieces = row["quantity"] * row["units"]
        cost = (row["cost"] or 0) * pieces + (row["ship_cost"] or 0)
        if (row["channel"], row["order_no"]) not in parcels:  # one parcel, one fare
            cost += _abroad_ship(row, db)
            parcels.add((row["channel"], row["order_no"]))
        percent, _guess = fee_percent(row["channel"], db)
        real = paid.get((row["channel"], row["order_no"]))
        shared = _share(row, real, db) if real and row["currency"] == "KRW" else None
        got = shared if shared is not None else row["amount"] * (1 - percent / 100)
        rows.append({**row, "pieces": pieces, "spent": cost, "got": round(got), "left": round(got - cost), "real": shared is not None, "unknown": row["goods_id"] is None or not row["amount"]})
    return rows


def _share(order: dict, real: dict, db) -> float | None:
    """One order number can hold several products; the payment is split by their price."""
    same = [row for row in store.list_orders((store.SHIPPED,), order["channel"], db=db) if row["order_no"] == order["order_no"]]
    total = sum(row["amount"] for row in same)
    return real["paid"] * order["amount"] / total if total else (real["paid"] if len(same) == 1 else None)


def report(start: date, end: date, db=None) -> dict:
    """Totals by mall and by product, and what they suggest."""
    rows = sales(start, end, db)

    def group(key, label):
        found: dict = {}
        for row in rows:
            item = found.setdefault(key(row), {"name": label(row), "orders": 0, "pieces": 0, "sale": 0, "got": 0, "spent": 0, "left": 0})
            item["orders"] += 1
            for field, value in (("pieces", row["pieces"]), ("sale", row["amount"]), ("got", row["got"]), ("spent", row["spent"]), ("left", row["left"])):
                item[field] += value
        return sorted(found.values(), key=lambda item: -item["left"])

    malls = group(lambda row: row["channel"], lambda row: row["channel"])
    goods = group(lambda row: row["goods_id"] or row["product_name"], lambda row: row["goods_name"] or row["product_name"])
    days: dict[str, int] = {}
    for row in rows:
        days[str(row["sent_on"])] = days.get(str(row["sent_on"]), 0) + row["amount"]
    lost = [order for order in store.list_orders((store.CANCELLED, store.REFUND), db=db) if start <= orderdesk.order_day(order) <= end]
    total = {field: sum(item[field] for item in malls) for field in ("orders", "pieces", "sale", "got", "spent", "left")}
    return {"rows": rows, "malls": malls, "goods": goods, "days": dict(sorted(days.items())), "total": total, "cancelled": len(lost), "unknown": sum(row["unknown"] for row in rows),
            "advice": _advice(goods, total, len(lost), rows)}


def _advice(goods: list[dict], total: dict, lost: int, rows: list[dict]) -> list[str]:
    if not rows:
        return []
    tips = []
    losing = [item for item in goods if item["left"] < 0 and item["spent"]]
    if losing:
        tips.append(f"‘{losing[-1]['name']}’은(는) 팔수록 손해입니다. 판매가를 올리거나 내리세요.")
    if goods[0]["left"] > 0 and total["left"] > 0:
        share = goods[0]["left"] / total["left"] * 100
        tips.append(f"가장 많이 남긴 상품은 ‘{goods[0]['name']}’입니다" + (f" (전체의 {share:.0f}%). 재고를 먼저 챙기고 묶음 구성을 하나 더 만들어 보세요." if len(goods) > 1 and share <= 100 else ". 재고를 먼저 챙기세요."))
    if lost and lost / (lost + len(rows)) >= .1:
        tips.append(f"열 건에 한 건 넘게 취소나 환불입니다 ({lost}건). 품절, 늦은 배송, 사진과 다른 점 가운데 무엇이 이유인지 적어 보세요.")
    if len(rows) < 20:
        tips.append("아직 주문이 적어 우연일 수 있습니다. 스무 건쯤 모인 뒤에 크게 바꾸세요.")
    return tips


# ---- what the mall paid ----------------------------------------------------------------------------------------------

def read_settlements(data: bytes, filename: str) -> list[dict]:
    rows, seen = [], {}
    for row in read_rows(data, filename, HEADINGS, ("order_no", "paid")):
        if not row["order_no"] or row["order_no"] in {"합계", "총계", "소계"}:
            continue
        seen[row["order_no"]] = seen.get(row["order_no"], 0) + 1
        rows.append({"order_no": row["order_no"], "part": seen[row["order_no"]], "product_name": row.get("product_name", ""), "sale": amount(row.get("sale")),
                     "fee": abs(amount(row.get("fee"))), "paid": amount(row["paid"]), "paid_on": row.get("paid_on", "")[:10]})
    return rows


def save_settlements(channel: str, rows: list[dict], db=None) -> int:
    """A newer file replaces what was known about the same orders, so reading one twice adds nothing."""
    install(db)
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        con.executemany("DELETE FROM trade_settlements WHERE channel=? AND order_no=?", [(channel, number) for number in {row["order_no"] for row in rows}])
        con.executemany("INSERT INTO trade_settlements(channel,order_no,part,product_name,sale,fee,paid,paid_on,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                        [(channel, row["order_no"], row["part"], row["product_name"], row["sale"], row["fee"], row["paid"], row["paid_on"], utc_now()) for row in rows])
    return len({row["order_no"] for row in rows})


def settled(db=None) -> dict[tuple[str, str], dict]:
    install(db)
    with connect(db) as con:
        rows = con.execute("SELECT channel,order_no,SUM(sale) AS sale,SUM(fee) AS fee,SUM(paid) AS paid,MAX(paid_on) AS paid_on FROM trade_settlements GROUP BY channel,order_no").fetchall()
    return {(row["channel"], row["order_no"]): dict(row) for row in rows}


def compare(channel: str, db=None) -> dict:
    """Orders the mall has not paid, paid less than expected, or paid without an order here."""
    files, mine = {number: row for (key, number), row in settled(db).items() if key == channel}, {}
    for row in store.list_orders((store.SHIPPED,), channel, db=db):
        item = mine.setdefault(row["order_no"], {"order_no": row["order_no"], "product": row["goods_name"] or row["product_name"], "sale": 0, "foreign": 0.0, "currency": row["currency"], "day": orderdesk.order_day(row)})
        item["sale"] += row["amount"]
        item["foreign"] += row["foreign_amount"]
    percent, guess = fee_percent(channel, db)
    unpaid, short, fine = [], [], 0
    for number, item in mine.items():
        real = files.get(number)
        value = item["sale"] if item["currency"] == "KRW" else item["foreign"]
        if real is None:
            unpaid.append({**item, "expected": round(value * (1 - percent / 100), 2)})
        elif value and real["paid"] < value * (1 - percent / 100) * .97:  # 3%: rounding and small extra fees
            short.append({**item, "expected": round(value * (1 - percent / 100), 2), "paid": real["paid"], "gap": round(value * (1 - percent / 100) - real["paid"], 2),
                          "percent": round((1 - real["paid"] / value) * 100, 1)})
        else:
            fine += 1
    sale, taken = sum(row["sale"] for row in files.values()), sum(row["fee"] for row in files.values())
    return {"unpaid": sorted(unpaid, key=lambda row: row["day"]), "short": sorted(short, key=lambda row: -row["gap"]), "fine": fine, "strange": sorted(set(files) - set(mine)), "paid": sum(row["paid"] for row in files.values()),
            "read": len(files), "percent": percent, "guess": guess, "real_percent": round(taken / sale * 100, 2) if sale and taken else None}


# ---- spending and VAT ----------------------------------------------------------------------------------------------------

def add_spending(spent_on: str, what: str, value, proof: str, has_vat: bool = True, db=None) -> int:
    install(db)
    try:
        date.fromisoformat(str(spent_on))
    except ValueError:
        raise ValueError("날짜를 골라 주세요.") from None
    number = store.won(value, "쓴 돈")
    if not str(what).strip() or not number or proof not in PROOF:
        raise ValueError("무엇에 얼마를 썼는지, 어떤 증빙이 있는지 넣어 주세요.")
    with connect(db) as con:
        return con.execute("INSERT INTO trade_spending(spent_on,what,amount,proof,has_vat,created_at) VALUES(?,?,?,?,?,?)",
                           (str(spent_on), str(what).strip()[:120], number, proof, int(has_vat), utc_now())).lastrowid


def drop_spending(spend_id: int, db=None) -> None:
    with connect(db) as con:
        con.execute("DELETE FROM trade_spending WHERE spend_id=?", (spend_id,))


def spending(start: date, end: date, db=None) -> list[dict]:
    install(db)
    with connect(db) as con:
        return [dict(row) for row in con.execute("SELECT * FROM trade_spending WHERE spent_on BETWEEN ? AND ? ORDER BY spent_on DESC,spend_id DESC", (str(start), str(end)))]


def half(today: date | None = None, offset: int = 0) -> tuple[date, date, date]:
    """The half-year a general payer files for, and the usual deadline (25 January or 25 July)."""
    now = today or date.today()
    index = now.year * 2 + (now.month > 6) + offset
    year, second = index // 2, index % 2
    return (date(year, 7, 1), date(year, 12, 31), date(year + 1, 1, 25)) if second else (date(year, 1, 1), date(year, 6, 30), date(year, 7, 25))


def vat(start: date, end: date, kind: str = "GENERAL", db=None, *, simple_rate: float = SIMPLE_RATE) -> dict:
    """Rough VAT of a period from the sent orders and the written-down spending."""
    if kind not in KINDS:
        raise ValueError("과세 유형을 골라 주세요.")
    goods = {item["goods_id"]: item for item in _all_goods(db)}
    taxed = free = zero = 0
    missing_rate = 0
    for row in orderdesk.sent_between(start, end, db):
        if row["channel"] in OVERSEAS or row["currency"] != "KRW":
            zero += row["amount"]
            missing_rate += not row["amount"]
        elif goods.get(row["goods_id"], {}).get("extra", {}).get("tax_free"):
            free += row["amount"]
        else:
            taxed += row["amount"]
    spent = spending(start, end, db)
    usable = sum(row["amount"] for row in spent if row["proof"] != "NONE" and row["has_vat"])
    lost = sum(row["amount"] for row in spent if row["proof"] == "NONE" and row["has_vat"])
    if kind == "GENERAL":
        out, into = round(taxed / 11), round(usable / 11)
    else:
        out, into = round(taxed * simple_rate / 100 * .1), round(usable * .005)  # a simple payer deducts 0.5% of the bills
    due = out - into
    if kind == "SIMPLE":
        due = max(0, due)  # nothing is paid back to a simple payer
    return {"taxed": taxed, "free": free, "zero": zero, "out": out, "in": into, "due": due, "lost": round(lost / 11), "missing_rate": missing_rate,
            "small": kind == "SIMPLE" and taxed + zero < SIMPLE_FREE, "spent": sum(row["amount"] for row in spent)}


def _all_goods(db=None) -> list[dict]:
    store.install(db)
    with connect(db) as con:  # hidden goods still belong to old orders
        return [store._goods(row) for row in con.execute("SELECT * FROM trade_goods")]


def zero_rows(start: date, end: date, db=None) -> list[dict]:
    """Sales abroad, one line per order, for the list that goes with a zero-rated return."""
    return [row for row in orderdesk.sent_between(start, end, db) if row["channel"] in OVERSEAS or row["currency"] != "KRW"]


def set_rate(order_ids: list[int], rate: float, db=None) -> int:
    """Won per unit on the day it was shipped, as the operator looked it up."""
    if not 0 < float(rate) < 100_000:
        raise ValueError("환율을 넣어 주세요.")
    with connect(db) as con:
        return sum(con.execute("UPDATE trade_orders SET rate=?,amount=CAST(ROUND(foreign_amount*?) AS INTEGER),updated_at=? WHERE order_id=? AND foreign_amount>0",
                               (float(rate), float(rate), utc_now(), number)).rowcount for number in order_ids)


# ---- tables to hand over ----------------------------------------------------------------------------------------------------

def _path(name: str, root: Path | None) -> Path:
    return (root or EXPORT_DIR / "money") / f"{name}_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx"


def zero_table(start: date, end: date, names: dict, db=None, root: Path | None = None) -> Path:
    rows = zero_rows(start, end, db)
    if not rows:
        raise ValueError("이 기간에 해외로 보낸 주문이 없습니다.")
    body = [[number, str(row["sent_on"]), names.get(row["channel"], row["channel"]), row["order_no"], row["goods_name"] or row["product_name"], row["quantity"] * row["units"],
             row["invoice"], row["currency"], row["foreign_amount"], row["rate"], row["amount"]] for number, row in enumerate(rows, 1)]
    body.append(["", "", "", "", "합계", "", "", "", "", "", sum(row["amount"] for row in rows)])
    return write_xlsx(_path("해외판매_영세율자료", root), ["번호", "보낸 날", "쇼핑몰", "주문번호", "상품", "개수", "송장번호", "통화", "외화 금액", "환율", "원화 금액"], body, title="해외 판매", notes=[
        "영세율 신고를 준비하는 자료이고 신고서가 아닙니다.", "수출실적명세서와 함께 소포수령증이나 간이수출신고 자료, 외화입금증명서를 준비하라고 안내합니다.",
        "환율은 보낸 날의 기준 환율로 고쳐야 할 수 있습니다. 신고 전에 홈택스나 세무사에게 확인하세요.", "쇼핑몰에서 원화로 정산받으면 영세율이 어려울 수 있으니 정산 방식도 함께 물어보세요."])


def book(start: date, end: date, names: dict, db=None, root: Path | None = None) -> Path:
    """Sales of a period, line by line."""
    data = report(start, end, db)
    if not data["rows"]:
        raise ValueError("이 기간에 보낸 주문이 없습니다.")
    body = [[str(row["sent_on"]), names.get(row["channel"], row["channel"]), row["order_no"], row["goods_name"] or row["product_name"], row["pieces"], row["amount"], row["got"],
             "실제 정산" if row["real"] else "예상", row["spent"], row["left"]] for row in data["rows"]]
    total = data["total"]
    body.append(["합계", "", "", "", total["pieces"], total["sale"], total["got"], "", total["spent"], total["left"]])
    return write_xlsx(_path("판매장부", root), ["보낸 날", "쇼핑몰", "주문번호", "상품", "개수", "판매금액", "받을 돈", "근거", "상품값과 배송비", "남는 돈"], body, title="판매 장부",
                      notes=["광고비와 세금은 빼지 않은 숫자입니다.", "‘예상’은 가격 규칙의 수수료로 계산했습니다. 정산 파일을 넣으면 실제 금액으로 바뀝니다."])
