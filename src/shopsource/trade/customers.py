"""People who bought: who comes back, whom to ask for an honest review, and questions still to answer.

Everything is worked out from the local order list.  The program prepares the words; the operator
sends them in the mall's own message window.  It never asks for good reviews only, and never writes one.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

from ..db import connect, utc_now
from ..paths import EXPORT_DIR
from . import orderdesk, store
from .sheets import COURIERS, write_xlsx
from .workshop import KIND_REPLIES, REPLIES

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_contacts (
    order_id INTEGER NOT NULL REFERENCES trade_orders(order_id),
    kind TEXT NOT NULL,
    done_at TEXT NOT NULL,
    PRIMARY KEY(order_id,kind)
);
CREATE TABLE IF NOT EXISTS trade_questions (
    question_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER REFERENCES trade_orders(order_id),
    channel TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL,
    text TEXT NOT NULL,
    answer TEXT NOT NULL DEFAULT '',
    closed_at TEXT,
    created_at TEXT NOT NULL
);
"""
REVIEW_AFTER, REVIEW_UNTIL, QUIET = 5, 40, 60           # days; our own starting lines
ENGLISH = {"shopee", "shopify"}
TOPICS = {"track": "언제 오는지", "late": "늦어요", "broken": "깨졌거나 잘못 왔어요", "return": "반품하고 싶어요", "stock": "품절 안내", "rotten": "상했어요", "skin": "피부 문제", "ill": "먹고 불편해요", "bad": "나쁜 후기", "other": "그 밖의 질문"}
_WORDS = (("skin", r"트러블|발진|따가|가려|뒤집어|rash|irritat"), ("ill", r"배탈|설사|구토|두드러기|sick"), ("rotten", r"상했|상한|썩|곰팡이|무른|물러|rotten|mold"), ("broken", r"깨[졌진]|파손|부서|불량|고장|다른\s*(?:상품|것|색)|잘못\s*왔|broken|damaged|wrong"),
          ("return", r"반품|환불|교환|취소|refund|return|cancel"), ("late", r"늦|아직\s*안|안\s*와|안\s*왔|late|still"), ("track", r"언제|송장|배송|도착|where|when|track"))


def install(db=None) -> None:
    store.install(db)
    with connect(db) as con:
        con.executescript(SCHEMA)


def _who(row: dict) -> str:
    phone = re.sub(r"\D", "", row["phone"])
    return f"{row['receiver']}|{phone[-8:]}" if phone and "*" not in row["phone"] else f"{row['receiver']}|{row['address']}"


def people(db=None, today: date | None = None) -> list[dict]:
    """One line per buyer with what to do next."""
    now, found = today or date.today(), {}
    for row in store.list_orders((*store.OPEN, store.SHIPPED), db=db):
        if not row["receiver"]:
            continue
        day = orderdesk.order_day(row)
        item = found.setdefault(_who(row), {"name": row["receiver"], "orders": set(), "total": 0, "last": day, "goods": {}, "malls": set()})
        item["orders"].add((row["channel"], row["order_no"]))
        item["total"] += row["amount"]
        item["last"] = max(item["last"], day)
        item["malls"].add(row["channel"])
        name = row["goods_name"] or row["product_name"]
        item["goods"][name] = item["goods"].get(name, 0) + row["quantity"]
    result = []
    for item in found.values():
        count, quiet = len(item["orders"]), (now - item["last"]).days
        kind = "단골" if count >= 2 and quiet < QUIET else "오래 안 온 손님" if quiet >= QUIET else "처음 산 손님"
        result.append({"name": item["name"], "count": count, "total": item["total"], "last": item["last"], "quiet": quiet, "kind": kind, "malls": sorted(item["malls"]),
                       "favourite": max(item["goods"], key=item["goods"].get), "next": {"단골": "새 상품을 먼저 알리고 고맙다는 쪽지를 넣으세요.", "오래 안 온 손님": "광고 수신에 동의한 분에게만 다시 살 때가 됐다고 알리세요.",
                                                                                 "처음 산 손님": "잘 받았는지 묻고 솔직한 후기를 부탁하세요."}[kind]})
    return sorted(result, key=lambda row: (-row["count"], -row["total"]))


