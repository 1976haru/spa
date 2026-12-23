"""Goods, listings, orders and stock shared by every mall.

Amazon candidates stay in ``products``.  These tables hold what the operator sells from
Korean suppliers.  Customer names and addresses live only in this local database.
"""
from __future__ import annotations

import json
import sqlite3

from ..db import connect, init_db, utc_now
from ..pricing import channel_scope, compute_price, get_policy

GENERAL, HEALTH, FARM, BEAUTY = "GENERAL", "HEALTH", "FARM", "BEAUTY"
KINDS = {GENERAL: "일반 상품", HEALTH: "건강식품", BEAUTY: "화장품", FARM: "농수산물"}

WAIT_PAY, NEW, CONFIRMED, REQUESTED, SHIPPED = "WAIT_PAY", "NEW", "CONFIRMED", "REQUESTED", "SHIPPED"
HOLD, CANCELLED, REFUND = "HOLD", "CANCELLED", "REFUND"
PAID = "PAID"                                              # paid, but the group purchase is still gathering people
STATUS_KO = {WAIT_PAY: "입금 기다림", PAID: "입금함 (모집 중)", NEW: "새 주문", CONFIRMED: "주문 확인함", REQUESTED: "공급처에 넘김",
             SHIPPED: "보냄", HOLD: "멈춤 (확인 필요)", CANCELLED: "취소됨", REFUND: "환불해야 함"}
