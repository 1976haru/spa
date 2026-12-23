"""Everything around an order that is not talking to a mall: finding, printing, matching, checking.

Printed pages and tables hold customers' names and addresses.  They are written only into the
local export folder, and nothing here sends them anywhere.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

from ..paths import EXPORT_DIR
from . import store
from .sheets import COURIERS, courier_code, write_xlsx
from .store import CANCELLED, CONFIRMED, HOLD, NEW, PAID, REFUND, REQUESTED, SHIPPED, WAIT_PAY

# What the operator can look at.  The first one is what needs work.
VIEWS = {"open": ("처리할 주문", store.OPEN), "new": ("새 주문", (NEW,)), "invoice": ("송장 기다림", (CONFIRMED, REQUESTED)), "sent": ("보냄", (SHIPPED,)),
         "cancel": ("취소·환불", (CANCELLED, REFUND)), "wait": ("입금·모집 중", (WAIT_PAY, PAID)), "all": ("모두", tuple(store.STATUS_KO))}
ABROAD = {"shopee", "qoo10", "shopify"}
LATE_DAYS = 2                     # our own reminder line; each mall has its own deadline


def _day(text) -> date | None:
    match = re.match(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", str(text or ""))
    try:
        return date(*map(int, match.groups())) if match else None
    except ValueError:
        return None


def order_day(order: dict) -> date:
    return _day(order["ordered_at"]) or _day(order["created_at"]) or date.today()


def find(view: str = "open", channel: str = "", words: str = "", shop: str = "", start: date | None = None, end: date | None = None, db=None) -> list[dict]:
    """Orders of one view, newest first."""
    rows = store.list_orders(VIEWS[view][1], channel or None, db=db)
    if view == "invoice":
        rows = [row for row in rows if not row["invoice"]]
    parts = words.casefold().split()
    fields = ("order_no", "product_name", "goods_name", "option_name", "buyer", "receiver", "phone", "invoice", "shop")
    return [row for row in reversed(rows) if (not shop or row["shop"] == shop) and (start is None or order_day(row) >= start) and (end is None or order_day(row) <= end)
            and all(part in " ".join(str(row[key] or "") for key in fields).casefold() for part in parts)]


def shops(db=None) -> list[str]:
    return sorted({row["shop"] for row in store.list_orders(tuple(store.STATUS_KO), db=db) if row["shop"]})


def money(order: dict) -> str:
    return f"{order['foreign_amount']:,.2f} {order['currency']}" if order["currency"] != "KRW" else f"{order['amount']:,}원"


def _file(name: str, root: Path | None, ending: str = "xlsx") -> Path:
    return (root or EXPORT_DIR / "orders") / f"{name}_{datetime.now():%Y-%m-%d_%H%M%S}.{ending}"


def export(rows: list[dict], names: dict, root: Path | None = None) -> Path:
    if not rows:
        raise ValueError("내려받을 주문이 없습니다. 위에서 다른 상태나 기간을 골라 보세요.")
    headings = ["주문일", "쇼핑몰", "샵", "상태", "주문번호", "내 상품", "쇼핑몰 상품명", "옵션", "주문 수량", "보낼 개수", "금액(원)", "해외 통화", "해외 금액", "받는 분", "전화", "우편번호", "주소",
                "배송메시지", "공급처", "택배사", "송장번호", "출력함", "보낸 날"]
    return write_xlsx(_file("주문목록", root), headings, [[
        str(order_day(row)), names.get(row["channel"], row["channel"]), row["shop"], store.STATUS_KO[row["status"]], row["order_no"], row["goods_name"] or "", row["product_name"],
        row["option_name"], row["quantity"], row["quantity"] * row["units"], row["amount"], "" if row["currency"] == "KRW" else row["currency"], row["foreign_amount"] or "",
        row["receiver"], row["phone"], row["zipcode"], row["address"], row["request_note"], row["supplier"] or "", COURIERS.get(row["courier"], row["courier"]), row["invoice"],
        "출력함" if row["printed_at"] else "", (row["shipped_at"] or "")[:10]] for row in rows], title="주문 목록",
        notes=["손님의 개인정보가 들어 있습니다. 일이 끝나면 지워 주세요."])


def courier_table(rows: list[dict], root: Path | None = None) -> Path:
    """The list a courier's own booking program asks for.  Its answer can be read back with [송장 넣기]."""
    rows = [row for row in rows if row["status"] in (CONFIRMED, REQUESTED) and not row["invoice"]]
    if not rows:
        raise ValueError("택배를 접수할 주문이 없습니다. 주문을 확인한 뒤에 받을 수 있습니다.")
    return write_xlsx(_file("택배접수", root), ["주문키", "받는 분", "전화번호", "우편번호", "주소", "배송메시지", "품명", "수량"], [
        [f"A{row['order_id']}", row["receiver"], row["phone"], row["zipcode"], row["address"], row["request_note"], f"{row['goods_name'] or row['product_name']} {row['option_name']}".strip()[:80],
         row["quantity"] * row["units"]] for row in rows], title="택배 접수", notes=[
        "내가 직접 보내는 상품일 때 씁니다. 택배사 접수 프로그램에서 칸을 맞춰 올리세요.", "접수가 끝나면 택배사 프로그램에서 받은 송장 목록을 주문함의 [송장 파일 넣기]에 그대로 넣으면 짝을 찾아 줍니다."])


