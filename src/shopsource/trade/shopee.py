"""Shopee prices per country and the table used to fill Shopee's own upload form.

The fee figures are starting points copied from a seller guide, not an official price list:
https://www.acsell.ai/blog/guides/shopee-fees (July 2026).  The operator can change each one.
"""
from __future__ import annotations

import json
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from ..paths import EXPORT_DIR
from ..pricing import channel_scope, get_policy
from . import http, store
from .detail import facts
from .http import MallError
from .rules import blocked, goods_findings
from .sheets import write_xlsx

# commission %, payment %, other %, smallest price step
COUNTRIES = {
    "SG": ("싱가포르", "SGD", 15.35, 3.0, 5.8, "0.1"), "MY": ("말레이시아", "MYR", 14.22, 3.78, 5.0, "0.1"),
    "TH": ("태국", "THB", 15.35, 3.0, 5.0, "1"), "VN": ("베트남", "VND", 13.64, 4.91, 5.0, "1000"),
    "PH": ("필리핀", "PHP", 9.01, 2.24, 0.0, "1"), "TW": ("대만", "TWD", 12.35, 2.0, 0.0, "1"),
    "BR": ("브라질", "BRL", 7.35, 2.0, 0.0, "0.1"), "MX": ("멕시코", "MXN", 15.35, 2.0, 0.0, "1")}
RATE_URL = "https://open.er-api.com/v6/latest/KRW"


def country_settings(db=None) -> dict[str, dict]:
    saved = store.cache_get("shopee:countries", {}, db)
    return {code: {"label": row[0], "currency": row[1], "commission": row[2], "payment": row[3], "other": row[4], "step": row[5],
                   "rate": 0.0, "shipping": 0, **saved.get(code, {})} for code, row in COUNTRIES.items()}


def save_countries(values: dict[str, dict], db=None) -> None:
    clean = {}
    for code, row in values.items():
        if code not in COUNTRIES:
            raise ValueError("모르는 나라입니다.")
        clean[code] = {key: float(row.get(key) or 0) for key in ("commission", "payment", "other", "rate", "shipping")}
        if any(value < 0 for value in clean[code].values()) or sum(clean[code][key] for key in ("commission", "payment", "other")) > 60:
            raise ValueError(f"{COUNTRIES[code][0]} 수수료를 확인해 주세요.")
    store.cache_set("shopee:countries", {**store.cache_get("shopee:countries", {}, db), **clean}, db)


def fetch_rates(db=None, transport=None) -> str:
    """Won per one unit of each currency, from a free public service."""
    status, raw = (transport or http.send)("GET", RATE_URL, {"User-Agent": "python"}, None)
    data = json.loads(raw) if status == 200 else {}
    rates = data.get("rates") or {}
    if data.get("result") != "success" or not all(rates.get(row[1]) for row in COUNTRIES.values()):
        raise MallError("오늘 환율을 가져오지 못했습니다. 직접 넣어 주세요.")
    current = country_settings(db)
    save_countries({code: {**current[code], "rate": round(1 / float(rates[row[1]]), 4)} for code, row in COUNTRIES.items()}, db)
    return str(data.get("time_last_update_utc") or "")[:16]


def local_price(goods: dict, country: dict, policy: dict) -> float | None:
    """Smallest local price that still leaves the wished profit after Shopee's fees and shipping."""
    if not country["rate"] or not goods["cost"]:
        return None
    number = lambda value: Decimal(str(value))
    cost = number(goods["cost"] + goods["ship_cost"]) + number(country["shipping"]) + number(policy["extra_cost"])
    fees = (number(country["commission"]) + number(country["payment"]) + number(country["other"]) + number(policy["refund_buffer_percent"])) / 100
    share = 1 - fees - number(policy["margin_percent"]) / 100
    if share <= Decimal("0.05"):
        raise ValueError("이익과 수수료를 합친 비율이 너무 높습니다.")
    needed = max(cost / share, (cost + number(policy["min_profit"])) / (1 - fees)) / number(country["rate"])
    step = number(country["step"])
    return float((needed / step).to_integral_value(rounding=ROUND_CEILING) * step)


def prices(goods: dict, db=None) -> dict[str, float | None]:
    policy = get_policy(channel_scope("shopee"), currency="KRW", channel="shopee", db=db)
    return {code: local_price(goods, row, policy) if policy else None for code, row in country_settings(db).items()}


def upload_table(goods_ids: list[int], codes: list[str], db=None, root: Path | None = None) -> dict:
    """One Excel file with a price column per chosen country."""
    countries = country_settings(db)
    missing = [countries[code]["label"] for code in codes if not countries[code]["rate"] or not countries[code]["shipping"]]
    if not codes or missing:
        raise ValueError(f"환율과 해외 배송비를 먼저 넣어 주세요: {', '.join(missing)}" if missing else "보낼 나라를 골라 주세요.")
    rows, skipped = [], []
    for goods_id in goods_ids:
        goods = store.get_goods(goods_id, db)
        stop = blocked(goods_findings(goods, "shopee", store.cache_get("settings:seller", {}, db), db))
        if stop:
            skipped.append(f"{goods['name']}: {stop}")
            continue
        local, extra = prices(goods, db), goods["extra"]
        if not all(local[code] for code in codes):
            skipped.append(f"{goods['name']}: 쇼피 가격 규칙을 먼저 저장해 주세요.")
            continue
        rows.append([store.goods_code(goods), extra["name_en"], "\n".join(f"{label}: {value}" for label, value in facts(goods)), store.sellable(goods),
                     float(extra["weight_kg"]), *(local[code] for code in codes), *(goods["images"] + [""] * 9)[:9]])
    if not rows:
        return {"file": None, "count": 0, "skipped": skipped}
    path = (root or EXPORT_DIR / "shopee") / f"쇼피_상품표_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx"
    write_xlsx(path, ["Parent SKU", "Product Name", "상품 정보 (번역해서 쓰세요)", "Stock", "Weight (kg)",
                      *(f"{countries[code]['label']} 가격 ({countries[code]['currency']})" for code in codes), *(f"Image {n}" for n in range(1, 10))],
               rows, title="쇼피 상품표", notes=["쇼피 셀러센터에서 받은 대량등록 양식에 옮겨 붙이는 표입니다. 쇼피 양식은 나라와 분류마다 달라 직접 받아야 합니다.",
                                              "수수료는 시작 값입니다. 셀러센터의 내 계정 요율과 꼭 비교하세요."])
    return {"file": path, "count": len(rows), "skipped": skipped}
