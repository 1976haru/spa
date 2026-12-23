"""Qoo10 Japan prices and table, and the turn list for Shopee's product boost.

Qoo10 has a seller API, but its terms and documents could not be read without a seller account,
so goods go out as a table.  The fee is the 10 % shown on Qoo10's own fee page for most fashion and
beauty goods (https://www.qoo10.jp/gmkt.inc/Popup/PopupGoodsCategoryFee.aspx); others differ.
Shopee: five products can be boosted every four hours; a person presses the button there.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from ..paths import EXPORT_DIR
from ..pricing import channel_scope, get_policy
from . import collect, store
from .detail import facts
from .rules import blocked, goods_findings
from .sheets import write_xlsx
from .shopee import COUNTRIES, country_settings, local_price

QOO10 = "qoo10"
FEE_PAGE = "https://www.qoo10.jp/gmkt.inc/Popup/PopupGoodsCategoryFee.aspx"
START = {"rate": 0.0, "shipping": 0, "commission": 10.0, "payment": 0.0, "other": 2.0, "step": "10"}
EVENTS = "큐텐의 큰 할인 행사(메가와리)는 해마다 네 번쯤 열립니다. 지난 행사는 2~3월, 5~6월, 8~9월, 11월이었습니다. 정확한 날짜와 신청 마감은 QSM 공지에서 확인하세요."


def japan_settings(db=None) -> dict:
    return {**START, **store.cache_get("qoo10:japan", {}, db)}


def save_japan(values: dict, db=None) -> dict:
    clean = {key: float(values.get(key) or 0) for key in ("rate", "shipping", "commission", "payment", "other")}
    if min(clean.values()) < 0 or clean["commission"] + clean["payment"] + clean["other"] > 60:
        raise ValueError("환율, 배송비, 수수료를 확인해 주세요.")
    store.cache_set("qoo10:japan", clean, db)
    return japan_settings(db)


def fetch_yen(db=None, transport=None) -> float:
    return collect.exchange("JPY", db, transport)


def yen(goods: dict, db=None) -> int | None:
    policy = get_policy(channel_scope(QOO10), currency="KRW", channel=QOO10, db=db)
    price = local_price(goods, japan_settings(db), policy) if policy else None
    return int(price) if price else None


def japan_table(goods_ids: list[int], db=None, root: Path | None = None) -> dict:
    settings = japan_settings(db)
    if not settings["rate"] or not settings["shipping"]:
        raise ValueError("엔 환율과 일본 배송비를 먼저 저장해 주세요.")
    rows, skipped = [], []
    for goods_id in goods_ids:
        goods = store.get_goods(goods_id, db)
        stop = blocked(goods_findings(goods, QOO10, store.cache_get("settings:seller", {}, db), db))
        price = yen(goods, db)
        if stop or not price:
            skipped.append(f"{goods['name']}: {stop or '큐텐 가격 규칙을 먼저 저장해 주세요.'}")
            continue
        extra = goods["extra"]
        rows.append([store.goods_code(goods), extra["name_ja"], price, store.sellable(goods), float(extra["weight_kg"]), extra.get("origin", ""), "\n".join(f"{label}: {value}" for label, value in facts(goods)),
                     goods["name"], *(goods["images"] + [""] * 5)[:5]])
    if not rows:
        return {"file": None, "count": 0, "skipped": skipped}
    path = (root or EXPORT_DIR / QOO10) / f"큐텐_상품표_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx"
    write_xlsx(path, ["販売者商品コード", "商品名", "販売価格 (円)", "在庫数量", "重さ (kg)", "원산지 (일본어로 옮기세요)", "상품 정보 (번역해서 쓰세요)", "우리말 이름", *(f"画像 {number}" for number in range(1, 6))], rows, title="큐텐 상품표",
               notes=["QSM에서 받은 대량등록 양식에 옮겨 붙이는 표입니다. 양식의 칸 이름은 QSM 것이 기준입니다.", "수수료는 시작 값입니다. 상품 분류의 요율을 QSM에서 확인하세요.", EVENTS])
    return {"file": path, "count": len(rows), "skipped": skipped}


def japanese_request(goods: dict) -> str:
    lines = [f"- {label}: {value}" for label, value in facts(goods)]
    return "\n".join(["큐텐 재팬에 올릴 상품 이름과 설명이 필요합니다.", "", "[상품 정보]", *lines, *([f"- 지금 있는 설명: {goods['description'][:1500]}"] if goods["description"] else []), "", "[부탁]",
                      "1. 일본어 상품 이름 세 가지. 50자 안쪽으로, 무엇인지, 특징, 크기 순서로 써 주세요.", "2. 일본어 상품 설명. 짧은 문장으로 쓰고 줄마다 한국어 뜻을 붙여 주세요.", "3. 일본 손님이 찾을 검색어 10개", "",
                      "[지킬 것]", "- 위에 없는 재질, 효과, 인증을 더하지 마세요. 모르면 [확인 필요]라고 쓰세요.", "- 最高, 日本一, 100% 같은 말은 쓰지 마세요.", "- 화장품이면 치료나 미백 효과를 말하지 마세요."])


# ---- Shopee boost -------------------------------------------------------------------------------------------------------------

BOOST_COUNT, BOOST_HOURS = 5, 4
BOOST_SOURCE = "https://www.bigseller.com/blog/articleDetails/2091/how-to-increase-your-competiton-on-shopee-by-product-boosting.htm"


def _boosts(db=None) -> dict:
    return store.cache_get("shopee:boost", {}, db)


def boost_plan(shop: str, db=None, now: datetime | None = None) -> dict:
    """The next five products for one country's shop: in stock, longest without a turn first."""
    if shop not in COUNTRIES:
        raise ValueError("나라를 골라 주세요.")
    now, seen = now or datetime.now(), _boosts(db).get(shop, {})
    turns = seen.get("turns", {})
    goods = [item for item in store.list_goods(db=db) if store.sellable(item) and item["extra"].get("name_en")]
    goods.sort(key=lambda item: (turns.get(str(item["goods_id"]), ""), -store.sellable(item), item["goods_id"]))
    last = datetime.fromisoformat(seen["last"]) if seen.get("last") else None
    ready_at = last + timedelta(hours=BOOST_HOURS) if last else now
    return {"goods": goods[:BOOST_COUNT], "all": len(goods), "ready": now >= ready_at, "ready_at": ready_at, "last": last, "current": seen.get("names", [])}