# ---- invoices find their orders ------------------------------------------------------------------------------

def _digits(text) -> str:
    return re.sub(r"\D", "", str(text or ""))


def match_invoices(rows: list[dict], courier: str = "", db=None) -> tuple[list[tuple[dict, str, str]], list[str]]:
    """Pair every number with one waiting order: by our key, by order number, then by name and phone.

    A row that fits several parcels is never guessed; it is reported instead.
    """
    waiting = store.list_orders((CONFIRMED, REQUESTED), db=db)
    by_id = {row["order_id"]: row for row in waiting}
    pairs, problems, taken = [], [], set()
    for row in rows:
        number = str(row.get("invoice") or "").strip()
        if not number:
            continue
        key, order_no, person = (str(row.get(field) or "").strip() for field in ("key", "order_no", "receiver"))
        label = (key or order_no or person or number)[:20]
        ours = re.fullmatch(r"A(\d+)", key, re.I)
        if ours:
            fits = [by_id[int(ours[1])]] if int(ours[1]) in by_id else []
        else:
            wanted = order_no or key
            fits = [item for item in waiting if wanted and item["order_no"] == wanted]
            if not fits and person:
                phone = _digits(row.get("phone"))
                fits = [item for item in waiting if item["receiver"] == person and (phone[-4:] == _digits(item["phone"])[-4:] if phone else True)]
            if len({(item["receiver"], item["phone"], item["address"]) for item in fits}) > 1:
                problems.append(f"{label}: 맞는 주문이 {len(fits)}건이라 정하지 못했습니다. 표에서 직접 넣어 주세요.")
                continue
        fits = [item for item in fits if item["order_id"] not in taken]
        if not fits:
            problems.append(f"{label}: 보낼 주문 중에 없습니다.")
            continue
        try:
            code = courier_code(row.get("courier") or courier)
        except ValueError as exc:
            problems.append(f"{label}: {exc}")
            continue
        for item in fits:  # several goods for one person in one parcel share the number
            pairs.append((item, code, number))
            taken.add(item["order_id"])
    return pairs, problems


# ---- orders that need a person ------------------------------------------------------------------------------------