def people_table(rows: list[dict], names: dict, root: Path | None = None) -> Path:
    if not rows:
        raise ValueError("아직 손님이 없습니다.")
    return write_xlsx((root or EXPORT_DIR / "people") / f"손님목록_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx", ["손님", "구분", "주문 수", "쓴 돈(원)", "마지막 주문", "자주 산 상품", "쇼핑몰", "다음에 할 일"],
                      [[row["name"], row["kind"], row["count"], row["total"], str(row["last"]), row["favourite"], ", ".join(names.get(key, key) for key in row["malls"]), row["next"]] for row in rows], title="손님",
                      notes=["손님의 개인정보입니다. 배송과 응대에만 쓰고, 광고는 동의한 분에게만 보내세요."])


# ---- asking for reviews -----------------------------------------------------------------------------------------------------

def review_list(db=None, today: date | None = None) -> list[dict]:
    """Everyone who got a parcel lately and was not asked yet.  Nobody is left out for being unhappy."""
    install(db)
    with connect(db) as con:
        asked = {row["order_id"] for row in con.execute("SELECT order_id FROM trade_contacts WHERE kind='review'")}
    now, rows, seen = today or date.today(), [], set()
    for row in orderdesk.sent_between(now - timedelta(days=REVIEW_UNTIL), now - timedelta(days=REVIEW_AFTER), db):
        key = (row["channel"], row["order_no"])
        if row["order_id"] in asked or row["alert"] or key in seen:
            continue
        seen.add(key)
        rows.append({**row, "message": review_message(row)})
    return rows


def review_message(row: dict) -> str:
    item = row["goods_name"] or row["product_name"]
    if row["channel"] == "qoo10":
        return f"{row['receiver']}様\n\nご注文の商品は無事に届きましたでしょうか。問題がありましたら、先にご連絡ください。すぐに対応いたします。\nよろしければ、良い点も気になる点も、率直なレビューをお願いいたします。"
    if row["channel"] in ENGLISH:
        return f"Hi {row['receiver']},\n\nDid your order arrive safely? If anything is wrong, please message me first and I'll fix it.\nIf you have a minute, an honest review, good or bad, would really help other buyers. Thank you!"
    return f"{row['receiver']}님, 안녕하세요.\n\n{item}은(는) 잘 받으셨나요? 불편한 점이 있으면 먼저 말씀해 주세요. 바로 살펴보겠습니다.\n써 보신 느낌을 좋은 점과 아쉬운 점 모두 솔직하게 남겨 주시면 다음 손님께 큰 도움이 됩니다. 감사합니다."


def asked(order_id: int, kind: str = "review", db=None) -> None:
    install(db)
    with connect(db) as con:
        row = con.execute("SELECT channel,order_no FROM trade_orders WHERE order_id=?", (order_id,)).fetchone()
        same = con.execute("SELECT order_id FROM trade_orders WHERE channel=? AND order_no=?", tuple(row)).fetchall() if row else []
        con.executemany("INSERT OR IGNORE INTO trade_contacts(order_id,kind,done_at) VALUES(?,?,?)", [(item["order_id"], kind, utc_now()) for item in same])


REVIEW_RULES = ("모든 손님에게 똑같이 부탁하세요. 좋은 후기만 골라 부탁하거나 별 다섯 개를 조건으로 걸면 안 됩니다.", "아는 사람에게 산 척 후기를 쓰게 하면 안 됩니다.", "무료로 준 상품의 후기에는 협찬이라고 적어야 합니다.", "나쁜 후기는 지우려 하지 말고, 고친 점을 답글로 남기세요. 다음 손님이 읽습니다.")


