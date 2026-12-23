"""Sales channels (malls) and the ways products are delivered to them.

The shared engine (collecting, pricing, queueing, reporting) knows nothing about a mall.
To support a new mall, write one module with its ``Route`` objects and list the channel in
``CHANNELS``; the runner, the price rules and the home screen pick it up from here.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..db import connect, init_db, utc_now
from ..store_portfolio import store_metadata
from . import shopify

DEFAULT_CHANNEL = "shopify"


@dataclass(frozen=True)
class DeliveryContext:
    """What the runner lends to a route; a route never touches the runner itself."""
    db: Any = None
    package_root: Path | None = None
    datasets_root: Path | None = None
    publisher_factory: Callable | None = None


@dataclass(frozen=True)
class Route:
    key: str
    label: str
    deliver: Callable                       # (context, store_id, products, options) -> shopify.Delivery
    live: bool = False                      # writes to a real shop: needs consent and a price rule
    connected: Callable | None = None       # (store_id, db) -> bool, when a connection is required


@dataclass(frozen=True)
class Channel:
    key: str
    label: str
    currency: str
    note: str
    color: str = "#475569"                  # storefront colour; dark enough for white text
    stages: tuple[str, str, str, str] = ("상품 모으기", "가격 정하기", "올리기", "주문 처리")
    routes: tuple[Route, ...] = field(default=())
    on_street: bool = True                  # False: offered under "새 쇼핑몰 들이기" only
    desk: str = ""                          # how Korean goods are sold here: see DESKS

    @property
    def ready(self) -> bool:
        return bool(self.routes or self.desk)


# API: official connection.  SHEET: Excel in and out.  GROUP: group purchases.
# CONSIGN: a kind of goods with its own rules, sold through the other malls.
# BROKER: connecting suppliers with influencers for a commission.
API, SHEET, GROUP, CONSIGN, BROKER = "API", "SHEET", "GROUP", "CONSIGN", "BROKER"
_CONSIGNMENT = ("공급처 상품 고르기", "가격 정하기", "올리기", "공급처에 주문 넘기기")
_BROKER = ("업체와 상품 찾기", "인플루언서 찾기", "제안하고 합의하기", "팔고 정산하기")
_GROUP_BUY = ("상품 고르기", "가격 정하기", "사람 모으기", "마감하고 정산하기")
CHANNELS: dict[str, Channel] = {channel.key: channel for channel in (
    Channel("shopify", "쇼피파이", "USD", "미국 손님에게 파는 내 샵", "#0f766e", routes=(
        Route("SPARK", "스파크센터", shopify.deliver_spark),
        Route("SHOPIFY_DRAFT", "쇼피파이 (비공개 초안)", shopify.deliver_draft, live=True, connected=shopify.is_connected),
    )),
    Channel("shopee", "쇼피", "KRW", "해외 손님에게 파는 역직구", "#c2410c", desk=SHEET),
    Channel("qoo10", "큐텐 재팬", "KRW", "일본 손님에게 파는 역직구", "#b3261e", desk=SHEET),
    Channel("coupang", "쿠팡", "KRW", "쿠팡에서 한국 손님에게", "#b4134f", desk=API),
    Channel("smartstore", "스마트스토어", "KRW", "네이버에서 한국 손님에게", "#15803d", desk=API),
    Channel("ai_group", "AI 공동구매", "KRW", "업체와 인플루언서를 이어 주고 수수료", "#6d4ad6", _BROKER, desk=BROKER),
    Channel("health", "건강식품", "KRW", "공급처가 대신 보내는 위탁", "#1d5fbf", _CONSIGNMENT, desk=CONSIGN),
    Channel("beauty", "화장품", "KRW", "공급처가 대신 보내는 위탁", "#a3246f", _CONSIGNMENT, desk=CONSIGN),
    Channel("farm", "농수산물", "KRW", "산지에서 바로 보내는 위탁", "#8a5a0a", _CONSIGNMENT, desk=CONSIGN),
    Channel("danggeun", "당근 공동구매", "KRW", "동네 손님을 모아 함께", "#a8420f", _GROUP_BUY, on_street=False, desk=GROUP),
)}


def channel_of(profile: dict) -> str:
    """Profiles made before other malls existed carry no channel; they are Shopify shops."""
    return str(profile.get("sales_channel") or DEFAULT_CHANNEL)


def find_route(key: str) -> tuple[Channel, Route]:
    for channel in CHANNELS.values():
        for route in channel.routes:
            if route.key == key:
                return channel, route
    raise ValueError("보낼 곳을 고르세요.")


def route_labels() -> dict[str, str]:
    return {route.key: route.label for channel in CHANNELS.values() for route in channel.routes}


# ---- the operator's own list of malls -------------------------------------------------------

def list_malls(db=None) -> list[dict]:
    """Every mall on the street, in catalogue order, then the ones the operator added."""
    init_db(db)
    with connect(db) as con:
        added = {row["channel_key"]: row["label"] for row in
                 con.execute("SELECT channel_key,label FROM sales_channels ORDER BY rowid")}
        shops = con.execute("SELECT store_id,profile_json FROM stores WHERE enabled=1").fetchall()
        sent = dict(con.execute("SELECT store_id,COUNT(*) FROM autopilot_shipments GROUP BY store_id").fetchall())
    counts: dict[str, list[int]] = {}
    for shop in shops:
        if store_metadata(shop["store_id"]).get("role") == "GOLDEN_REFERENCE":
            continue  # kept as an example, never run
        total = counts.setdefault(channel_of(json.loads(shop["profile_json"])), [0, 0])
        total[0] += 1
        total[1] += sent.get(shop["store_id"], 0)
    street = [channel for channel in CHANNELS.values() if channel.on_street]
    fixed = {channel.key for channel in street}
    street += [CHANNELS.get(key) or Channel(key, label, "KRW", "직접 들인 쇼핑몰", desk=SHEET)
               for key, label in added.items() if key not in fixed]
    return [{"key": channel.key, "label": channel.label, "note": channel.note, "color": channel.color,
             "currency": channel.currency, "stages": list(channel.stages), "ready": channel.ready, "desk": channel.desk,
             "removable": channel.key not in fixed, "shops": counts.get(channel.key, [0, 0])[0],
             "products": counts.get(channel.key, [0, 0])[1]} for channel in street]


def addable_malls(db=None) -> dict[str, str]:
    shown = {mall["key"] for mall in list_malls(db)}
    return {channel.key: channel.label for channel in CHANNELS.values() if channel.key not in shown}


def add_mall(key: str = "", *, name: str = "", db=None) -> dict:
    """Give an optional mall, or one the operator names, a place on the street."""
    malls = list_malls(db)
    if key:
        if key not in CHANNELS:
            raise ValueError("목록에 없는 쇼핑몰입니다.")
        label = CHANNELS[key].label
    else:
        label = re.sub(r"\s+", " ", name).strip()
        if not 1 <= len(label) <= 40:
            raise ValueError("쇼핑몰 이름을 1~40자로 입력하세요.")
        known = next((item.key for item in CHANNELS.values() if item.label == label), None)
        key = known or "custom_" + hashlib.sha256(label.casefold().encode("utf-8")).hexdigest()[:10]
    if any(mall["key"] == key for mall in malls):
        raise ValueError(f"이미 있는 쇼핑몰입니다: {label}")
    with connect(db) as con:
        con.execute("INSERT INTO sales_channels(channel_key,label,added_at) VALUES(?,?,?)", (key, label, utc_now()))
    return next(mall for mall in list_malls(db) if mall["key"] == key)


def remove_mall(key: str, db=None) -> None:
    """Take a mall the operator added off the street."""
    if key in CHANNELS and CHANNELS[key].on_street:
        raise ValueError("기본 쇼핑몰은 뺄 수 없습니다.")
    init_db(db)
    with connect(db) as con:
        con.execute("DELETE FROM sales_channels WHERE channel_key=?", (key,))