def exceptions(db=None, today: date | None = None) -> list[dict]:
    """Open orders that will not go through by themselves, and what to do about each."""
    now, found = today or date.today(), []
    rows = store.list_orders(db=db)
    goods = {item["goods_id"]: item for item in store.list_goods(db=db)}
    invoices: dict[str, set] = {}
    for row in store.list_orders((*store.OPEN, SHIPPED), db=db):
        if row["invoice"]:
            invoices.setdefault(row["invoice"], set()).add((row["receiver"], row["address"]))
    for row in rows:
        def add(kind, what):
            found.append({"order_id": row["order_id"], "channel": row["channel"], "order_no": row["order_no"], "who": row["receiver"] or row["buyer"], "product": row["goods_name"] or row["product_name"],
                          "kind": kind, "what": what})

        if row["status"] == HOLD:
            add("멈춘 주문", row["alert"] or "쇼핑몰에서 취소나 교환 요청이 있는지 확인하세요.")
        elif row["alert"]:
            add("바뀐 주문", row["alert"])
        if row["goods_id"] is None:
            add("모르는 상품", "내 상품 가운데 어느 것인지 골라 주세요. 한 번 고르면 다음부터 자동으로 맞춥니다.")
        elif goods.get(row["goods_id"], {}).get("stock", 0) < 0:
            add("재고 모자람", f"재고가 {-goods[row['goods_id']]['stock']}개 모자랍니다. 공급처에 물어보고 안 되면 손님에게 먼저 알리세요.")
        gone = [label for key, label in (("receiver", "받는 분"), ("phone", "전화"), ("address", "주소")) if not row[key]]
        if gone and row["channel"] not in ABROAD and row["status"] != NEW:
            add("배송 정보 없음", f"{', '.join(gone)}이(가) 비어 있습니다. 쇼핑몰에서 확인해 채워 주세요.")
        if row["channel"] not in ABROAD and row["address"] and not re.search(r"\d", row["address"]):
            add("주소 확인", "주소에 번지나 호수가 없습니다. 손님에게 물어보세요.")
        cost = ((row["cost"] or 0) * row["units"]) * row["quantity"]
        if row["amount"] and cost and row["amount"] < cost:
            add("손해 보는 주문", f"판 금액 {row['amount']:,}원이 사 오는 값 {cost:,}원보다 적습니다. 판매가나 한 묶음의 개수를 확인하세요.")
        waited = (now - order_day(row)).days
        if waited >= LATE_DAYS and not row["invoice"] and row["status"] != HOLD:
            add("늦어지는 주문", f"{waited}일째 송장이 없습니다. 쇼핑몰마다 보내는 마감이 다르니 바로 확인하세요.")
        if row["invoice"] and len(invoices[row["invoice"]]) > 1:
            add("송장 겹침", f"송장번호 {row['invoice']}가 다른 손님에게도 들어 있습니다.")
    return found


def exception_table(rows: list[dict], names: dict, root: Path | None = None) -> Path:
    if not rows:
        raise ValueError("문제가 있는 주문이 없습니다.")
    return write_xlsx(_file("문제주문", root), ["문제", "쇼핑몰", "주문번호", "받는 분", "상품", "할 일"],
                      [[row["kind"], names.get(row["channel"], row["channel"]), row["order_no"], row["who"], row["product"], row["what"]] for row in rows], title="문제 주문")


# ---- pages to print ---------------------------------------------------------------------------------------------------

_STYLE = """<style>
@page { margin:10mm } * { box-sizing:border-box } body { font-family:'Malgun Gothic',sans-serif; color:#111; margin:0; font-size:12px }
.bar { background:#eef2f7; padding:12px 16px; font-size:15px } .bar button { font-size:16px; padding:8px 18px; margin-right:12px }
.sheet { padding:14px 16px; page-break-after:always } .slips { display:grid; grid-template-columns:1fr 1fr; gap:10px; padding:12px }
.slip { border:1px solid #333; padding:12px; break-inside:avoid; min-height:62mm } .slip h2 { font-size:19px; margin:0 0 4px } .slip p { margin:3px 0 }
.big { font-size:15px; font-weight:bold } table { width:100%; border-collapse:collapse; margin-top:8px } th,td { border:1px solid #888; padding:5px; text-align:left; vertical-align:top }
h1 { font-size:22px; margin:0 0 10px } .two { display:grid; grid-template-columns:1fr 1fr; gap:14px } .num { text-align:right }
@media print { .bar { display:none } }
</style>"""


