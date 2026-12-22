"""Group purchases: gather people, match their payments, order from the supplier, settle.

Works both for the operator's own group purchase and for one run with a partner (an influencer
or a community leader) who gets a share.  The program keeps the books; it never moves money.
"""
from __future__ import annotations

import re
from datetime import date

from ..db import connect, utc_now
from . import store
from .rules import WARN, Finding, blocked, wording, goods_findings
from .store import BEAUTY, CANCELLED, FARM, HEALTH, NEW, PAID, REFUND, WAIT_PAY, won

RUNNING, CLOSED, FAILED = "OPEN", "CLOSED", "FAILED"
STATUS_KO = {RUNNING: "모집 중", CLOSED: "모집 성공", FAILED: "모집 실패"}
_PHONE = re.compile(r"(?<!\d)(01[016789])[-\s.]?(\d{3,4})[-\s.]?(\d{4})(?!\d)")
_COUNT = re.compile(r"(?<!\d)(\d{1,3})\s*(?:개|세트|박스|상자|팩|봉지?|병|통|set|ea|box)(?![가-힣A-Za-z])", re.I)
_LABEL = re.compile(r"^\s*(?:\d+[.)]\s*)?(성함|이름|받는\s*분|수령인|입금자명?|연락처|전화번호|전화|핸드폰|주소|배송지|수량|요청사항|배송메시지|메모)\s*[:：]\s*(.*)$")
_LABEL_KEYS = {"성함": "receiver", "이름": "receiver", "받는분": "receiver", "수령인": "receiver", "입금자": "buyer", "입금자명": "buyer",
               "연락처": "phone", "전화번호": "phone", "전화": "phone", "핸드폰": "phone", "주소": "address", "배송지": "address",
               "수량": "quantity", "요청사항": "request_note", "배송메시지": "request_note", "메모": "request_note"}


