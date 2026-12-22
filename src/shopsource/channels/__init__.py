"""Sales channels (malls) and the ways products are delivered to them.

The shared engine (collecting, pricing, queueing, reporting) knows nothing about a mall.
To support a new mall, write one module with its ``Route`` objects and list the channel in
``CHANNELS``; the runner, the price rules and the home screen pick it up from here.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..db import connect, init_db, utc_now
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
    routes: tuple[Route, ...] = field(default=())

    @property
    def ready(self) -> bool:
        return bool(self.routes)


CHANNELS: dict[str, Channel] = {channel.key: channel for channel in (
    Channel("shopify", "쇼피파이", "USD", "미국 손님에게 파는 내 샵", (
        Route("SPARK", "스파크센터", shopify.deliver_spark),
        Route("SHOPIFY_DRAFT", "쇼피파이 (비공개 초안)", shopify.deliver_draft, live=True, connected=shopify.is_connected),
    )),
    # Planned in roadmap order.  They have no routes yet, so nothing can be sent to them.
    Channel("smartstore", "스마트스토어", "KRW", "네이버에서 한국 손님에게 판매"),
    Channel("coupang", "쿠팡", "KRW", "쿠팡에서 한국 손님에게 판매"),
    Channel("ai_brokerage", "AI 공동중개몰", "KRW", "사업 방식을 먼저 정리한 뒤 연결"),
    Channel("shopee", "쇼피 역직구", "KRW", "해외 손님에게 판매, 나라별 돈 단위는 연결할 때 결정"),
    Channel("consignment", "건강식품·농수산물 위탁", "KRW", "공급처가 대신 보내 주는 판매"),
    Channel("danggeun", "당근 공동구매", "KRW", "동네 손님을 모아 함께 구매"),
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
    """Malls shown on the home screen: every working one plus those the operator added."""
    init_db(db)
    with connect(db) as con:
        added = con.execute("SELECT channel_key,label FROM sales_channels ORDER BY rowid").fetchall()
        shops = con.execute("SELECT store_id,profile_json FROM stores WHERE enabled=1").fetchall()
        sent = dict(con.execute("SELECT store_id,COUNT(*) FROM autopilot_shipments GROUP BY store_id").fetchall())
    counts: dict[str, list[int]] = {}
    for shop in shops:
        total = counts.setdefault(channel_of(json.loads(shop["profile_json"])), [0, 0])
        total[0] += 1
        total[1] += sent.get(shop["store_id"], 0)
    malls = [{"key": channel.key, "label": channel.label, "note": channel.note, "ready": True}
             for channel in CHANNELS.values() if channel.ready]
    for row in added:
        channel = CHANNELS.get(row["channel_key"])
        if channel is None or not channel.ready:
            malls.append({"key": row["channel_key"], "label": channel.label if channel else row["label"],
                          "note": channel.note if channel else "직접 추가한 쇼핑몰", "ready": False})
    return [{**mall, "shops": counts.get(mall["key"], [0, 0])[0], "products": counts.get(mall["key"], [0, 0])[1]}
            for mall in malls]


def addable_malls(db=None) -> dict[str, str]:
    shown = {mall["key"] for mall in list_malls(db)}
    return {channel.key: channel.label for channel in CHANNELS.values() if channel.key not in shown}


def add_mall(key: str = "", *, name: str = "", db=None) -> dict:
    """Put a planned mall, or one the operator names, on the home screen."""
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
        key = known or "custom_" + label.casefold()
    if any(mall["key"] == key for mall in malls):
        raise ValueError(f"이미 있는 쇼핑몰입니다: {label}")
    with connect(db) as con:
        con.execute("INSERT INTO sales_channels(channel_key,label,added_at) VALUES(?,?,?)", (key, label, utc_now()))
    return next(mall for mall in list_malls(db) if mall["key"] == key)


def remove_mall(key: str, db=None) -> None:
    """Take a not-yet-working mall off the home screen."""
    if key in CHANNELS and CHANNELS[key].ready:
        raise ValueError("사용 중인 쇼핑몰은 목록에서 뺄 수 없습니다.")
    init_db(db)
    with connect(db) as con:
        con.execute("DELETE FROM sales_channels WHERE channel_key=?", (key,))