# ---- questions ----------------------------------------------------------------------------------------------------------------------

def guess_topic(text: str) -> str:
    return next((topic for topic, pattern in _WORDS if re.search(pattern, text, re.I)), "other")


def draft(topic: str, order: dict | None = None, channel: str = "") -> str:
    """A reply with everything the program already knows filled in; the rest stays in [ ]."""
    channel = order["channel"] if order else channel
    english = channel in ENGLISH
    if topic == "track":
        if order and order["invoice"]:
            name = COURIERS.get(order["courier"], order["courier"])
            text = f"Hi, your order has shipped. Tracking number: {order['invoice']} ({name}). It can take a day before the number shows any movement." if english else \
                f"안녕하세요. 주문하신 상품은 {name}로 보냈고 송장번호는 {order['invoice']}입니다. 조회가 되기까지 하루쯤 걸릴 수 있습니다."
        else:
            text = "Hi, your order is being prepared and will ship on [date]. I'll send you the tracking number as soon as it ships." if english else "안녕하세요. 주문하신 상품은 준비하고 있고 [날짜]에 보내 드립니다. 보내는 대로 송장번호를 알려 드리겠습니다."
    elif topic in REPLIES:
        text = REPLIES[topic][2 if english else 1]
    else:
        text = next((row[2] for row in KIND_REPLIES.values() if row[0] == topic and not english), "Hi, thank you for your message. [answer]. Please let me know if you need anything else." if english else "안녕하세요. 문의해 주셔서 감사합니다. [답]. 더 궁금한 점이 있으면 편하게 말씀해 주세요.")
    if order and order["receiver"]:
        text = text.replace("Hi,", f"Hi {order['receiver']},", 1) if english else text.replace("안녕하세요.", f"{order['receiver']}님, 안녕하세요.", 1)
    return text


def add_question(text: str, order_id: int | None = None, channel: str = "", topic: str = "", db=None) -> int:
    install(db)
    text = text.strip()
    if not text:
        raise ValueError("손님이 물어본 말을 붙여 넣어 주세요.")
    topic = topic or guess_topic(text)
    if topic not in TOPICS:
        raise ValueError("질문 종류를 골라 주세요.")
    with connect(db) as con:
        return con.execute("INSERT INTO trade_questions(order_id,channel,topic,text,created_at) VALUES(?,?,?,?,?)", (order_id, channel, topic, text[:3000], utc_now())).lastrowid


def questions(closed: bool = False, db=None) -> list[dict]:
    install(db)
    with connect(db) as con:
        rows = [dict(row) for row in con.execute(f"SELECT * FROM trade_questions WHERE closed_at IS {'NOT ' if closed else ''}NULL ORDER BY question_id {'DESC' if closed else ''} LIMIT 200")]
    orders = {row["order_id"]: row for row in store.list_orders(tuple(store.STATUS_KO), db=db)}
    for row in rows:
        row["order"] = orders.get(row["order_id"])
        row["draft"] = row["answer"] or draft(row["topic"], row["order"], row["channel"])
    return rows


def close_question(question_id: int, answer: str, db=None) -> None:
    with connect(db) as con:
        con.execute("UPDATE trade_questions SET answer=?,closed_at=? WHERE question_id=?", (answer.strip()[:3000], utc_now(), question_id))


def often(db=None) -> list[tuple[str, int]]:
    """Which questions keep coming: the page or the packing should answer them."""
    install(db)
    with connect(db) as con:
        return [(TOPICS.get(row["topic"], row["topic"]), row["n"]) for row in con.execute("SELECT topic,COUNT(*) AS n FROM trade_questions GROUP BY topic HAVING n>=2 ORDER BY n DESC")]


def waiting(db=None) -> int:
    install(db)
    with connect(db) as con:
        return con.execute("SELECT COUNT(*) FROM trade_questions WHERE closed_at IS NULL").fetchone()[0]
