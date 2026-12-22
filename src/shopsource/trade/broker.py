"""Group-buy brokerage: connect a supplier with an influencer, keep the promises, settle both sides.

A deal is one supplier product sold by one influencer for a few days.  The terms are copied into
the deal, so later edits to the product never change what was agreed.  Nothing is sent to anyone
and no money moves from here: the program writes texts to copy and keeps the books.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..db import connect, utc_now
from . import store
from .rules import STOP, WARN, Finding, claim_findings
from .sheets import read_rows
from .store import won

COMPANY, INFLUENCER = "COMPANY", "INFLUENCER"
ROLE_KO = {COMPANY: "업체", INFLUENCER: "인플루언서"}
CATEGORIES = ("육아", "주방·살림", "식품", "건강식품", "뷰티", "패션", "운동", "반려동물", "인테리어", "여행·취미", "기타")
FOOD_CATEGORIES = ("식품", "건강식품")

# Who takes the customer's payment decides who is the seller, so it decides the duties and the sums.
THEIRS, MINE = "THEIRS", "MINE"
MODES = {THEIRS: "업체 쇼핑몰에서 결제 (업체가 나에게 수수료를 줍니다)", MINE: "내 쇼핑몰에서 결제 (내가 업체에 상품값을 줍니다)"}

PERSON, GENERAL_TAX, SIMPLE_TAX = "PERSON", "GENERAL", "SIMPLE"
TAX_KO = {PERSON: "사업자 없음 (세금을 떼고 보냄)", GENERAL_TAX: "일반과세 사업자 (세금계산서)", SIMPLE_TAX: "간이과세 사업자 (세금계산서를 못 끊는 경우)"}
MY_TAX = {GENERAL_TAX: "일반과세 사업자", SIMPLE_TAX: "간이과세 사업자", "NONE": "아직 사업자등록 전"}

TALKING, AGREED, SETTLING, DONE, STOPPED = "TALKING", "AGREED", "SETTLING", "DONE", "STOPPED"
CHECKS = {
    "sample": "샘플을 직접 확인했습니다",
    "price": "다른 곳에서 더 싸게 팔지 않는지 확인했습니다",
    "stock": "업체가 준비한 수량과 보내는 날짜를 확인했습니다",
    "care": "문의, 교환, 반품을 누가 맡고 배송비를 누가 내는지 정했습니다",
    "company_written": "업체와 합의서를 글로 주고받았습니다",
    "influencer_written": "인플루언서와 합의서를 글로 주고받았습니다",
}
FOLLOW_UP_DAYS, MAX_CONTACTS = 3, 2
SELLING_RANK = 10                                         # a daily look, not something that holds up other work

SCHEMA = """
CREATE TABLE IF NOT EXISTS broker_partners (
    partner_id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    name TEXT NOT NULL,
    link TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '기타',
    followers INTEGER NOT NULL DEFAULT 0,
    reactions INTEGER NOT NULL DEFAULT 0,
    tax_type TEXT NOT NULL DEFAULT 'PERSON',
    memo TEXT NOT NULL DEFAULT '',
    refused INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS broker_offers (
    offer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES broker_partners(partner_id),
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '기타',
    link TEXT NOT NULL DEFAULT '',
    points TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL,
    normal_price INTEGER NOT NULL DEFAULT 0,
    price INTEGER NOT NULL,
    commission_percent REAL NOT NULL DEFAULT 0,
    supply_price INTEGER NOT NULL DEFAULT 0,
    ship_cost INTEGER NOT NULL DEFAULT 0,
    fee_percent REAL NOT NULL DEFAULT 0,
    influencer_percent REAL NOT NULL DEFAULT 0,
    vat_added INTEGER NOT NULL DEFAULT 0,
    tax_free INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS broker_deals (
    deal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    offer_id INTEGER NOT NULL REFERENCES broker_offers(offer_id),
    company_id INTEGER NOT NULL REFERENCES broker_partners(partner_id),
    influencer_id INTEGER NOT NULL REFERENCES broker_partners(partner_id),
    title TEXT NOT NULL,
    mode TEXT NOT NULL,
    normal_price INTEGER NOT NULL DEFAULT 0,
    price INTEGER NOT NULL,
    commission_percent REAL NOT NULL,
    supply_price INTEGER NOT NULL,
    ship_cost INTEGER NOT NULL,
    fee_percent REAL NOT NULL,
    influencer_percent REAL NOT NULL,
    vat_added INTEGER NOT NULL,
    tax_free INTEGER NOT NULL,
    start_on TEXT NOT NULL DEFAULT '',
    end_on TEXT NOT NULL DEFAULT '',
    settle_days INTEGER NOT NULL DEFAULT 14,
    stage TEXT NOT NULL,
    checks TEXT NOT NULL DEFAULT '',
    manual_count INTEGER,
    manual_refund INTEGER,
    extra_cost INTEGER NOT NULL DEFAULT 0,
    final_count INTEGER,
    final_orders INTEGER,
    final_sales INTEGER,
    final_tax TEXT,
    final_my_tax TEXT,
    settled_on TEXT NOT NULL DEFAULT '',
    company_on TEXT NOT NULL DEFAULT '',
    influencer_on TEXT NOT NULL DEFAULT '',
    withheld_percent REAL,
    tax_reported INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS broker_sales (
    deal_id INTEGER NOT NULL REFERENCES broker_deals(deal_id) ON DELETE CASCADE,
    line_id TEXT NOT NULL,
    order_no TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    cancelled INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(deal_id,line_id)
);
CREATE TABLE IF NOT EXISTS broker_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    partner_id INTEGER NOT NULL REFERENCES broker_partners(partner_id),
    deal_id INTEGER,
    kind TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    happened_on TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_broker_log ON broker_log(partner_id,happened_on);
"""
ADDED = (("broker_partners", "last_buy_on", "TEXT NOT NULL DEFAULT ''"), ("broker_partners", "buying_questions", "INTEGER NOT NULL DEFAULT 0"),
         ("broker_offers", "market_price", "INTEGER NOT NULL DEFAULT 0"), ("broker_offers", "facts", "TEXT NOT NULL DEFAULT ''"))
TERMS = ("mode", "normal_price", "price", "commission_percent", "supply_price", "ship_cost", "fee_percent", "influencer_percent", "vat_added", "tax_free")
SENT, ANSWERED, NOTE = "SENT", "ANSWERED", "NOTE"


def install(db=None) -> None:
    store.install(db)
    with connect(db) as con:
        con.executescript(SCHEMA)
        for table, column, kind in ADDED:  # databases made before these columns existed
            if column not in {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


def _percent(value, label: str, most: float = 90) -> float:
    try:
        number = float(str(value if value not in (None, "") else 0).replace("%", ""))
    except ValueError:
        raise ValueError(f"{label}에 숫자를 넣어 주세요.") from None
    if not 0 <= number <= most:
        raise ValueError(f"{label}은(는) 0에서 {most:g} 사이로 넣어 주세요.")
    return number


def _day(value, label: str) -> str:
    try:
        return date.fromisoformat(str(value or "")).isoformat()
    except ValueError:
        raise ValueError(f"{label}을(를) 골라 주세요.") from None


def _count(value, label: str) -> int:
    text = re.sub(r"[,\s명]", "", str(value if value is not None else ""))
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([만천kKmM]?)", text) if text else None
    if text and not match:
        raise ValueError(f"{label}에 숫자를 넣어 주세요: {text[:20]}")
    return round(float(match[1]) * {"만": 10_000, "천": 1_000, "k": 1_000, "m": 1_000_000}.get(match[2].lower(), 1)) if match else 0


# ---- companies and influencers -----------------------------------------------------------------------------

def _same_link(link: str) -> str:
    text = re.sub(r"^(?:https?://)?(?:www\.|m\.)?", "", link.strip().lower())
    text = re.sub(r"[?#].*$", "", text) if re.match(r"(?:instagram|tiktok|youtube)\.com/(?!watch)", text) else text
    return re.sub(r"^instagram\.com/", "@", text).strip("/")


def save_partner(values: dict, partner_id: int | None = None, db=None) -> int:
    install(db)
    current = get_partner(partner_id, db) if partner_id else {"link": "", "contact": "", "category": "기타", "followers": 0, "reactions": 0,
                                                              "tax_type": PERSON, "memo": "", "last_buy_on": "", "buying_questions": 0}
    merged = {**current, **values}
    name, link = " ".join(str(merged.get("name") or "").split())[:80], str(merged["link"] or "").strip()[:300]
    if merged.get("role") not in ROLE_KO:
        raise ValueError("업체인지 인플루언서인지 골라 주세요.")
    if not name:
        raise ValueError("이름을 넣어 주세요.")
    if merged["tax_type"] not in TAX_KO or merged["category"] not in CATEGORIES:
        raise ValueError("분야와 사업자 종류를 골라 주세요.")
    if link:
        twin = next((item for item in list_partners(merged["role"], db, hidden=True)
                     if item["partner_id"] != partner_id and item["link"] and _same_link(item["link"]) == _same_link(link)), None)
        if twin:
            raise ValueError(f"이미 있는 {ROLE_KO[merged['role']]}입니다: {twin['name']}" + (" (연락을 원하지 않는 곳)" if twin["refused"] else ""))
    row = (name, link, str(merged["contact"] or "").strip()[:200], merged["category"], _count(merged["followers"], "팔로워 수"),
           _count(merged["reactions"], "평균 반응 수"), merged["tax_type"], str(merged["memo"] or "")[:4000],
           _day(merged["last_buy_on"], "마지막 공동구매 날짜") if merged["last_buy_on"] else "", int(bool(merged["buying_questions"])), utc_now())
    with connect(db) as con:
        if partner_id:
            con.execute("""UPDATE broker_partners SET name=?,link=?,contact=?,category=?,followers=?,reactions=?,tax_type=?,memo=?,last_buy_on=?,buying_questions=?,updated_at=?,active=1
                WHERE partner_id=?""", (*row, partner_id))
            return partner_id
        return con.execute("""INSERT INTO broker_partners(name,link,contact,category,followers,reactions,tax_type,memo,last_buy_on,buying_questions,updated_at,created_at,role)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (*row, utc_now(), merged["role"])).lastrowid


def get_partner(partner_id: int, db=None) -> dict:
    with connect(db) as con:
        row = con.execute("SELECT * FROM broker_partners WHERE partner_id=?", (partner_id,)).fetchone()
    if row is None:
        raise ValueError("목록에서 찾지 못했습니다.")
    return dict(row)


def list_partners(role: str, db=None, *, hidden: bool = False) -> list[dict]:
    install(db)
    with connect(db) as con:
        rows = con.execute("""SELECT p.*,(SELECT MAX(happened_on) FROM broker_log l WHERE l.partner_id=p.partner_id AND kind='SENT') AS sent_on,
            (SELECT COUNT(*) FROM broker_log l WHERE l.partner_id=p.partner_id AND kind='SENT') AS sent,
            (SELECT COUNT(*) FROM broker_log l WHERE l.partner_id=p.partner_id AND kind='ANSWERED') AS answered
            FROM broker_partners p WHERE role=? AND (active=1 OR ?) ORDER BY refused,partner_id DESC""", (role, hidden)).fetchall()
    return [dict(row) for row in rows]


def hide_partner(partner_id: int, db=None) -> None:
    with connect(db) as con:
        con.execute("UPDATE broker_partners SET active=0,updated_at=? WHERE partner_id=?", (utc_now(), partner_id))


def set_refused(partner_id: int, refused: bool = True, db=None) -> None:
    """They asked not to be contacted: no text is written for them until the operator undoes this."""
    get_partner(partner_id, db)
    with connect(db) as con:
        con.execute("UPDATE broker_partners SET refused=?,updated_at=? WHERE partner_id=?", (int(refused), utc_now(), partner_id))
    add_log(partner_id, NOTE, "연락을 원하지 않음" if refused else "다시 연락할 수 있음", db=db)


PEOPLE_HEADINGS = {"name": ("이름", "계정", "계정명", "닉네임", "인플루언서", "업체", "업체명", "회사명", "브랜드"),
                   "link": ("주소", "링크", "계정주소", "url", "홈페이지", "인스타그램"), "contact": ("연락처", "이메일", "메일", "전화", "전화번호"),
                   "category": ("분야", "카테고리", "주제"), "followers": ("팔로워", "팔로워수", "구독자", "구독자수"),
                   "reactions": ("평균반응", "평균좋아요", "좋아요", "반응"), "memo": ("메모", "비고")}


def import_partners(role: str, data: bytes, filename: str, db=None) -> dict:
    install(db)
    stats = {"added": 0, "skipped": 0, "problems": []}
    names = {item["name"] for item in list_partners(role, db, hidden=True) if not item["link"]}
    for number, row in enumerate(read_rows(data, filename, PEOPLE_HEADINGS, ("name",)), 2):
        try:
            if not row["name"]:
                raise ValueError("이름이 없습니다.")
            if not row.get("link") and " ".join(row["name"].split()) in names:
                raise ValueError(f"이미 있는 이름입니다: {row['name']}")
            word = row.pop("category", "")
            category = next((item for item in CATEGORIES if word and (word in item or any(part in word for part in item.split("·")))), "기타")
            save_partner({**row, "role": role, "category": category}, db=db)
            names.add(" ".join(row["name"].split()))
            stats["added"] += 1
        except ValueError as exc:
            stats["skipped"] += 1
            stats["problems"].append(f"{number}번째 줄: {exc}")
    return stats


def add_log(partner_id: int, kind: str, text: str = "", deal_id: int | None = None, db=None, on: date | None = None) -> None:
    if kind == SENT and get_partner(partner_id, db)["refused"]:
        raise ValueError("연락을 원하지 않는다고 한 곳입니다.")
    with connect(db) as con:
        con.execute("INSERT INTO broker_log(partner_id,deal_id,kind,text,happened_on) VALUES(?,?,?,?,?)",
                    (partner_id, deal_id, kind, text.strip()[:2000], (on or date.today()).isoformat()))


def list_log(partner_id: int, db=None) -> list[dict]:
    with connect(db) as con:
        return [dict(row) for row in con.execute("SELECT * FROM broker_log WHERE partner_id=? ORDER BY log_id DESC LIMIT 100", (partner_id,))]


# ---- products offered by companies ----------------------------------------------------------------------------

def _terms(values: dict) -> dict:
    mode = values.get("mode")
    if mode not in MODES:
        raise ValueError("손님이 어디에서 결제하는지 골라 주세요.")
    terms = {"mode": mode, "normal_price": won(values.get("normal_price"), "평소 판매가"), "price": won(values.get("price"), "공동구매 가격"),
             "commission_percent": _percent(values.get("commission_percent"), "업체가 주는 수수료") if mode == THEIRS else 0,
             "supply_price": won(values.get("supply_price"), "공급가") if mode == MINE else 0,
             "ship_cost": won(values.get("ship_cost"), "배송비") if mode == MINE else 0,
             "fee_percent": _percent(values.get("fee_percent"), "결제 수수료", 30) if mode == MINE else 0,
             "influencer_percent": _percent(values.get("influencer_percent"), "인플루언서 수수료"),
             "vat_added": int(bool(values.get("vat_added"))), "tax_free": int(bool(values.get("tax_free")))}
    if not terms["price"]:
        raise ValueError("공동구매 가격을 넣어 주세요.")
    if mode == THEIRS and not terms["commission_percent"]:
        raise ValueError("업체가 주는 수수료를 넣어 주세요.")
    if mode == MINE and not terms["supply_price"]:
        raise ValueError("업체에 줄 공급가를 넣어 주세요.")
    return terms


def save_offer(values: dict, offer_id: int | None = None, db=None) -> int:
    install(db)
    current = get_offer(offer_id, db) if offer_id else {"category": "기타", "link": "", "points": "", "market_price": 0, "facts": ""}
    merged = {**current, **values}
    name = " ".join(str(merged.get("name") or "").split())[:200]
    if not name:
        raise ValueError("상품 이름을 넣어 주세요.")
    if not merged.get("company_id") or get_partner(merged["company_id"], db)["role"] != COMPANY:
        raise ValueError("어느 업체의 상품인지 골라 주세요.")
    if merged["category"] not in CATEGORIES:
        raise ValueError("분야를 골라 주세요.")
    row = {"company_id": merged["company_id"], "name": name, "category": merged["category"], "link": str(merged["link"] or "").strip()[:300],
           "points": str(merged["points"] or "").strip()[:4000], "market_price": won(merged["market_price"], "온라인 최저가"),
           "facts": ",".join(key for key in FACTS if key in merged["facts"]), **_terms(merged), "updated_at": utc_now()}
    with connect(db) as con:
        if offer_id:
            con.execute(f"UPDATE broker_offers SET {','.join(key + '=?' for key in row)} WHERE offer_id=?", (*row.values(), offer_id))
            return offer_id
        row["created_at"] = utc_now()
        return con.execute(f"INSERT INTO broker_offers({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values())).lastrowid


def get_offer(offer_id: int, db=None) -> dict:
    offer = next((item for item in list_offers(db, hidden=True) if item["offer_id"] == offer_id), None)
    if offer is None:
        raise ValueError("상품을 찾지 못했습니다.")
    return offer


def list_offers(db=None, *, hidden: bool = False) -> list[dict]:
    install(db)
    with connect(db) as con:
        return [dict(row) for row in con.execute("""SELECT o.*,p.name AS company FROM broker_offers o JOIN broker_partners p ON p.partner_id=o.company_id
            WHERE o.active=1 OR ? ORDER BY o.offer_id DESC""", (hidden,))]


def hide_offer(offer_id: int, db=None) -> None:
    with connect(db) as con:
        con.execute("UPDATE broker_offers SET active=0,updated_at=? WHERE offer_id=?", (utc_now(), offer_id))


# ---- money ----------------------------------------------------------------------------------------------------

def national_rate(on: date | None = None) -> float:
    """Income tax withheld from a person without a business, in percent.  Local tax is a tenth of it on top.

    3 % until 2026.  The bill passed on 2026-12-02 makes it 2 % for payments from 2027-01-01.
    """
    return 2.0 if (on or date.today()) >= date(2027, 1, 1) else 3.0


def withholding(amount: int, rate: float) -> int:
    income = int(round(amount * rate / 100, 4)) // 10 * 10
    return income + income // 10 // 10 * 10


def _with_vat(base: int, added: bool) -> tuple[int, int]:
    """(amount without VAT, VAT)"""
    if added:
        return base, round(base * 0.1)
    supply = round(base / 1.1)
    return supply, base - supply


def money(terms: dict, count: int, sales: int, orders: int, *, influencer_tax: str = PERSON, my_tax: str = GENERAL_TAX,
          extra_cost: int = 0, paid_on: date | None = None, rate: float | None = None) -> dict:
    """Who pays whom, and what is left for the broker before income tax."""
    general = my_tax == GENERAL_TAX
    result = {"count": count, "sales": sales, "orders": orders, "extra_cost": extra_cost}

    base = round(sales * terms["influencer_percent"] / 100)
    if influencer_tax == GENERAL_TAX:
        supply, vat = _with_vat(base, bool(terms["vat_added"]))
        held = 0
    else:
        supply, vat = base, 0
        held = withholding(base, national_rate(paid_on) if rate is None else rate) if influencer_tax == PERSON else 0
    result |= {"influencer_base": supply, "influencer_vat": vat, "withheld": held, "influencer_pay": supply + vat - held}

    if terms["mode"] == THEIRS:
        fee = round(sales * terms["commission_percent"] / 100)
        fee_base, fee_vat = _with_vat(fee, bool(terms["vat_added"])) if general else (fee, 0)
        influencer_cost = supply if general else supply + vat
        result |= {"company_base": fee_base, "company_vat": fee_vat, "company_total": fee_base + fee_vat, "goods": 0, "shipping": 0, "fee": 0,
                   "income": fee_base, "influencer_cost": influencer_cost, "vat_on_sales": 0, "profit": fee_base - influencer_cost - extra_cost}
    else:
        goods, shipping, fee = count * terms["supply_price"], orders * terms["ship_cost"], round(sales * terms["fee_percent"] / 100)
        taxed = general and not terms["tax_free"]  # VAT inside the price is not mine, and VAT I paid comes back
        net = (lambda value: round(value / 1.1)) if taxed else (lambda value: value)
        influencer_cost = supply if taxed else supply + vat
        result |= {"company_base": goods + shipping, "company_vat": 0, "company_total": goods + shipping, "goods": net(goods), "shipping": net(shipping),
                   "fee": net(fee), "income": net(sales), "influencer_cost": influencer_cost, "vat_on_sales": sales - net(sales),
                   "profit": net(sales) - net(goods) - net(shipping) - net(fee) - influencer_cost - extra_cost}
    return result


def preview(values: dict, count: int = 1, *, influencer_tax: str = PERSON, my_tax: str = GENERAL_TAX) -> dict:
    terms = _terms(values)
    return money(terms, count, count * terms["price"], count, influencer_tax=influencer_tax, my_tax=my_tax)


def terms_findings(values: dict, my_tax: str = GENERAL_TAX) -> list[Finding]:
    terms, found = _terms(values), []
    left = money(terms, 100, 100 * terms["price"], 100, my_tax=my_tax)
    if left["profit"] <= 0:
        found.append(Finding(STOP, "이 조건으로는 팔수록 손해입니다. 수수료나 가격을 다시 정해 주세요."))
    elif left["profit"] / left["sales"] < 0.05:
        found.append(Finding(WARN, "판매액의 5%도 안 남습니다. 샘플값, 반품, 세금까지 생각하면 거의 남지 않을 수 있습니다."))
    if not terms["influencer_percent"]:
        found.append(Finding(WARN, "인플루언서 수수료가 0%입니다."))
    if not terms["normal_price"]:
        found.append(Finding(WARN, "평소 판매가를 적어 두면 얼마나 싼지 제안 글에 넣을 수 있습니다. 실제로 팔던 가격만 적으세요."))
    elif terms["price"] >= terms["normal_price"]:
        found.append(Finding(WARN, "평소보다 싸지 않습니다. 공동구매로 살 이유가 있는지 확인하세요."))
    if terms["mode"] == MINE:
        found.append(Finding(WARN, "내 쇼핑몰에서 결제하면 내가 판매자입니다. 통신판매업 신고, 교환과 환불, 손님 문의가 모두 내 책임입니다."))
    return found


# ---- choosing a product ----------------------------------------------------------------------------------------

# What makes a product worth proposing, with its weight; a lower price than elsewhere adds up to 20 more.
FACTS = {"tried": ("내가 직접 써 봤거나 샘플을 확인했습니다", 15), "returns": ("사이즈나 색 때문에 반품이 많이 생기는 상품이 아닙니다", 15),
         "stock": ("업체가 준비한 수량과 보내는 날을 알려 줬습니다", 15), "proof": ("실제 구매 후기나 판매 기록이 있습니다", 15),
         "papers": ("필요한 인증이나 신고 서류를 받았습니다", 10), "show": ("짧은 영상으로 좋은 점을 보여 줄 수 있습니다", 10)}
GOOD_OFFER = 70


def offer_score(offer: dict) -> dict:
    """Points out of 100, what is still missing, and why it should wait."""
    have = [key for key in FACTS if key in (offer.get("facts") or "")]
    score, missing, hold = sum(FACTS[key][1] for key in have), [text for key, (text, _) in FACTS.items() if key not in have], ""
    if not offer["market_price"]:
        missing.insert(0, "온라인 최저가를 찾아 적기")
    elif offer["price"] >= offer["market_price"]:
        hold = f"온라인에서 {offer['market_price']:,}원에 살 수 있어 공동구매로 살 이유가 없습니다."
    else:
        score += 20 if offer["price"] <= offer["market_price"] * 0.9 else 10
    return {"score": score, "missing": missing, "hold": hold, "good": score >= GOOD_OFFER and not hold}


# ---- finding a fit ----------------------------------------------------------------------------------------------

def suggest(offer_id: int, db=None, today: date | None = None) -> list[dict]:
    """Influencers for one product, best fit first, each with the reasons in words."""
    offer, busy, today = get_offer(offer_id, db), {}, today or date.today()
    for deal in list_deals(db):
        if deal["stage"] not in (DONE, STOPPED):
            busy.setdefault(deal["influencer_id"], []).append(deal)
    result = []
    for person in list_partners(INFLUENCER, db):
        if person["refused"] or any(deal["offer_id"] == offer_id for deal in busy.get(person["partner_id"], [])):
            continue
        score, reasons = 0, []
        if person["category"] == offer["category"]:
            score += 50
            reasons.append("분야가 같습니다")
        elif person["category"] == "기타" or offer["category"] == "기타":
            score += 10
        else:
            reasons.append(f"분야가 다릅니다 ({person['category']})")
        if person["followers"] and person["reactions"]:
            share = person["reactions"] / person["followers"] * 100
            score += min(40, round(share * 10))
            reasons.append(f"글 하나에 팔로워의 {share:.1f}%가 반응합니다")
        else:
            reasons.append("팔로워와 반응 수를 적으면 더 정확합니다")
        since = (today - date.fromisoformat(person["last_buy_on"])).days if person["last_buy_on"] else None
        if since is not None and since <= 30:
            score += 25
            reasons.append("요즘 공동구매를 열고 있습니다")
        elif since is not None and since <= 120:
            score += 10
            reasons.append("넉 달 안에 공동구매를 연 적이 있습니다")
        if person["buying_questions"]:
            score += 15
            reasons.append("댓글에 구매 질문이 있습니다")
        if person["answered"]:
            score += 10
            reasons.append("전에 답을 준 적이 있습니다")
        if busy.get(person["partner_id"]):
            score -= 10
            reasons.append("지금 다른 공동구매를 함께하고 있습니다")
        result.append({**person, "score": score, "reasons": reasons})
    return sorted(result, key=lambda item: (-item["score"], -item["reactions"], item["partner_id"]))


# ---- deals ------------------------------------------------------------------------------------------------------------

def start_deal(offer_id: int, influencer_id: int, db=None) -> int:
    offer, person = get_offer(offer_id, db), get_partner(influencer_id, db)
    if person["role"] != INFLUENCER:
        raise ValueError("인플루언서를 골라 주세요.")
    if person["refused"] or get_partner(offer["company_id"], db)["refused"]:
        raise ValueError("연락을 원하지 않는다고 한 곳입니다.")
    row = {"offer_id": offer_id, "company_id": offer["company_id"], "influencer_id": influencer_id, "title": offer["name"],
           **{key: offer[key] for key in TERMS}, "stage": TALKING, "created_at": utc_now(), "updated_at": utc_now()}
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM broker_deals WHERE offer_id=? AND influencer_id=? AND stage NOT IN ('DONE','STOPPED')", (offer_id, influencer_id)).fetchone():
            raise ValueError("이 상품으로 이미 함께 진행하고 있습니다.")
        return con.execute(f"INSERT INTO broker_deals({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values())).lastrowid


def _phase(deal: dict, today: date) -> str:
    if deal["stage"] != AGREED:
        return {TALKING: "조건 맞추는 중", SETTLING: "정산 중", DONE: "끝남", STOPPED: "그만둠"}[deal["stage"]]
    if today < date.fromisoformat(deal["start_on"]):
        return f"시작 {(date.fromisoformat(deal['start_on']) - today).days}일 전"
    return "판매 중" if today <= date.fromisoformat(deal["end_on"]) else "판매 끝, 정산 전"


def list_deals(db=None, today: date | None = None) -> list[dict]:
    install(db)
    with connect(db) as con:
        rows = con.execute("""SELECT d.*,c.name AS company,i.name AS influencer,COALESCE(d.final_tax,i.tax_type) AS influencer_tax,o.category,o.points,o.link AS offer_link,
            (SELECT COUNT(*) FROM broker_log l WHERE l.deal_id=d.deal_id AND l.partner_id=d.influencer_id AND kind='SENT') AS sent,
            (SELECT MAX(happened_on) FROM broker_log l WHERE l.deal_id=d.deal_id AND l.partner_id=d.influencer_id AND kind='SENT') AS sent_on,
            (SELECT COUNT(*) FROM broker_log l WHERE l.deal_id=d.deal_id AND l.partner_id=d.influencer_id AND kind='ANSWERED') AS answered,
            (SELECT COUNT(*) FROM broker_sales s WHERE s.deal_id=d.deal_id) AS lines
            FROM broker_deals d JOIN broker_partners c ON c.partner_id=d.company_id JOIN broker_partners i ON i.partner_id=d.influencer_id
            JOIN broker_offers o USING(offer_id) ORDER BY d.stage IN ('DONE','STOPPED'),d.deal_id DESC""").fetchall()
    return [{**dict(row), "checks": [key for key in row["checks"].split(",") if key in CHECKS], "phase": _phase(dict(row), today or date.today())}
            for row in rows]


def get_deal(deal_id: int, db=None, today: date | None = None) -> dict:
    deal = next((item for item in list_deals(db, today) if item["deal_id"] == deal_id), None)
    if deal is None:
        raise ValueError("공동구매를 찾지 못했습니다.")
    return deal


def _write(deal_id: int, db, **values) -> None:
    with connect(db) as con:
        con.execute(f"UPDATE broker_deals SET {','.join(key + '=?' for key in values)},updated_at=? WHERE deal_id=?", (*values.values(), utc_now(), deal_id))


def save_deal(deal_id: int, values: dict, db=None) -> None:
    """Terms, dates and checks may change until both sides agreed."""
    deal = get_deal(deal_id, db)
    if deal["stage"] != TALKING:
        raise ValueError("합의한 조건은 바로 바꿀 수 없습니다. [조건 다시 맞추기]를 먼저 눌러 주세요.")
    merged = {**deal, **values}
    start = _day(merged["start_on"], "시작 날짜") if merged["start_on"] else ""
    end = _day(merged["end_on"], "끝나는 날짜") if merged["end_on"] else ""
    if start and end and end < start:
        raise ValueError("끝나는 날짜가 시작 날짜보다 빠릅니다.")
    days = int(merged["settle_days"] or 0)
    if not 0 <= days <= 120:
        raise ValueError("정산일은 끝난 뒤 0일에서 120일 사이로 넣어 주세요.")
    _write(deal_id, db, title=" ".join(str(merged["title"]).split())[:200] or deal["title"], **_terms(merged), start_on=start, end_on=end,
           settle_days=days, checks=",".join(key for key in CHECKS if key in merged["checks"]))


def deal_findings(deal_id: int, db=None, my_tax: str = GENERAL_TAX, today: date | None = None) -> list[Finding]:
    """What is still missing before the sale may start."""
    today = today or date.today()
    deal = get_deal(deal_id, db, today)
    found = [item for item in terms_findings(deal, my_tax)]
    if not deal["start_on"] or not deal["end_on"]:
        found.append(Finding(STOP, "시작 날짜와 끝나는 날짜를 정해 주세요."))
    elif deal["stage"] == TALKING and deal["end_on"] < today.isoformat():
        found.append(Finding(STOP, "끝나는 날짜가 이미 지났습니다."))
    else:
        for other in list_deals(db, today):
            if other["deal_id"] == deal_id or other["stage"] not in (TALKING, AGREED) or not other["start_on"] or not other["end_on"]:
                continue
            if other["start_on"] <= deal["end_on"] and deal["start_on"] <= other["end_on"]:
                if other["influencer_id"] == deal["influencer_id"]:
                    found.append(Finding(WARN, f"같은 기간에 {deal['influencer']}님의 다른 공동구매가 있습니다: {other['title']}"))
                elif other["offer_id"] == deal["offer_id"]:
                    found.append(Finding(WARN, f"같은 기간에 {other['influencer']}님도 이 상품을 팝니다. 가격이 다르면 다툼이 생깁니다."))
    left = [text for key, text in CHECKS.items() if key not in deal["checks"]]
    if left:
        found.append(Finding(STOP, f"아직 표시하지 않은 확인이 {len(left)}개 있습니다. 첫 번째: {left[0]}"))
    return found


def agree(deal_id: int, db=None, my_tax: str = GENERAL_TAX, today: date | None = None) -> None:
    deal = get_deal(deal_id, db, today)
    if deal["stage"] != TALKING:
        raise ValueError("이미 합의한 공동구매입니다.")
    stops = [item.text for item in deal_findings(deal_id, db, my_tax, today) if item.level == STOP]
    if stops:
        raise ValueError(" ".join(stops))
    _write(deal_id, db, stage=AGREED)


def reopen(deal_id: int, db=None) -> None:
    """Back one step, as long as no money changed hands.  Changed terms must be agreed in writing again."""
    deal = get_deal(deal_id, db)
    if deal["company_on"] or deal["influencer_on"]:
        raise ValueError("이미 돈이 오간 공동구매는 되돌릴 수 없습니다.")
    if deal["stage"] == SETTLING:
        _write(deal_id, db, stage=AGREED, final_count=None, final_orders=None, final_sales=None, final_tax=None, final_my_tax=None, settled_on="")
    elif deal["stage"] in (AGREED, STOPPED):
        _write(deal_id, db, stage=TALKING, checks=",".join(key for key in deal["checks"] if not key.endswith("_written")))
    else:
        raise ValueError("되돌릴 단계가 없습니다.")


def stop(deal_id: int, db=None) -> None:
    deal = get_deal(deal_id, db)
    if deal["stage"] not in (TALKING, AGREED):
        raise ValueError("정산을 시작한 공동구매는 그만둘 수 없습니다.")
    _write(deal_id, db, stage=STOPPED)


# ---- sales ------------------------------------------------------------------------------------------------------------

SALES_HEADINGS = {"order_no": ("주문번호", "상품주문번호", "주문상세번호", "ordersn"), "product_name": ("상품명", "품명", "제품명"),
                  "option_name": ("옵션", "옵션명", "옵션정보"), "quantity": ("수량", "주문수량"),
                  "amount": ("결제금액", "실결제금액", "최종결제금액", "판매금액", "주문금액", "총주문금액", "금액"),
                  "status": ("주문상태", "상태", "클레임상태", "취소반품상태", "처리상태"), "claim": ("클레임상태", "클레임", "취소여부", "취소반품상태")}


def _is_cancelled(text: str) -> bool:
    return bool(re.search(r"취소|반품|환불", text)) and not re.search(r"철회|거부|거절|불가|없음", text)


def read_sales(data: bytes, filename: str) -> list[dict]:
    """Order lines without any customer details; those columns are never read."""
    rows, seen = [], {}
    for number, row in enumerate(read_rows(data, filename, SALES_HEADINGS, ("order_no", "quantity")), 1):
        if not row["order_no"]:
            continue  # a total row at the bottom
        digits = re.sub(r"[^\d.]", "", row["quantity"])
        if not digits or float(digits) < 1:
            raise ValueError(f"{number}번째 주문의 수량이 알맞지 않습니다.")
        same = (row["order_no"], row.get("product_name", ""), row.get("option_name", ""))
        seen[same] = seen.get(same, 0) + 1
        amount = re.sub(r"[^\d.]", "", row.get("amount", ""))
        rows.append({"line_id": "|".join(same) + (f"|{seen[same]}" if seen[same] > 1 else ""), "order_no": row["order_no"],
                     "product_name": row.get("product_name", ""), "quantity": int(float(digits)), "amount": round(float(amount)) if amount else None,
                     "cancelled": _is_cancelled(row.get("status", "") + " " + row.get("claim", ""))})
    return rows


def add_sales(deal_id: int, rows: list[dict], db=None) -> dict:
    """Reading a newer file updates the same orders; nothing is counted twice."""
    deal = get_deal(deal_id, db)
    if deal["stage"] != AGREED:
        raise ValueError("조건을 합의했고 정산을 시작하지 않은 공동구매에만 판매 기록을 넣을 수 있습니다.")
    with connect(db) as con:
        con.execute("BEGIN IMMEDIATE")
        before = con.execute("SELECT COUNT(*) FROM broker_sales WHERE deal_id=?", (deal_id,)).fetchone()[0]
        for row in rows:
            amount = row["amount"] if row["amount"] is not None else row["quantity"] * deal["price"]
            con.execute("""INSERT INTO broker_sales(deal_id,line_id,order_no,quantity,amount,cancelled) VALUES(?,?,?,?,?,?) ON CONFLICT(deal_id,line_id)
                DO UPDATE SET quantity=excluded.quantity,amount=excluded.amount,cancelled=excluded.cancelled""",
                (deal_id, row["line_id"], row["order_no"], row["quantity"], amount, int(row["cancelled"])))
        after = con.execute("SELECT COUNT(*) FROM broker_sales WHERE deal_id=?", (deal_id,)).fetchone()[0]
    return {"new": after - before, "again": len(rows) - (after - before)}


def set_counts(deal_id: int, count: int | None, refund: int | None = 0, db=None) -> None:
    """Numbers typed by hand win over the file until they are cleared with ``None``."""
    if get_deal(deal_id, db)["stage"] != AGREED:
        raise ValueError("조건을 합의했고 정산을 시작하지 않은 공동구매에만 판매 기록을 넣을 수 있습니다.")
    if count is not None:
        count, refund = int(count), int(refund or 0)
        if not 0 <= refund <= count <= 1_000_000:
            raise ValueError("판 수량과 취소 수량을 확인해 주세요.")
    _write(deal_id, db, manual_count=count, manual_refund=refund if count is not None else None)


def sales_total(deal: dict, db=None) -> dict:
    with connect(db) as con:
        row = con.execute("""SELECT COALESCE(SUM(CASE WHEN cancelled=0 THEN quantity END),0) AS count,COALESCE(SUM(CASE WHEN cancelled=0 THEN amount END),0) AS sales,
            COUNT(DISTINCT CASE WHEN cancelled=0 THEN order_no END) AS orders,COALESCE(SUM(CASE WHEN cancelled=1 THEN quantity END),0) AS refunds
            FROM broker_sales WHERE deal_id=?""", (deal["deal_id"],)).fetchone()
    if deal["final_count"] is not None:
        return {"count": deal["final_count"], "sales": deal["final_sales"], "orders": deal["final_orders"], "refunds": None, "source": "정산을 확정한 숫자"}
    if deal["manual_count"] is not None:
        kept = deal["manual_count"] - deal["manual_refund"]
        return {"count": kept, "sales": kept * deal["price"], "orders": kept, "refunds": deal["manual_refund"], "source": "직접 적은 숫자"}
    return {**dict(row), "source": "주문 파일" if deal["lines"] else "아직 없음"}


# ---- settlement ---------------------------------------------------------------------------------------------------------

def settlement(deal_id: int, db=None, my_tax: str = GENERAL_TAX, today: date | None = None) -> dict:
    deal = get_deal(deal_id, db, today)
    total = sales_total(deal, db)
    paid_on = date.fromisoformat(deal["influencer_on"]) if deal["influencer_on"] else today
    rate = deal["withheld_percent"] if deal["withheld_percent"] is not None else national_rate(paid_on)
    result = money(deal, total["count"], total["sales"], total["orders"], influencer_tax=deal["influencer_tax"], my_tax=deal["final_my_tax"] or my_tax,
                   extra_cost=deal["extra_cost"], rate=rate)
    due = (date.fromisoformat(deal["end_on"]) + timedelta(days=deal["settle_days"])).isoformat() if deal["end_on"] else ""
    return {**result, "refunds": total["refunds"], "source": total["source"], "rate": rate, "due_on": due}


def settle(deal_id: int, db=None, extra_cost: int = 0, my_tax: str = GENERAL_TAX, today: date | None = None) -> None:
    """Freeze the sales numbers and tax kinds both sides are settled on."""
    deal = get_deal(deal_id, db, today)
    if deal["stage"] != AGREED:
        raise ValueError("조건을 합의한 공동구매만 정산할 수 있습니다.")
    if (today or date.today()).isoformat() <= deal["end_on"]:
        raise ValueError("판매가 끝난 다음 날부터 정산할 수 있습니다.")
    total = sales_total(deal, db)
    if total["source"] == "아직 없음":
        raise ValueError("판매 기록을 먼저 넣어 주세요.")
    _write(deal_id, db, stage=SETTLING, final_count=total["count"], final_orders=total["orders"], final_sales=total["sales"],
           final_tax=deal["influencer_tax"], final_my_tax=my_tax,
           extra_cost=won(extra_cost, "샘플값과 그 밖의 비용"), settled_on=(today or date.today()).isoformat())


def record_payment(deal_id: int, side: str, on: str, db=None, rate: float | None = None) -> None:
    """The operator moved or received the money in the bank and notes the day here."""
    deal, day = get_deal(deal_id, db), _day(on, "날짜")
    if deal["stage"] != SETTLING:
        raise ValueError("정산을 확정한 다음에 적을 수 있습니다.")
    if day > date.today().isoformat():
        raise ValueError("앞으로의 날짜는 적을 수 없습니다.")
    if side == INFLUENCER:
        if deal["influencer_on"]:
            raise ValueError("이미 보낸 것으로 적혀 있습니다.")
        person = deal["influencer_tax"] == PERSON
        values = {"influencer_on": day, "withheld_percent": (_percent(rate, "떼는 세금", 20) if rate is not None else national_rate(date.fromisoformat(day))) if person else None}
    else:
        if deal["company_on"]:
            raise ValueError("이미 적혀 있습니다.")
        values = {"company_on": day}
    _write(deal_id, db, **values)
    _finish(deal_id, db)


def report_tax(deal_id: int, db=None) -> None:
    _write(deal_id, db, tax_reported=1)
    _finish(deal_id, db)


def needs_tax_report(deal: dict) -> bool:
    return deal["influencer_tax"] == PERSON and bool(deal["influencer_on"]) and not deal["tax_reported"] and bool(deal["withheld_percent"])


def _finish(deal_id: int, db) -> None:
    deal = get_deal(deal_id, db)
    if deal["stage"] == SETTLING and deal["company_on"] and deal["influencer_on"] and not needs_tax_report(deal):
        _write(deal_id, db, stage=DONE)


def tax_due(paid_on: str) -> date:
    """Withheld tax is reported and paid by the 10th of the next month."""
    day = date.fromisoformat(paid_on)
    return date(day.year + (day.month == 12), day.month % 12 + 1, 10)


def statement(deal_id: int, side: str, db=None, my_tax: str = GENERAL_TAX) -> list[tuple[str, object]]:
    """The settlement sheet for one side.  Neither side sees what the other one gets."""
    deal, sums = get_deal(deal_id, db), settlement(deal_id, db, my_tax)
    rows = [("공동구매", deal["title"]), ("판매 기간", f"{deal['start_on']} ~ {deal['end_on']}"), ("판매 수량 (취소·반품 뺌)", sums["count"]),
            ("판매 금액 (취소·반품 뺌)", sums["sales"])]
    if side == INFLUENCER:
        rows += [("인플루언서", deal["influencer"]), ("수수료율", f"{deal['influencer_percent']:g}%"), ("수수료", sums["influencer_base"])]
        if sums["influencer_vat"]:
            rows.append(("부가가치세", sums["influencer_vat"]))
        if sums["withheld"]:
            rows.append((f"원천징수 ({sums['rate'] * 1.1:.1f}%, 지방소득세 포함)", -sums["withheld"]))
        return rows + [("보내 드릴 금액", sums["influencer_pay"])]
    rows.append(("업체", deal["company"]))
    if deal["mode"] == THEIRS:
        rows += [("중개 수수료율", f"{deal['commission_percent']:g}%"), ("중개 수수료", sums["company_base"])]
        if sums["company_vat"]:
            rows.append(("부가가치세", sums["company_vat"]))
        return rows + [("받을 금액", sums["company_total"]), ("받기로 한 날", sums["due_on"])]
    return rows + [("공급가 (1개)", deal["supply_price"]), ("상품값", sums["count"] * deal["supply_price"]),
                   ("배송비", sums["orders"] * deal["ship_cost"]), ("보내 드릴 금액", sums["company_total"]), ("보내기로 한 날", sums["due_on"])]


# ---- texts to copy ----------------------------------------------------------------------------------------------------------

def _sender(seller: dict | None) -> str:
    seller = seller or {}
    return seller.get("name") or "[내 이름이나 상호]"


def _may_write(partner: dict) -> None:
    if partner["refused"]:
        raise ValueError(f"{partner['name']}은(는) 연락을 원하지 않는다고 했습니다.")


def company_message(company_id: int, seller: dict | None = None, db=None, product: str = "") -> str:
    from . import starter
    company = get_partner(company_id, db)
    _may_write(company)
    known = {} if product else starter.find(company["link"]) or {}
    return "\n".join([
        f"안녕하세요, {company['name']} 담당자님. 공동구매를 연결하는 {_sender(seller)}입니다.", "",
        f"{known['hook']} 공동구매로 소개하고 싶은 상품은 {known['product']}입니다." if known else
        f"{product or '[상품 이름]'}을(를) 보고 연락드렸습니다. [이 상품이 좋았던 점 한 줄]", "",
        "저는 상품과 잘 맞는 인플루언서를 찾아 3~5일 동안 공동구매를 열어 드립니다. 팔린 만큼만 수수료를 받고, 미리 받는 비용은 없습니다.", "",
        "가능하시다면 아래 내용을 알려 주세요.", "1. 공동구매를 진행할 수 있는지", "2. 공동구매 가격과 판매 수수료(또는 공급가), 부가세 포함 여부",
        "3. 준비할 수 있는 수량과 보내는 데 걸리는 날", "4. 문의, 교환, 반품을 맡아 주시는지", "5. 샘플을 받을 수 있는지", "",
        "원하지 않으시면 편하게 말씀해 주세요. 다시 연락드리지 않겠습니다."])


def influencer_message(offer_id: int, influencer_id: int, seller: dict | None = None, db=None, personal: str = "") -> str:
    offer, person = get_offer(offer_id, db), get_partner(influencer_id, db)
    _may_write(person)
    cheaper = round((1 - offer["price"] / offer["normal_price"]) * 100) if offer["normal_price"] > offer["price"] else 0
    lines = [f"안녕하세요, {person['name']}님. 공동구매를 연결하는 {_sender(seller)}입니다.", "",
             personal.strip() or "[이 계정의 글을 보고 좋았던 점 한 줄. 직접 써야 답이 옵니다]", "",
             f"함께 소개하고 싶은 상품이 있어 연락드렸습니다: {offer['name']}"]
    lines += [f"- {line.strip(' -')}" for line in offer["points"].splitlines()[:5] if line.strip(" -")]
    lines.append(f"- 공동구매 가격 {offer['price']:,}원" + (f" (평소 {offer['normal_price']:,}원, {cheaper}% 할인)" if cheaper else ""))
    lines.append(f"- 판매 수수료 {offer['influencer_percent']:g}%" + (" (부가세 별도)" if offer["vat_added"] else ""))
    if offer["link"]:
        lines.append(f"- 상품 보기: {offer['link']}")
    lines += ["", "재고를 사 두실 필요가 없고, 배송은 업체가 맡습니다. 먼저 샘플을 써 보시고 마음에 드실 때만 정하시면 됩니다.",
              "관심 있으시면 가능한 날짜를 알려 주세요.", "", "원하지 않으시면 편하게 말씀해 주세요. 다시 연락드리지 않겠습니다."]
    return "\n".join(lines)


def reminder_message(deal_id: int, seller: dict | None = None, db=None) -> str:
    deal = get_deal(deal_id, db)
    _may_write(get_partner(deal["influencer_id"], db))
    return (f"안녕하세요, {deal['influencer']}님. {_sender(seller)}입니다.\n\n지난번에 보내 드린 {deal['title']} 공동구매 제안을 보셨는지 여쭤봅니다. "
            "궁금한 점이 있으시면 편하게 물어봐 주세요.\n\n이번에 어려우시면 답을 주지 않으셔도 괜찮습니다. 더 연락드리지 않겠습니다.")


def agreement(deal_id: int, side: str, seller: dict | None = None, db=None) -> str:
    """A plain summary of the terms for one side.  A starting point, not a reviewed contract."""
    deal, me = get_deal(deal_id, db), _sender(seller)
    vat = "부가세 별도" if deal["vat_added"] else "부가세 포함"
    lines = [f"[공동구매 합의서] {deal['title']}", "", f"1. 판매 기간: {deal['start_on'] or '[시작 날짜]'} ~ {deal['end_on'] or '[끝나는 날짜]'}",
             f"2. 판매 가격: {deal['price']:,}원"]
    base = "손님이 실제로 낸 돈에서 취소와 반품을 뺀 금액"
    if side == INFLUENCER:
        lines += [f"3. 수수료: {base}의 {deal['influencer_percent']:g}% ({vat})",
                  "   - 사업자가 없으시면 법에 정한 세금을 떼고 보내며, 일반과세 사업자이시면 세금계산서를 받습니다.",
                  f"4. 정산: 판매가 끝나고 {deal['settle_days'] + 3}일 안에 판매 수량과 금액을 알려 드리고 보냅니다.",
                  "5. 광고 표시: 사진이나 영상 안, 또는 글의 첫 부분에 ‘광고’와 ‘공동구매 수수료를 받음’을 눈에 띄게 적습니다.",
                  "6. 글 내용: 직접 써 본 사실만 적고, 확인되지 않은 효과나 최저가라는 말은 쓰지 않습니다.",
                  "7. 배송, 교환, 반품 문의: [맡는 곳과 연락처]", "8. 상품 품질이나 배송에 문제가 생기면 판매를 멈추고 서로 바로 알립니다.",
                  "9. 판매 기간 앞뒤 [7]일 동안 같은 종류의 다른 상품 공동구매는 미리 알립니다."]
    else:
        if deal["mode"] == THEIRS:
            lines += [f"3. 중개 수수료: {base}의 {deal['commission_percent']:g}% ({vat}). 인플루언서에게 주는 몫이 들어 있습니다.",
                      f"4. 정산: 판매가 끝나고 {deal['settle_days']}일 안에 주문 목록(주문번호, 수량, 금액, 취소 여부)과 함께 {me}에게 보냅니다."]
        else:
            lines += [f"3. 공급가: 1개 {deal['supply_price']:,}원, 배송비 {deal['ship_cost']:,}원 (부가세 포함)",
                      f"4. 정산: 판매가 끝나고 {deal['settle_days']}일 안에 {me}이(가) 상품값을 보냅니다."]
        lines += ["5. 준비 수량: [수량]개. 모자라면 바로 알리고 판매를 멈춥니다.", "6. 배송: 주문 다음 날부터 [2]일 안에 보내고 송장번호를 알려 줍니다.",
                  "7. 문의, 교환, 반품: [맡는 곳과 연락처]. 상품 잘못이면 배송비는 업체가 냅니다.",
                  "8. 가격: 판매 기간에는 다른 곳에서 더 싸게 팔지 않습니다.", "9. 상품에 필요한 인증, 신고, 표시 내용과 사진 사용 권한은 업체가 확인하고 자료를 보냅니다.",
                  "10. 정산이 늦어지면 늦은 날만큼 법에 정한 이자를 더합니다."]
    return "\n".join(lines + ["", f"{me} · {deal['influencer'] if side == INFLUENCER else deal['company']}", "위 내용에 동의하시면 ‘동의합니다’라고 답해 주세요. 이 대화를 서로 보관합니다."])


def notice(deal_id: int, db=None) -> str:
    """A post for the influencer.  The disclosure is the first line, in Korean, and says what is received."""
    deal = get_deal(deal_id, db)
    days = f"{date.fromisoformat(deal['start_on']):%m월 %d일} ~ {date.fromisoformat(deal['end_on']):%m월 %d일}" if deal["start_on"] and deal["end_on"] else "[판매 기간]"
    lines = ["광고 | 공동구매 (판매 수수료를 받습니다)", "", deal["title"], "", "[직접 써 본 느낌을 사실대로 적어 주세요]", ""]
    lines += [f"- {line.strip(' -')}" for line in deal["points"].splitlines()[:6] if line.strip(" -")]
    lines += ["", f"가격: {deal['price']:,}원" + (f" (평소 {deal['normal_price']:,}원)" if deal["normal_price"] > deal["price"] else ""), f"기간: {days}",
              "주문: [주문 링크]", f"판매자: {deal['company'] if deal['mode'] == THEIRS else '[내 상호]'}", "배송, 교환, 반품 문의: [연락처]"]
    return "\n".join(lines)


def notice_findings(text: str, food: bool) -> list[Finding]:
    found, first = [], "\n".join([line for line in text.splitlines() if line.strip()][:2])
    if not re.search(r"광고|공동\s*구매|수수료\s*(?:를|을)?\s*(?:지급|받)|수익\s*(?:일부|배분)", first):
        found.append(Finding(STOP, "글의 첫 부분에 ‘광고’나 ‘공동구매 수수료를 받음’을 적어야 합니다. ‘더보기’를 눌러야 보이면 안 됩니다."))
    vague = re.search(r"내돈내산|체험단|서포터즈|소정의|(?<![A-Za-z])(?:AD|PR|Sponsor(?:ed)?|Collabo?)(?![A-Za-z])|받을 수 있(?:음|습니다)", text)
    if vague:
        found.append(Finding(STOP, f"광고라는 사실을 흐리는 말입니다: “{vague.group()}”. ‘광고’처럼 분명한 한국어로 적어 주세요."))
    lowest = re.search(r"최저가|역대급|국내\s*1위|유일", text)
    if lowest:
        found.append(Finding(WARN, f"증명할 자료가 없으면 쓰지 마세요: “{lowest.group()}”"))
    return found + claim_findings(text, food)


def ai_request(offer_id: int, db=None) -> str:
    """Something to paste into any AI chat.  It holds product facts only, never a person's details."""
    offer = get_offer(offer_id, db)
    return "\n".join(["아래 상품의 공동구매를 인플루언서에게 제안하려고 합니다.", "1) 이 상품에 맞는 인스타그램 계정의 특징과 찾아볼 검색어 10개",
                      "2) 첫 문장 후보 5개 (칭찬만 하지 말고 그 계정의 글과 상품을 잇는 문장)", "3) 인플루언서가 물어볼 만한 질문 7개와 답을 준비할 때 업체에 확인할 것",
                      "을 쉬운 한국어로 써 주세요. 아래에 없는 효과나 숫자는 지어내지 마세요.", "", f"상품: {offer['name']}", f"분야: {offer['category']}",
                      f"공동구매 가격: {offer['price']:,}원", *(["평소 가격: " + f"{offer['normal_price']:,}원"] if offer["normal_price"] else []), "특징:",
                      offer["points"] or "(아직 적지 않음)"])


# ---- what to do today ------------------------------------------------------------------------------------------------------------

AGAIN_FROM, AGAIN_UNTIL = 30, 90                          # days after a sale to ask for another round


def _may_repeat(deal: dict, deals: list[dict], refused: set[int], today: date) -> bool:
    """It sold, some weeks passed, and nobody has started the next round yet."""
    return (deal["stage"] == DONE and bool(deal["final_count"]) and AGAIN_FROM <= (today - date.fromisoformat(deal["end_on"])).days <= AGAIN_UNTIL
            and not {deal["company_id"], deal["influencer_id"]} & refused
            and not any(other["deal_id"] > deal["deal_id"] and (other["offer_id"], other["influencer_id"]) == (deal["offer_id"], deal["influencer_id"]) for other in deals))


def todo(db=None, today: date | None = None) -> list[dict]:
    """The operator's list for today, most urgent first."""
    today = today or date.today()
    items, deals = [], list_deals(db, today)
    refused = {item["partner_id"] for role in ROLE_KO for item in list_partners(role, db, hidden=True) if item["refused"]}

    def add(rank: int, text: str, why: str, deal: dict):
        items.append({"rank": rank, "text": text, "why": why, "deal_id": deal["deal_id"], "title": deal["title"]})

    for deal in deals:
        name = deal["influencer"]
        if _may_repeat(deal, deals, refused, today):
            add(35, f"{name}님과 다시 열기", f"지난번에 {deal['final_count']:,}개 팔렸습니다. 새 사람을 찾는 것보다 빠릅니다.", deal)
        if deal["stage"] == TALKING:
            if not deal["sent"]:
                add(50, f"{name}님에게 제안 보내기", "제안 글을 복사해서 직접 보냅니다.", deal)
            elif not deal["answered"]:
                waited = (today - date.fromisoformat(deal["sent_on"])).days
                if waited >= FOLLOW_UP_DAYS and deal["sent"] < MAX_CONTACTS:
                    add(40, f"{name}님에게 한 번 더 물어보기", f"보낸 지 {waited}일이 지났습니다. 두 번까지만 연락합니다.", deal)
                elif waited >= FOLLOW_UP_DAYS:
                    add(60, f"{name}님 제안 정리하기", "두 번 연락했지만 답이 없습니다. 그만두고 다른 분을 찾아보세요.", deal)
            else:
                add(30, f"{name}님과 조건 맞추기", "날짜와 확인할 것을 채우고 합의서를 주고받습니다.", deal)
        elif deal["stage"] == AGREED:
            start, end = date.fromisoformat(deal["start_on"]), date.fromisoformat(deal["end_on"])
            if today < start <= today + timedelta(days=3):
                add(15, f"{(start - today).days}일 뒤 시작합니다", "주문 링크, 가격, 재고, 글의 광고 표시를 마지막으로 확인합니다.", deal)
            elif start <= today <= end:
                add(SELLING_RANK, "판매 중입니다", "재고와 손님 문의를 하루에 한 번 확인합니다." + (" 오늘 끝납니다." if today == end else ""), deal)
            elif today > end:
                add(12, "판매 기록 넣고 정산하기", "업체에서 주문 목록을 받아 넣습니다. 취소와 반품이 끝났는지 물어보세요.", deal)
        elif deal["stage"] == SETTLING:
            due = date.fromisoformat(deal["end_on"]) + timedelta(days=deal["settle_days"])
            if not deal["company_on"]:
                late = (today - due).days
                verb = "받을 돈" if deal["mode"] == THEIRS else "보낼 상품값"
                add(5 if late > 0 else 20, f"{deal['company']} {verb} 확인하기",
                    f"약속한 날이 {late}일 지났습니다. " + ("금액과 날짜를 적어 글로 요청하세요." if deal["mode"] == THEIRS else "바로 보내고 업체에 알려 주세요.") if late > 0 else f"약속한 날은 {due:%m월 %d일}입니다.", deal)
            if not deal["influencer_on"] and (deal["company_on"] or deal["mode"] == MINE):
                add(8, f"{name}님에게 수수료 보내기", "정산서를 먼저 보내고 금액을 서로 확인합니다.", deal)
            if needs_tax_report(deal):
                last = tax_due(deal["influencer_on"])
                add(3 if today > last else 7, "뗀 세금 신고하고 내기", f"{last:%m월 %d일}까지 홈택스와 위택스에서 합니다. 간이지급명세서는 같은 달 말일까지입니다.", deal)
    return sorted(items, key=lambda item: item["rank"])


def _day_number(partners: list[dict], today: date | None) -> int:
    """How many days ago the first partner was written down, counting that day as 1."""
    first = min((item["created_at"][:10] for item in partners), default="")
    return max(1, ((today or date.today()) - date.fromisoformat(first)).days + 1) if first else 1


def glance(db=None, today: date | None = None) -> dict:
    """Numbers for the storefront and the first screen."""
    deals = list_deals(db, today)
    open_deals = [deal for deal in deals if deal["stage"] not in (DONE, STOPPED)]
    tasks, companies, people = todo(db, today), list_partners(COMPANY, db), list_partners(INFLUENCER, db)
    return {"open": len(open_deals), "selling": sum(deal["phase"] == "판매 중" for deal in deals), "todo": len(tasks),
            "urgent": next((item for item in tasks if item["rank"] <= 15 and item["rank"] != SELLING_RANK), None), "companies": len(companies), "offers": len(list_offers(db)),
            "asked": sum(bool(item["sent"]) for item in companies), "day": _day_number(companies + people, today),
            "influencers": len(people), "sent": sum(bool(deal["sent"]) for deal in deals),
            "agreed": sum(deal["stage"] in (AGREED, SETTLING, DONE) for deal in deals), "settled": sum(deal["stage"] in (SETTLING, DONE) for deal in deals),
            "done": sum(deal["stage"] == DONE for deal in deals)}


# The road for the first month: (key, title, what to do, where to click, how many, by which day)
STEPS = (
    ("me", "내 정보 적기", "상호나 이름, 사업자 종류를 적습니다. 계속해서 돈을 벌 생각이면 사업자등록이 먼저입니다.", "me", 1, 1),
    ("asked", "업체 열 곳에 물어보기", "골라 둔 업체 10곳을 목록에 넣고 위에서부터 물어보세요. 한 곳만 물으면 답이 없을 때 멈추게 됩니다.", "companies", 10, 7),
    ("offers", "상품과 조건 적기", "업체가 알려 준 가격과 수수료를 적으면 얼마가 남는지 바로 계산합니다. 점수가 70점이 넘는 상품을 고르세요.", "companies", 1, 10),
    ("influencers", "인플루언서 스무 명 찾기", "지금 공동구매를 여는 계정, 댓글에 구매 질문이 있는 계정부터 적습니다.", "influencers", 20, 14),
    ("sent", "제안 스무 번 보내기", "한 사람씩 첫 줄을 고쳐 직접 보냅니다. 답이 없으면 3일 뒤 한 번만 더 묻습니다.", "deals", 20, 20),
    ("agreed", "글로 합의하기", "가격, 수수료, 정산일, 반품 맡는 곳을 적어 양쪽의 ‘동의합니다’를 받습니다.", "deals", 1, 25),
    ("settled", "팔고 정산하기", "업체의 주문 목록을 넣으면 받을 돈과 보낼 돈, 떼는 세금을 계산합니다. 정산은 보통 한 달을 넘깁니다.", "deals", 1, 50),
)


def road(numbers: dict, my_info: bool) -> list[dict]:
    """The steps with what is finished; the first unfinished one is where to go now.

    Finding and proposing are only the way to an agreement, so one agreement finishes them all.
    """
    counts, steps, here = {**numbers, "me": int(my_info)}, [], False
    for key, title, text, place, need, by in STEPS:
        done = counts[key] >= need or (key in ("asked", "offers", "influencers", "sent") and counts["agreed"] > 0)
        left, days = need - counts[key], max(1, by - counts["day"] + 1)
        steps.append({"key": key, "title": title, "text": text, "place": place, "done": done, "now": not done and not here, "by": by,
                      "count": f"{counts[key]}/{need}" if need > 1 and not done else "", "today": -(-left // days) if need > 1 and not done else 0})
        here = here or not done
    return steps