OPEN = (NEW, CONFIRMED, REQUESTED, HOLD)

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_goods (
    goods_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'GENERAL',
    name TEXT NOT NULL,
    supplier TEXT NOT NULL DEFAULT '',
    supplier_code TEXT NOT NULL DEFAULT '',
    cost INTEGER NOT NULL DEFAULT 0,
    ship_cost INTEGER NOT NULL DEFAULT 0,
    price INTEGER,
    stock INTEGER NOT NULL DEFAULT 0,
    safety_stock INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    images_json TEXT NOT NULL DEFAULT '[]',
    extra_json TEXT NOT NULL DEFAULT '{}',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trade_listings (
    goods_id INTEGER NOT NULL REFERENCES trade_goods(goods_id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    status TEXT NOT NULL,
    remote_id TEXT NOT NULL DEFAULT '',
    item_id TEXT NOT NULL DEFAULT '',
    price_sent INTEGER,
    stock_sent INTEGER,
    message TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(goods_id,channel)
);
CREATE TABLE IF NOT EXISTS trade_orders (
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    line_id TEXT NOT NULL,
    order_no TEXT NOT NULL DEFAULT '',
    shipment_id TEXT NOT NULL DEFAULT '',
    item_id TEXT NOT NULL DEFAULT '',
    group_id INTEGER,
    goods_id INTEGER REFERENCES trade_goods(goods_id),
    product_name TEXT NOT NULL DEFAULT '',
    option_name TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL DEFAULT 1,
    amount INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    buyer TEXT NOT NULL DEFAULT '',
    receiver TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    zipcode TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    request_note TEXT NOT NULL DEFAULT '',
    courier TEXT NOT NULL DEFAULT '',
    invoice TEXT NOT NULL DEFAULT '',
    alert TEXT NOT NULL DEFAULT '',
    stock_taken INTEGER NOT NULL DEFAULT 0,
    requested_at TEXT,
    ordered_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(channel,line_id)
);
CREATE INDEX IF NOT EXISTS idx_trade_orders_status ON trade_orders(status,channel);
CREATE TABLE IF NOT EXISTS trade_group_buys (
    group_id INTEGER PRIMARY KEY AUTOINCREMENT,
    goods_id INTEGER NOT NULL REFERENCES trade_goods(goods_id),
    channel TEXT NOT NULL,
    title TEXT NOT NULL,
    price INTEGER NOT NULL,
    goal INTEGER NOT NULL,
    deadline TEXT NOT NULL,
    partner TEXT NOT NULL DEFAULT '',
    partner_percent REAL NOT NULL DEFAULT 0,
    fee_percent REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trade_cache (
    cache_key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trade_matches (
    channel TEXT NOT NULL,
    product_name TEXT NOT NULL,
    option_name TEXT NOT NULL DEFAULT '',
    goods_id INTEGER NOT NULL REFERENCES trade_goods(goods_id),
    units INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(channel,product_name,option_name)
);
"""

# Columns that came later.  Databases made before them get them added; nothing is rebuilt.
ORDER_COLUMNS = {"printed_at": "TEXT", "shipped_at": "TEXT", "shop": "TEXT NOT NULL DEFAULT ''", "currency": "TEXT NOT NULL DEFAULT 'KRW'",
                 "foreign_amount": "REAL NOT NULL DEFAULT 0", "rate": "REAL NOT NULL DEFAULT 0", "units": "INTEGER NOT NULL DEFAULT 1"}
AFTER = """
CREATE TRIGGER IF NOT EXISTS trade_orders_sent AFTER UPDATE OF status ON trade_orders WHEN NEW.status='SHIPPED' AND OLD.status<>'SHIPPED'
BEGIN UPDATE trade_orders SET shipped_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE order_id=NEW.order_id; END;
"""

# Details that only some products need are kept together in ``extra_json``.
EXTRA_FIELDS = ("origin", "maker", "capacity", "expiry", "storage", "ingredients", "food_kind", "report_no", "review_no",
                "imported", "gmo", "tax_free", "fresh", "name_en", "weight_kg", "keywords", "unit_price", "claims_checked",
                "cosmetic_seller", "functional", "coupang_attributes", "smartstore_category", "smartstore_category_name", "detail_images",
                "name_ja", "min_price", "source_url")
SUPPLIER_FIELDS = ("cost", "ship_cost", "stock")          # refreshed when a supplier file is read again
MAX_TEXT = 20000


CODE_PREFIX = "SSG"                                        # our product number as malls see it


def goods_code(goods: dict) -> str:
    return f"{CODE_PREFIX}{goods['goods_id']}"


def install(db=None) -> None:
    init_db(db)
    with connect(db) as con:
        con.executescript(SCHEMA)
        there = {row["name"] for row in con.execute("PRAGMA table_info(trade_orders)")}
        for name, kind in ORDER_COLUMNS.items():
            if name not in there:
                try:
                    con.execute(f"ALTER TABLE trade_orders ADD COLUMN {name} {kind}")
                except sqlite3.OperationalError as exc:  # another screen added it a moment ago
                    if "duplicate column" not in str(exc):
                        raise
        con.executescript(AFTER)


def won(value, label: str = "금액") -> int:
    """Read '12,000원' or 12000.0 as whole won."""
    text = str(value if value is not None else "").replace(",", "").replace("원", "").replace("₩", "").strip()
    if not text:
        return 0
    try:
        number = float(text)
    except ValueError:
        raise ValueError(f"{label}에 숫자를 넣어 주세요: {text[:20]}") from None
    if not 0 <= number <= 1_000_000_000:
        raise ValueError(f"{label} 숫자가 알맞지 않습니다: {text[:20]}")
    return round(number)


# ---- goods ------------------------------------------------------------------------------------

def _goods(row) -> dict:
    goods = dict(row)
    goods["images"] = json.loads(goods.pop("images_json"))
    goods["extra"] = json.loads(goods.pop("extra_json"))
    return goods


def save_goods(values: dict, goods_id: int | None = None, db=None) -> int:
    install(db)
    current = get_goods(goods_id, db) if goods_id else None
    merged = {**(current or {"kind": GENERAL, "supplier": "", "supplier_code": "", "cost": 0, "ship_cost": 0, "price": None,
                             "stock": 0, "safety_stock": 0, "description": "", "images": [], "extra": {}, "name": ""}),
              **{key: value for key, value in values.items() if key != "extra"}}
    merged["extra"] = {**(current["extra"] if current else {}), **(values.get("extra") or {})}
    unknown = set(merged["extra"]) - set(EXTRA_FIELDS)
    if unknown:
        raise ValueError(f"알 수 없는 상품 정보입니다: {', '.join(sorted(unknown))}")
    name = " ".join(str(merged["name"] or "").split())
    if not name:
        raise ValueError("상품 이름을 넣어 주세요.")
    if merged["kind"] not in KINDS:
        raise ValueError("상품 종류를 골라 주세요.")
    images = [str(item).strip() for item in merged["images"] if str(item).strip()]
    if current and "stock" not in values:
        merged["stock"] = 0  # not written below; the real count may be negative or changing right now
    numbers = {key: won(merged[key], label) for key, label in
               (("cost", "공급가"), ("ship_cost", "배송비"), ("stock", "재고"), ("safety_stock", "남겨 둘 재고"))}
    price = won(merged["price"], "판매가") or None
    row = (merged["kind"], name[:200], str(merged["supplier"] or "").strip()[:100], str(merged["supplier_code"] or "").strip()[:100],
           numbers["cost"], numbers["ship_cost"], price, numbers["stock"], numbers["safety_stock"],
           str(merged["description"] or "")[:MAX_TEXT], json.dumps(images[:10], ensure_ascii=False),
           json.dumps(merged["extra"], ensure_ascii=False), utc_now())
    with connect(db) as con:
        if goods_id:
            con.execute("""UPDATE trade_goods SET kind=?,name=?,supplier=?,supplier_code=?,cost=?,ship_cost=?,price=?,stock=CASE WHEN ? THEN ? ELSE stock END,
                safety_stock=?,description=?,images_json=?,extra_json=?,updated_at=? WHERE goods_id=?""",
                (*row[:7], "stock" in values, *row[7:], goods_id))
            return goods_id
        return con.execute("""INSERT INTO trade_goods(kind,name,supplier,supplier_code,cost,ship_cost,price,stock,safety_stock,
            description,images_json,extra_json,updated_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (*row, utc_now())).lastrowid


def get_goods(goods_id: int, db=None) -> dict:
    with connect(db) as con:
        row = con.execute("SELECT * FROM trade_goods WHERE goods_id=?", (goods_id,)).fetchone()
    if row is None:
        raise ValueError("상품을 찾지 못했습니다.")
    return _goods(row)


def list_goods(kind: str | None = None, db=None) -> list[dict]:
    install(db)
    with connect(db) as con:
        rows = con.execute("SELECT * FROM trade_goods WHERE active=1 AND (? IS NULL OR kind=?) ORDER BY goods_id DESC",
                           (kind, kind)).fetchall()
    return [_goods(row) for row in rows]


def hide_goods(goods_id: int, db=None) -> None:
    """Goods are never deleted: old orders still point at them."""
    with connect(db) as con:
        con.execute("UPDATE trade_goods SET active=0,updated_at=? WHERE goods_id=?", (utc_now(), goods_id))


def import_goods(rows: list[dict], kind: str = GENERAL, db=None) -> dict:
    """Add supplier rows.  A product seen before only gets its cost, shipping and stock refreshed."""
    install(db)
    stats = {"added": 0, "updated": 0, "skipped": 0, "problems": []}
    with connect(db) as con:
        known = {}
        for row in con.execute("SELECT goods_id,supplier,supplier_code,name FROM trade_goods WHERE active=1"):
            known[(row["supplier"], row["supplier_code"] or row["name"])] = row["goods_id"]
    for number, row in enumerate(rows, 2):  # row 1 holds the headings
        try:
            if not str(row.get("name") or "").strip():
                stats["skipped"] += 1
                continue
            key = (str(row.get("supplier") or "").strip()[:100],
                   str(row.get("supplier_code") or "").strip()[:100] or " ".join(str(row["name"]).split())[:200])
            if key in known:
                save_goods({field: row[field] for field in SUPPLIER_FIELDS if row.get(field) not in (None, "")}, known[key], db)
                stats["updated"] += 1
            else:
                known[key] = save_goods({"kind": kind, **row}, db=db)
                stats["added"] += 1
        except ValueError as exc:
            stats["skipped"] += 1
            stats["problems"].append(f"{number}번째 줄: {exc}")
    return stats


def sale_price(goods: dict, channel: str, db=None) -> int | None:
    """The operator's own price, else the mall's rule.  Shipping is included because goods go out shipping-free."""
    if goods["price"]:
        return goods["price"]
    policy = get_policy(channel_scope(channel), currency="KRW", channel=channel, db=db)
    price = compute_price(goods["cost"] + goods["ship_cost"], policy, "KRW") if policy and goods["cost"] else None
    return int(price) if price else None


def sellable(goods: dict) -> int:
    return max(0, goods["stock"] - goods["safety_stock"])


# ---- listings ------------------------------------------------------------------------------------

SENDING, WAITING, LIVE, FAILED = "SENDING", "WAITING", "LIVE", "FAILED"
LISTING_KO = {SENDING: "올라갔는지 확인 필요", WAITING: "숨김 상태로 올림", LIVE: "팔 수 있음", FAILED: "못 올림"}


def list_listings(db=None) -> dict[tuple[int, str], dict]:
    install(db)
    with connect(db) as con:
        return {(row["goods_id"], row["channel"]): dict(row) for row in con.execute("SELECT * FROM trade_listings")}


def save_listing(goods_id: int, channel: str, db=None, **values) -> None:
    allowed = {"status", "remote_id", "item_id", "price_sent", "stock_sent", "message"}
    if set(values) - allowed:
        raise ValueError("알 수 없는 등록 정보입니다.")
    with connect(db) as con:
        con.execute("INSERT OR IGNORE INTO trade_listings(goods_id,channel,status,updated_at) VALUES(?,?,?,?)",
                    (goods_id, channel, values.get("status", FAILED), utc_now()))
        con.execute(f"UPDATE trade_listings SET {','.join(key + '=?' for key in values)},updated_at=? WHERE goods_id=? AND channel=?",
                    (*values.values(), utc_now(), goods_id, channel))


def claim_listing(goods_id: int, channel: str, db=None) -> bool:
    """Reserve the right to create this product once.  False when it exists or its fate is unknown."""
    install(db)
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT status,remote_id FROM trade_listings WHERE goods_id=? AND channel=?", (goods_id, channel)).fetchone()
        if row and (row["remote_id"] or row["status"] == SENDING):
            return False
        con.execute("""INSERT INTO trade_listings(goods_id,channel,status,updated_at) VALUES(?,?,?,?)
            ON CONFLICT(goods_id,channel) DO UPDATE SET status=excluded.status,message='',updated_at=excluded.updated_at""",
            (goods_id, channel, SENDING, utc_now()))
    return True


def forget_listing(goods_id: int, channel: str, db=None) -> None:
    """The operator looked in the mall: the product is not there, so it may be sent again."""
    with connect(db) as con:
        con.execute("DELETE FROM trade_listings WHERE goods_id=? AND channel=?", (goods_id, channel))


# ---- orders and stock --------------------------------------------------------------------------------

ORDER_TEXT = ("order_no", "shipment_id", "item_id", "product_name", "option_name", "buyer", "receiver", "phone",
              "zipcode", "address", "request_note", "ordered_at")


def _settle_stock(con, order_id: int) -> None:
    """Make the stock count reflect this order exactly once, however often it is read again."""
    order = con.execute("SELECT * FROM trade_orders WHERE order_id=?", (order_id,)).fetchone()
    if order["goods_id"] is None:
        return
    wanted = 0 if order["status"] in (CANCELLED, REFUND) else order["quantity"] * order["units"]  # one order of a "2개 세트" takes two
    if wanted != order["stock_taken"]:
        con.execute("UPDATE trade_goods SET stock=stock-?,updated_at=? WHERE goods_id=?",
                    (wanted - order["stock_taken"], utc_now(), order["goods_id"]))
        con.execute("UPDATE trade_orders SET stock_taken=? WHERE order_id=?", (wanted, order_id))


def _merge_status(old, new: dict) -> tuple[str, str]:
    """Combine what the mall says with the work already done here.  Returns (status, alert)."""
    before, now = old["status"], new["status"]
    handed_over = old["requested_at"] is not None
    if before in (CANCELLED, REFUND) and new.get("from_file"):
        return before, old["alert"]  # a file cannot know what the operator settled here
    if before == SHIPPED:
        return SHIPPED, "보낸 뒤에 취소나 반품이 들어왔습니다. 쇼핑몰에서 확인하세요." if now in (HOLD, CANCELLED) else old["alert"]
    if now == SHIPPED:
        return SHIPPED, ""
    if now == before and now in (HOLD, CANCELLED):
        return now, old["alert"]  # already told; do not repeat it after the operator closed it
    if now in (HOLD, CANCELLED):
        reason = new.get("alert") or ("주문이 취소되었습니다." if now == CANCELLED else "취소 요청이 있습니다.")
        return now, reason + (" 공급처에 보내지 말라고 바로 알려 주세요." if handed_over else "")
    if handed_over:
        moved = new.get("address") and (new["address"], new.get("receiver"), new.get("phone")) != (old["address"], old["receiver"], old["phone"])
        return REQUESTED, "공급처에 넘긴 뒤 받는 분 정보가 바뀌었습니다. 새 주소를 공급처에 알려 주세요." if moved else old["alert"]
    return (CONFIRMED if before == CONFIRMED else now), ""


def _same(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def _match_goods(con, channel: str, order: dict) -> tuple[int | None, int]:
    """The product an order is about and how many of it one ordered piece holds."""
    known = con.execute("SELECT goods_id,units FROM trade_matches WHERE channel=? AND product_name=? AND option_name=?",
                        (channel, _same(order.get("product_name")), _same(order.get("option_name")))).fetchone()
    code = str(order.get("seller_code") or "")
    if code.startswith(CODE_PREFIX) and code[len(CODE_PREFIX):].isdigit():
        row = con.execute("SELECT goods_id FROM trade_goods WHERE goods_id=?", (int(code[len(CODE_PREFIX):]),)).fetchone()
        if row:
            return row["goods_id"], known["units"] if known and known["goods_id"] == row["goods_id"] else 1
    item = str(order.get("item_id") or "")
    row = con.execute("SELECT goods_id FROM trade_listings WHERE channel=? AND ?<>'' AND (item_id=? OR remote_id=?)",
                      (channel, item, item, item)).fetchone()
    if row:
        return row["goods_id"], known["units"] if known and known["goods_id"] == row["goods_id"] else 1
    return (known["goods_id"], known["units"]) if known else (None, 1)


def save_orders(channel: str, orders: list[dict], db=None) -> dict:
    """Idempotent: reading the same order again never duplicates it or takes stock twice."""
    install(db)
    stats = {"new": 0, "changed": 0, "alerts": 0}
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        for order in orders:
            now = utc_now()
            old = con.execute("SELECT * FROM trade_orders WHERE channel=? AND line_id=?", (channel, str(order["line_id"]))).fetchone()
            text = {key: str(order.get(key) or "").strip() for key in ORDER_TEXT}
            if old is None:
                if order["status"] not in (WAIT_PAY, NEW, CONFIRMED, HOLD):
                    continue  # finished before this program knew the mall
                goods_id, units = (order["goods_id"], 1) if order.get("goods_id") else _match_goods(con, channel, order)
                order_id = con.execute(f"""INSERT INTO trade_orders(channel,line_id,group_id,goods_id,quantity,amount,status,alert,
                    shop,currency,foreign_amount,rate,units,{','.join(ORDER_TEXT)},created_at,updated_at) VALUES({','.join('?' * (15 + len(ORDER_TEXT)))})""",
                    (channel, str(order["line_id"]), order.get("group_id"), goods_id, int(order.get("quantity") or 1),
                     int(order.get("amount") or 0), order["status"], order.get("alert") or "",
                     str(order.get("shop") or "")[:60], str(order.get("currency") or "KRW"), float(order.get("foreign_amount") or 0), float(order.get("rate") or 0),
                     units, *text.values(), now, now)).lastrowid
                stats["new"] += 1
                stats["alerts"] += bool(order.get("alert"))
            else:
                order_id = old["order_id"]
                status, alert = _merge_status(old, order)
                kept = {key: text[key] or old[key] for key in ORDER_TEXT}
                quantity = int(order.get("quantity") or old["quantity"])
                if status == old["status"] == SHIPPED:
                    quantity = old["quantity"]
                changed = status != old["status"] or alert != old["alert"] or quantity != old["quantity"] or any(
                    kept[key] != old[key] for key in ORDER_TEXT)
                if not changed:
                    continue
                con.execute(f"UPDATE trade_orders SET status=?,alert=?,quantity=?,amount=?,{','.join(key + '=?' for key in ORDER_TEXT)},"
                            "updated_at=? WHERE order_id=?", (status, alert, quantity, int(order.get("amount") or old["amount"]),
                                                              *kept.values(), now, order_id))
                stats["changed"] += 1
                stats["alerts"] += bool(alert and alert != old["alert"])
            _settle_stock(con, order_id)
    return stats


def list_orders(statuses=OPEN, channel: str | None = None, group_id: int | None = None, db=None) -> list[dict]:
    install(db)
    marks = ",".join("?" * len(statuses))
    with connect(db) as con:
        rows = con.execute(f"""SELECT o.*,g.name AS goods_name,g.supplier,g.supplier_code,g.cost,g.ship_cost FROM trade_orders o
            LEFT JOIN trade_goods g USING(goods_id) WHERE o.status IN ({marks}) AND (? IS NULL OR o.channel=?)
            AND (? IS NULL OR o.group_id=?) ORDER BY o.order_id""", (*statuses, channel, channel, group_id, group_id)).fetchall()
    return [dict(row) for row in rows]


def set_status(order_ids, status: str, db=None, *, alert: str = "") -> int:
    """Move orders by hand.  Sent orders never move back."""
    done = 0
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        for order_id in order_ids:
            moved = con.execute("""UPDATE trade_orders SET status=?,alert=?,updated_at=?,
                requested_at=CASE WHEN ?='REQUESTED' THEN COALESCE(requested_at,?) ELSE requested_at END
                WHERE order_id=? AND status<>'SHIPPED'""", (status, alert, utc_now(), status, utc_now(), order_id)).rowcount
            if moved:
                _settle_stock(con, order_id)
                done += 1
    return done


def clear_alert(order_id: int, db=None) -> None:
    with connect(db) as con:
        con.execute("UPDATE trade_orders SET alert='',updated_at=? WHERE order_id=?", (utc_now(), order_id))


def assign_goods(order_id: int, goods_id: int, db=None, *, units: int = 1) -> int:
    """Tell the program which product an unknown order is about.

    The answer is remembered for the same name and option, so later orders match by themselves,
    and waiting orders with that name are matched now.  Returns how many orders were matched.
    """
    get_goods(goods_id, db)
    if not 1 <= int(units) <= 1000:
        raise ValueError("한 번 주문에 몇 개가 들어가는지 1부터 1,000까지로 넣어 주세요.")
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        order = con.execute("SELECT * FROM trade_orders WHERE order_id=? AND goods_id IS NULL", (order_id,)).fetchone()
        if order is None:
            return 0
        name, option, same = _same(order["product_name"]), _same(order["option_name"]), [order_id]
        if name:
            con.execute("""INSERT INTO trade_matches(channel,product_name,option_name,goods_id,units,updated_at) VALUES(?,?,?,?,?,?)
                ON CONFLICT(channel,product_name,option_name) DO UPDATE SET goods_id=excluded.goods_id,units=excluded.units,updated_at=excluded.updated_at""",
                (order["channel"], name, option, goods_id, int(units), utc_now()))
            same += [row["order_id"] for row in con.execute("SELECT order_id,product_name,option_name FROM trade_orders WHERE goods_id IS NULL AND channel=? AND order_id<>?",
                                                            (order["channel"], order_id)).fetchall() if (_same(row["product_name"]), _same(row["option_name"])) == (name, option)]
        for number in same:
            con.execute("UPDATE trade_orders SET goods_id=?,units=?,updated_at=? WHERE order_id=?", (goods_id, int(units), utc_now(), number))
            _settle_stock(con, number)
    return len(same)


def list_matches(db=None) -> list[dict]:
    install(db)
    with connect(db) as con:
        return [dict(row) for row in con.execute("SELECT m.*,g.name AS goods_name FROM trade_matches m JOIN trade_goods g USING(goods_id) ORDER BY m.updated_at DESC")]


def forget_match(channel: str, product_name: str, option_name: str, db=None) -> None:
    """Later orders ask again; orders already matched stay as they are."""
    with connect(db) as con:
        con.execute("DELETE FROM trade_matches WHERE channel=? AND product_name=? AND option_name=?", (channel, product_name, option_name))


def mark_printed(order_ids, printed: bool = True, db=None) -> None:
    install(db)
    with connect(db) as con:
        con.executemany("UPDATE trade_orders SET printed_at=? WHERE order_id=?", [(utc_now() if printed else None, number) for number in order_ids])


def set_invoice(order_id: int, courier: str, invoice: str, db=None) -> None:
    from .sheets import clean_invoice, courier_code
    code, number = courier_code(courier), clean_invoice(invoice)
    with connect(db) as con:
        moved = con.execute("UPDATE trade_orders SET courier=?,invoice=?,updated_at=? WHERE order_id=? AND status IN ('CONFIRMED','REQUESTED')",
                            (code, number, utc_now(), order_id)).rowcount
    if not moved:
        raise ValueError("확인했거나 공급처에 넘긴 주문에만 송장을 넣을 수 있습니다.")


def summary(db=None) -> dict:
    """Numbers for the storefronts."""
    install(db)
    with connect(db) as con:
        orders: dict[str, dict[str, int]] = {}
        for row in con.execute("SELECT channel,status,COUNT(*) AS n FROM trade_orders GROUP BY channel,status"):
            orders.setdefault(row["channel"], {})[row["status"]] = row["n"]
        listed = dict(con.execute("SELECT channel,COUNT(*) FROM trade_listings WHERE remote_id<>'' GROUP BY channel").fetchall())
        kinds = dict(con.execute("SELECT kind,COUNT(*) FROM trade_goods WHERE active=1 GROUP BY kind").fetchall())
        groups = dict(con.execute("SELECT channel,COUNT(*) FROM trade_group_buys WHERE status='OPEN' GROUP BY channel").fetchall())
        alerts = con.execute("SELECT COUNT(*) FROM trade_orders WHERE alert<>''").fetchone()[0]
        short = con.execute("SELECT COUNT(*) FROM trade_goods WHERE active=1 AND stock<0").fetchone()[0]
    return {"orders": orders, "listed": listed, "kinds": kinds, "groups": groups, "alerts": alerts, "short": short}


# ---- small local cache and settings ---------------------------------------------------------------------

def cache_get(key: str, default=None, db=None):
    install(db)
    with connect(db) as con:
        row = con.execute("SELECT value_json FROM trade_cache WHERE cache_key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def cache_set(key: str, value, db=None) -> None:
    install(db)
    with connect(db) as con:
        con.execute("""INSERT INTO trade_cache(cache_key,value_json,updated_at) VALUES(?,?,?) ON CONFLICT(cache_key)
            DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at""",
            (key, json.dumps(value, ensure_ascii=False), utc_now()))