def create(values: dict, db=None) -> int:
    store.install(db)
    goods = store.get_goods(values["goods_id"], db)
    title, price, goal = str(values.get("title") or goods["name"]).strip()[:100], won(values.get("price"), "공동구매 가격"), int(values.get("goal") or 0)
    try:
        deadline = date.fromisoformat(str(values.get("deadline") or ""))
    except ValueError:
        raise ValueError("마감 날짜를 골라 주세요.") from None
    if deadline < date.today():
        raise ValueError("마감 날짜가 이미 지났습니다.")
    if price <= 0 or goal <= 0:
        raise ValueError("가격과 목표 수량을 넣어 주세요.")
    partner_percent, fee_percent = float(values.get("partner_percent") or 0), float(values.get("fee_percent") or 0)
    if not 0 <= partner_percent <= 80 or not 0 <= fee_percent <= 30:
        raise ValueError("파트너 몫이나 수수료 비율을 확인해 주세요.")
    stop = blocked(goods_findings(goods, "", values.get("licences"), db)) if goods["kind"] in (HEALTH, FARM, BEAUTY) else ""
    if stop:
        raise ValueError(stop)
    with connect(db) as con:
        return con.execute("""INSERT INTO trade_group_buys(goods_id,channel,title,price,goal,deadline,partner,partner_percent,fee_percent,
            status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (goods["goods_id"], values.get("channel") or "ai_group", title, price, goal, deadline.isoformat(), str(values.get("partner") or "").strip()[:50],
             partner_percent, fee_percent, RUNNING, utc_now(), utc_now())).lastrowid


def list_groups(channel: str | None = None, db=None) -> list[dict]:
    store.install(db)
    with connect(db) as con:
        rows = con.execute("""SELECT b.*,g.name AS goods_name,g.cost,g.ship_cost,g.stock,g.kind,
            COALESCE(SUM(CASE WHEN o.status NOT IN ('WAIT_PAY','CANCELLED','REFUND') THEN o.quantity END),0) AS paid,
            COALESCE(SUM(CASE WHEN o.status='WAIT_PAY' THEN o.quantity END),0) AS waiting,
            COALESCE(SUM(CASE WHEN o.status='REFUND' THEN 1 END),0) AS refunds
            FROM trade_group_buys b JOIN trade_goods g USING(goods_id) LEFT JOIN trade_orders o ON o.group_id=b.group_id
            WHERE ? IS NULL OR b.channel=? GROUP BY b.group_id ORDER BY b.status<>'OPEN',b.group_id DESC""", (channel, channel)).fetchall()
    return [{**dict(row), "days_left": (date.fromisoformat(row["deadline"]) - date.today()).days} for row in rows]


def get_group(group_id: int, db=None) -> dict:
    group = next((item for item in list_groups(db=db) if item["group_id"] == group_id), None)
    if group is None:
        raise ValueError("공동구매를 찾지 못했습니다.")
    return group


# ---- people --------------------------------------------------------------------------------------------

def _finish(row: dict) -> dict:
    row = {"receiver": "", "buyer": "", "phone": "", "zipcode": "", "address": "", "quantity": 1, "request_note": "", **row}
    match = _PHONE.search(str(row["phone"]))
    row["phone"] = "-".join(match.groups()) if match else str(row["phone"]).strip()
    code = re.search(r"(?<!\d)(\d{5})(?!\d)", row["address"])
    if code and not row["zipcode"]:
        row["zipcode"] = code[1]
        row["address"] = re.sub(r"\s+", " ", re.sub(rf"[(\[]?{code[1]}[)\]]?", " ", row["address"], count=1)).strip(" ,/")
    row["buyer"] = row["buyer"] or row["receiver"]
    missing = [label for key, label in (("receiver", "이름"), ("phone", "전화번호"), ("address", "주소")) if not row[key]]
    row["problem"] = f"{', '.join(missing)}을(를) 찾지 못했습니다." if missing else ""
    return row


def _parse_line(line: str) -> dict:
    row: dict = {}
    phone = _PHONE.search(line)
    if phone:
        row["phone"] = phone.group()
        line = line.replace(phone.group(), " \t ", 1)
    counts = list(_COUNT.finditer(line))
    if counts:
        row["quantity"] = max(1, int(counts[-1][1]))
        line = line[:counts[-1].start()] + " \t " + line[counts[-1].end():]
    parts = [part.strip(" ,/|-") for part in re.split(r"[\t,/|]+", line)]
    parts = [part for part in parts if part]
    if len(parts) == 1:  # only spaces between name and address
        parts = parts[0].split(None, 1)
    if parts:
        row["receiver"] = re.sub(r"^\d+[.)]\s*", "", parts[0])
        if " " in row["receiver"] and len(row["receiver"]) > 8:  # the name ran into the address
            head, rest = row["receiver"].split(None, 1)
            row["receiver"], parts = head, [head, rest, *parts[1:]]
        row["address"] = " ".join(parts[1:])
    return row


def parse_people(text: str) -> list[dict]:
    """Read pasted orders: one person per line, or '이름: …' forms separated by empty lines."""
    rows = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line for line in block.splitlines() if line.strip()]
        if sum(bool(_LABEL.match(line)) for line in lines) >= 2:
            row: dict = {}
            for line in lines:
                match = _LABEL.match(line)
                if not match:
                    continue
                key, value = _LABEL_KEYS[re.sub(r"\s", "", match[1])], match[2].strip()
                if key in row and key == "receiver":  # the next person started without an empty line
                    rows.append(_finish(row))
                    row = {}
                row[key] = value
            number = re.search(r"\d+", str(row.get("quantity", "")))
            row["quantity"] = max(1, int(number[0])) if number else 1
            rows.append(_finish(row))
        else:
            rows += [_finish(_parse_line(line)) for line in lines]
    for row in rows:
        number = re.search(r"\d+", str(row["quantity"]))
        row["quantity"] = max(1, int(number[0])) if number else 1
    return rows


def add_people(group_id: int, people: list[dict], db=None) -> dict:
    """Everyone starts as 'waiting for payment'.  The same person with the same count is taken once."""
    group = get_group(group_id, db)
    if group["status"] != RUNNING:
        raise ValueError("이미 마감한 공동구매입니다.")
    known = {(order["phone"], order["address"], order["quantity"]) for order in
             store.list_orders(tuple(store.STATUS_KO), group_id=group_id, db=db) if order["status"] != CANCELLED}
    with connect(db) as con:
        number = con.execute("SELECT COUNT(*) FROM trade_orders WHERE group_id=?", (group_id,)).fetchone()[0]
    orders, repeated = [], 0
    for person in people:
        if not (str(person.get("receiver") or "").strip() and str(person.get("phone") or "").strip() and str(person.get("address") or "").strip()):
            raise ValueError("이름, 전화번호, 주소를 모두 채워 주세요.")
        quantity = int(person.get("quantity") or 1)
        if not 1 <= quantity <= 999:
            raise ValueError("수량은 1에서 999 사이로 넣어 주세요.")
        key = (person["phone"], person["address"], quantity)
        if key in known:
            repeated += 1
            continue
        known.add(key)
        number += 1
        orders.append({**person, "line_id": f"g{group_id}-{number}", "order_no": f"공구{group_id}-{number}", "group_id": group_id,
                       "goods_id": group["goods_id"], "product_name": group["title"], "quantity": quantity, "amount": quantity * group["price"],
                       "status": WAIT_PAY, "ordered_at": utc_now()})
    store.save_orders(group["channel"], orders, db)
    return {"added": len(orders), "repeated": repeated}


def match_payments(group_id: int, text: str, db=None) -> dict:
    """Pair pasted bank lines with unpaid orders.  Only an exact, single match on name and amount is proposed."""
    unpaid = store.list_orders((WAIT_PAY,), group_id=group_id, db=db)
    matched, unclear, used = [], [], set()
    for line in (line.strip() for line in text.splitlines()):
        amounts = {int(number.replace(",", "")) for number in re.findall(r"\d[\d,]*", line) if number.replace(",", "").isdigit()}
        if not line or not any(amount >= 100 for amount in amounts):
            continue
        words = set(re.findall(r"[가-힣A-Za-z]{2,}", line))
        fits = [order for order in unpaid if order["order_id"] not in used and order["amount"] in amounts
                and re.sub(r"\s", "", order["buyer"]) in words]
        if len(fits) == 1:
            used.add(fits[0]["order_id"])
            matched.append({"order_id": fits[0]["order_id"], "name": fits[0]["buyer"], "amount": fits[0]["amount"], "line": line[:120]})
        else:
            unclear.append({"line": line[:120], "why": "같은 이름과 금액이 여러 명입니다." if fits else "이름과 금액이 맞는 사람이 없습니다."})
    return {"matched": matched, "unclear": unclear}


def mark_paid(order_ids: list[int], db=None) -> int:
    unpaid = {order["order_id"] for order in store.list_orders((WAIT_PAY,), db=db)}
    return store.set_status([order_id for order_id in order_ids if order_id in unpaid], PAID, db)


def close(group_id: int, db=None, *, accept_short: bool = False) -> dict:
    """End the gathering.  Too few people: everyone who paid goes on the refund list."""
    group = get_group(group_id, db)
    if group["status"] != RUNNING:
        raise ValueError("이미 마감한 공동구매입니다.")
    success = group["paid"] >= group["goal"] or (accept_short and group["paid"] > 0)
    with connect(db) as con:
        con.execute("UPDATE trade_group_buys SET status=?,updated_at=? WHERE group_id=?", (CLOSED if success else FAILED, utc_now(), group_id))
    unpaid = [order["order_id"] for order in store.list_orders((WAIT_PAY,), group_id=group_id, db=db)]
    store.set_status(unpaid, CANCELLED, db)
    paid = [order["order_id"] for order in store.list_orders((PAID,), group_id=group_id, db=db)]
    store.set_status(paid, NEW if success else REFUND, db)  # only now do they reach the order inbox
    return {"success": success, "paid": group["paid"], "refunds": 0 if success else len(paid)}


def refunded(order_id: int, db=None) -> None:
    if order_id in {order["order_id"] for order in store.list_orders((REFUND,), db=db)}:
        store.set_status([order_id], CANCELLED, db)


def settlement(group_id: int, db=None) -> dict:
    group = get_group(group_id, db)
    paid = store.list_orders((PAID, NEW, store.CONFIRMED, store.REQUESTED, store.SHIPPED, store.HOLD), group_id=group_id, db=db)
    sales, count = sum(order["amount"] for order in paid), sum(order["quantity"] for order in paid)
    goods, shipping = count * group["cost"], len(paid) * group["ship_cost"]
    fee, partner = round(sales * group["fee_percent"] / 100), round(sales * group["partner_percent"] / 100)
    return {"people": len(paid), "count": count, "sales": sales, "goods": goods, "shipping": shipping, "fee": fee, "partner": partner,
            "profit": sales - goods - shipping - fee - partner}


def notice(group_id: int, db=None, seller: dict | None = None) -> str:
    """A ready-to-post recruiting text made from the facts already entered."""
    group, seller = get_group(group_id, db), seller or {}
    goods = store.get_goods(group["goods_id"], db)
    extra, left = goods["extra"], max(0, group["goal"] - group["paid"])
    lines = [f"[공동구매] {group['title']}", "", f"함께 사서 {group['price']:,}원 (배송비 포함)",
             f"{group['goal']}개가 모이면 시작합니다." + (f" 지금 {group['paid']}개 모였고 {left}개 남았습니다." if group["paid"] else ""),
             f"마감: {date.fromisoformat(group['deadline']):%m월 %d일}까지", ""]
    lines += [line for line in goods["description"].splitlines()[:8] if line.strip()]
    lines += [f"- {label}: {extra[key]}" for key, label in (("capacity", "용량"), ("origin", "원산지"), ("maker", "생산자·제조사"), ("expiry", "소비기한"),
                                                           ("storage", "보관 방법"), ("review_no", "광고 심의번호")) if extra.get(key)]
    if goods["kind"] == HEALTH:
        lines.append("- 질병의 예방 및 치료를 위한 의약품이 아닙니다." if extra.get("food_kind") == "FUNCTIONAL" else "- 건강기능식품이 아닌 일반 식품입니다.")
    lines += ["", "참여 방법: 아래 양식을 채워 보내 주세요.", "이름: ", "연락처: ", "주소: ", "수량: ", "입금자명: ", "",
              "목표 수량이 안 모이면 받은 돈을 모두 돌려드립니다."]
    who = [f"{label} {seller[key]}" for key, label in (("name", "판매자"), ("business_no", "사업자등록번호"), ("mail_order_no", "통신판매업"), ("phone", "연락처"))
           if seller.get(key)]
    return "\n".join(lines + ([" · ".join(who)] if who else []))


def notice_findings(text: str, kind: str, functional: bool = False) -> list[Finding]:
    return wording(text, kind, functional) + [Finding(WARN, "먼저 돈을 받고 나중에 보내면 구매안전서비스(에스크로)가 필요한지 확인하세요.")]
