"""Printful's public catalogue: what a printed product costs and what would be left.

Only the catalogue is read, which needs no key (https://developers.printful.com/docs/).  Products for
a Shopify shop are made in Printful's own Shopify app, because its product API is for other stores.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import http, store
from .http import MallError

BASE = "https://api.printful.com/"
APP_PAGE, DOCS, TOKENS = "https://www.printful.com/integrations/shopify", "https://developers.printful.com/docs/", "https://developers.printful.com/tokens"
KEEP_HOURS = 24
# Shown first, because they are simple to print on and easy to compare.
GROUPS = {"T-Shirt": "티셔츠", "Mug": "머그컵", "Tote": "에코백", "Hoodie": "후드티", "Sweatshirt": "맨투맨", "Poster": "포스터", "Phone case": "휴대폰 케이스", "Sticker": "스티커", "Hat": "모자", "Blanket": "담요"}
START = {"price": 24.99, "ship": 4.99, "fee": 2.9, "fixed": 0.30, "ads": 0.0}


def _get(path: str, transport=None) -> dict:
    status, raw = (transport or http.send)("GET", BASE + path, {"User-Agent": "python", "Accept": "application/json"}, None)
    if status == 429:
        raise MallError("Printful이 잠시 쉬었다 하라고 합니다. 1분 뒤에 다시 눌러 주세요.")
    return http.decode(status, raw).get("result")


def _kept(key: str, load, db=None):
    saved = store.cache_get(key, {}, db)
    if saved and datetime.now() - datetime.fromisoformat(saved["at"]) < timedelta(hours=KEEP_HOURS):
        return saved["rows"]
    rows = load()
    store.cache_set(key, {"at": datetime.now().isoformat(timespec="seconds"), "rows": rows}, db)
    return rows


def catalog(db=None, transport=None) -> list[dict]:
    def load():
        rows = [{"id": row["id"], "name": str(row.get("title") or row.get("model") or ""), "type": str(row.get("type_name") or row.get("type") or ""), "brand": str(row.get("brand") or ""),
                 "image": str(row.get("image") or ""), "variants": int(row.get("variant_count") or 0), "days": row.get("avg_fulfillment_time")}
                for row in _get("products", transport) or [] if not row.get("is_discontinued")]
        if not rows:
            raise MallError("Printful 상품 목록을 읽지 못했습니다.")
        return rows
    return _kept("printful:catalog", load, db)


def choose(rows: list[dict], group: str = "", words: str = "") -> list[dict]:
    parts = [part for part in re.split(r"\s+", f"{group} {words}".casefold().replace("-", " ")) if part]
    fits = lambda row: all(part in f"{row['name']} {row['type']} {row['brand']}".casefold().replace("-", " ") for part in parts)
    return [row for row in rows if fits(row)]


def product(product_id: int, db=None, transport=None) -> dict:
    def load():
        data = _get(f"products/{int(product_id)}", transport) or {}
        about, variants = data.get("product") or {}, data.get("variants") or []
        prices = [float(row["price"]) for row in variants if row.get("price")]
        if not prices:
            raise MallError("이 상품의 값을 읽지 못했습니다.")
        return {"id": int(product_id), "name": str(about.get("title") or about.get("model") or ""), "days": about.get("avg_fulfillment_time"), "low": min(prices), "high": max(prices),
                "sizes": list(dict.fromkeys(str(row.get("size") or "") for row in variants if row.get("size")))[:20], "colors": len({row.get("color") for row in variants if row.get("color")}),
                "short": sum(1 for row in variants if row.get("in_stock") is False), "image": str(about.get("image") or ""), "currency": str(about.get("currency") or "USD"), "about": str(about.get("description") or "")[:1200]}
    return _kept(f"printful:{int(product_id)}", load, db)


def left(item: dict, price: float, ship: float, *, fee: float = 2.9, fixed: float = .3, ads: float = 0, ship_income: float = 0) -> dict:
    """Left from one sale at the cheapest and the dearest size."""
    if price <= 0 or min(ship, fee, fixed, ads, ship_income) < 0:
        raise ValueError("판매가는 0보다 크게, 나머지는 0 이상으로 넣어 주세요.")
    taken = (price + ship_income) * fee / 100 + fixed
    best, worst = (round(price + ship_income - cost - ship - taken - ads, 2) for cost in (item["low"], item["high"]))
    need = next((cents / 100 for cents in range(99, 50_000, 100) if cents / 100 - item["high"] - ship + ship_income - (cents / 100 + ship_income) * fee / 100 - fixed - ads >= cents / 100 * .25), None)
    return {"best": best, "worst": worst, "share": round(worst / price * 100, 1), "need": need}


def design_request(niche: str, buyer: str, item: str, brand: str = "") -> str:
    """A request for an AI chat; drawing happens in a tool the operator chooses."""
    if not niche.strip():
        raise ValueError("어떤 분야의 디자인인지 적어 주세요.")
    return "\n".join([f"Printful {item or '티셔츠'}에 인쇄할 디자인 아이디어가 필요합니다.", "", f"- 분야: {niche.strip()[:200]}", f"- 살 사람: {buyer.strip()[:200] or '[살 사람]'}", *([f"- 샵 이름: {brand.strip()[:60]}"] if brand.strip() else []), "", "[부탁]",
                      "1. 서로 다른 아이디어 10개를 표로 주세요: 영어 문구, 그림 설명, 색 두 가지, 사는 이유", "2. 그중 처음 시험할 3개를 고르고 이유를 한 줄씩 적어 주세요.", "3. 고른 3개마다 그림 AI에 넣을 영어 부탁 글을 써 주세요. 배경은 투명하거나 흰색, 글자는 크게, 선은 굵게 해 주세요.", "",
                      "[지킬 것]", "- 유명 상표, 캐릭터, 연예인, 노래 가사, 영화 대사, 스포츠 팀 이름을 쓰지 마세요.", "- 문구마다 이미 등록된 상표일 수 있는지 의심되면 [상표 확인]이라고 붙여 주세요."])


STEPS = ("쇼피파이 관리자에서 [앱]을 열고 Printful을 찾아 설치합니다. 설치할 때 권한을 읽고 승인합니다.",
         "Printful에서 상품을 고르고 디자인 파일을 올립니다. 인쇄할 자리와 크기를 화면에서 맞춥니다.",
         "여기서 계산한 판매가를 넣고 [Shopify로 보내기]를 누르면 상품과 사진이 샵에 올라갑니다.",
         "견본을 한 장 주문해 색과 크기를 직접 봅니다. 견본 값은 판매를 시작하기 전에 쓰는 돈입니다.",
         "주문이 오면 Printful이 만들어 손님에게 보냅니다. 상품값은 등록한 결제 수단에서 그때마다 빠져나갑니다.")