def _page(title: str, body: str, note: str) -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{escape(title)}</title>{_STYLE}</head><body>'
            f'<div class="bar"><button onclick="window.print()">인쇄하기</button>{escape(note)}</div>{body}</body></html>')


def _parcels(rows: list[dict]) -> list[list[dict]]:
    """Orders going to the same person at the same address are packed together."""
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault((row["channel"], row["shop"], row["receiver"], row["phone"], row["address"]), []).append(row)
    return list(groups.values())


def slips(rows: list[dict], names: dict, seller: dict | None = None) -> str:
    """Packing slips with the invoice number, two in a row on A4."""
    seller, cards = seller or {}, []
    for parcel in _parcels(rows):
        first = parcel[0]
        lines = "".join(f"<tr><td>{escape((row['goods_name'] or row['product_name']) + ' ' + row['option_name'])}</td><td class='num'>{row['quantity'] * row['units']}개</td></tr>" for row in parcel)
        sent = f"{COURIERS.get(first['courier'], '')} {first['invoice']}".strip()
        notes = " / ".join(dict.fromkeys(row["request_note"] for row in parcel if row["request_note"]))
        cards.append(f"<div class='slip'><h2>{escape(first['receiver'] or '받는 분 없음')}</h2><p class='big'>{escape(first['phone'])}</p><p class='big'>{escape(first['zipcode'])} {escape(first['address'])}</p>"
                     + (f"<p>배송 메시지: {escape(notes)}</p>" if notes else "") + f"<table>{lines}</table><p>{escape(names.get(first['channel'], first['channel']))} {escape(first['shop'])} · 주문번호 "
                     f"{escape(', '.join(dict.fromkeys(row['order_no'] for row in parcel)))}</p>" + (f"<p class='big'>송장 {escape(sent)}</p>" if sent else "")
                     + (f"<p>보내는 곳: {escape(seller.get('name', ''))} {escape(seller.get('phone', ''))}</p>" if seller.get("name") else "") + "</div>")
    return _page("포장지", f"<div class='slips'>{''.join(cards)}</div>", f"포장 {len(cards)}개입니다. 상품과 함께 넣거나 상자에 붙이세요. 택배사 운송장을 대신하지는 않습니다.")


