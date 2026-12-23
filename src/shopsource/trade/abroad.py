"""The turn list for Shopee's product boost, and orders paid in foreign money.

Five products can be boosted every four hours; a person presses the button there.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import store
from .shopee import COUNTRIES, country_settings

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

def foreign_orders(rows: list[dict], shop: str, db=None) -> list[dict]:
    """Order files from abroad hold local money.  Won is worked out with the saved rate; the original stays."""
    if shop not in COUNTRIES:
        raise ValueError("어느 나라 샵의 주문인지 골라 주세요.")
    country = country_settings(db)[shop]
    currency, rate, label = country["currency"], country["rate"], country["label"]
    return [{**row, "shop": label, "currency": currency, "foreign_amount": row.get("exact_amount", row["amount"]), "rate": rate, "amount": round(row.get("exact_amount", row["amount"]) * rate)} for row in rows]