def boosted(shop: str, goods_ids: list[int], db=None, now: datetime | None = None) -> datetime:
    if not goods_ids or len(goods_ids) > BOOST_COUNT:
        raise ValueError(f"한 번에 {BOOST_COUNT}개까지 끌어올릴 수 있습니다.")
    now, everything = now or datetime.now(), _boosts(db)
    seen = everything.get(shop, {})
    stamp = now.isoformat(timespec="seconds")
    everything[shop] = {"last": stamp, "turns": {**seen.get("turns", {}), **{str(number): stamp for number in goods_ids}}, "names": [store.get_goods(number, db)["name"] for number in goods_ids]}
    store.cache_set("shopee:boost", everything, db)
    return now + timedelta(hours=BOOST_HOURS)


def boost_due(db=None, now: datetime | None = None) -> list[str]:
    """Shops whose next turn has come, only where the list is in use and it is a waking hour."""
    now = now or datetime.now()
    if not 8 <= now.hour < 23:
        return []
    return [COUNTRIES[shop][0] for shop, row in _boosts(db).items() if row.get("last") and timedelta(hours=BOOST_HOURS) <= now - datetime.fromisoformat(row["last"]) < timedelta(days=3)]


# ---- orders in foreign money ---------------------------------------------------------------------------------------------------------

def foreign_orders(rows: list[dict], channel: str, shop: str, db=None) -> list[dict]:
    """Order files from abroad hold local money.  Won is worked out with the saved rate; the original stays."""
    if channel == QOO10:
        currency, rate, label = "JPY", japan_settings(db)["rate"], shop or "일본"
    else:
        if shop not in COUNTRIES:
            raise ValueError("어느 나라 샵의 주문인지 골라 주세요.")
        country = country_settings(db)[shop]
        currency, rate, label = country["currency"], country["rate"], country["label"]
    return [{**row, "shop": label, "currency": currency, "foreign_amount": row.get("exact_amount", row["amount"]), "rate": rate, "amount": round(row.get("exact_amount", row["amount"]) * rate)} for row in rows]