def commercial_invoices(rows: list[dict], seller: dict | None = None, db=None) -> str:
    """A plain commercial invoice per parcel for goods sent abroad.  Unknown facts stay as blanks to fill in by hand."""
    rows = [row for row in rows if row["channel"] in ABROAD or row["currency"] != "KRW"]
    if not rows:
        raise ValueError("해외로 보내는 주문만 인보이스를 만들 수 있습니다.")
    seller, sheets = seller or {}, []
    blank = "______________"
    for number, parcel in enumerate(_parcels(rows), 1):
        first, lines, total = parcel[0], "", 0.0
        currency = first["currency"]
        for row in parcel:
            value = row["foreign_amount"] if currency != "KRW" else float(row["amount"])
            total += value
            extra = store.get_goods(row["goods_id"], db)["extra"] if row["goods_id"] else {}
            pieces = row["quantity"] * row["units"]
            lines += (f"<tr><td>{escape(extra.get('name_en') or row['product_name'])}</td><td>{escape(blank)}</td><td>{blank}</td><td class='num'>{pieces}</td>"
                      f"<td class='num'>{value / pieces:,.2f}</td><td class='num'>{value:,.2f}</td></tr>")
        sheets.append(f"<div class='sheet'><h1>COMMERCIAL INVOICE</h1><div class='two'><div><b>Shipper / Exporter</b><p>{escape(seller.get('name') or blank)}</p><p>Address: {blank}{blank}</p><p>Tel: {escape(seller.get('phone') or blank)}</p></div>"
                      f"<div><b>Consignee</b><p>{escape(first['receiver'] or blank)}</p><p>{escape(first['address'] or blank)} {escape(first['zipcode'])}</p><p>Tel: {escape(first['phone'] or blank)}</p></div></div>"
                      f"<p>Invoice No.: {date.today():%Y%m%d}-{number:03d} &nbsp; Date: {date.today()} &nbsp; Order No.: {escape(', '.join(dict.fromkeys(row['order_no'] for row in parcel)))}</p>"
                      f"<table><tr><th>Description of goods</th><th>HS Code</th><th>Country of origin</th><th>Qty</th><th>Unit value ({escape(currency)})</th><th>Total ({escape(currency)})</th></tr>{lines}"
                      f"<tr><td colspan='5' class='num'><b>TOTAL</b></td><td class='num'><b>{total:,.2f}</b></td></tr></table>"
                      f"<p>Weight: {blank} kg &nbsp; Terms: {blank}</p><p>I declare that the information above is true and correct.</p><p style='margin-top:26px'>Signature: {blank}{blank}</p></div>")
    return _page("Commercial invoice", "".join(sheets), "밑줄 친 곳은 직접 적으세요. 원산지는 실제로 만든 나라를 적어야 합니다. 쇼핑몰이 정한 물류를 쓰면 그쪽 서류가 먼저입니다.")


def save_page(html: str, name: str, root: Path | None = None) -> Path:
    path = _file(name, root, "html")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


# ---- the rules for doing it automatically ------------------------------------------------------------------------------------

AUTO_START = {"auto_confirm": False, "auto_hour": 10, "auto_most": 200_000}


def auto_rules(db=None) -> dict:
    seller = store.cache_get("settings:seller", {}, db)
    return {key: seller.get(key, value) for key, value in AUTO_START.items()}


def check_rules(on: bool, hour, most) -> dict:
    if not 0 <= int(hour or 0) <= 23:
        raise ValueError("시각은 0시부터 23시까지 넣어 주세요.")
    if not 0 < int(most or 0) <= 10_000_000:
        raise ValueError("한 주문 금액의 한도를 넣어 주세요.")
    return {"auto_confirm": bool(on), "auto_hour": int(hour or 0), "auto_most": int(most)}


def safe_to_confirm(db=None, most: int = 200_000) -> list[dict]:
    """New orders nobody needs to look at: known goods in stock, a full address, no alert and no loss."""
    trouble = {row["order_id"] for row in exceptions(db) if row["kind"] != "늦어지는 주문"}
    return [row for row in store.list_orders((NEW,), db=db) if row["order_id"] not in trouble and row["amount"] <= most]


def due(db=None, now: datetime | None = None) -> bool:
    """Once a day, at or after the chosen hour."""
    rules, now = auto_rules(db), now or datetime.now()
    return rules["auto_confirm"] and now.hour >= rules["auto_hour"] and store.cache_get("orders:auto_day", "", db) != str(now.date())


def sent_between(start: date, end: date, db=None) -> list[dict]:
    """Sent orders by the day they were sent, in the operator's own clock."""
    rows = []
    for row in store.list_orders((SHIPPED,), db=db):
        moment = row["shipped_at"] or row["updated_at"]
        try:
            stamp = datetime.fromisoformat(moment.replace("Z", "+00:00"))
            day = (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone().date()
        except ValueError:
            day = order_day(row)
        if start <= day <= end:
            rows.append({**row, "sent_on": day})
    return rows


def month(offset: int = 0, today: date | None = None) -> tuple[date, date]:
    """First and last day of this month, or of an earlier one."""
    first = (today or date.today()).replace(day=1)
    for _ in range(-offset):
        first = (first - timedelta(days=1)).replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
