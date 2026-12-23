"""Bringing goods in: Domeggook by its official open API, 1688 and AliExpress from what a person copied.

Domeggook reads: https://openapi.domeggook.com/ko (getItemList 4.1, getItemView 4.6), with the
operator's own key.  1688 and AliExpress pages are never opened by the program; the operator pastes
or exports, an AI chat translates, and the sums and checks happen here.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date
from urllib.parse import urlencode

from . import http, store
from .http import MallError
from .rules import STOP, WARN, Finding
from .sheets import read_rows

API_URL = "https://www.domeggook.com/ssl/api/"
KEY_PAGE = "https://openapi.domeggook.com/ko/categories/API-키-발급관리-a18eff84"
SUPPLIER = "도매매"
CHANNEL = "domeggook"
MOST_DETAILS = 100
SORTS = {"rd": "많이 팔리는 순서", "ha": "인기 순서", "aa": "낮은 값부터", "da": "새로 올라온 순서"}
FOREIGN = {"CNY": "1688 (위안)", "USD": "알리익스프레스 (달러)"}
RATE_URL = "https://open.er-api.com/v6/latest/KRW"


# ---- Domeggook -----------------------------------------------------------------------------------------------------

def save_key(key: str) -> None:
    http.save_keys(CHANNEL, key, "open")  # reading goods needs only one value


def has_key() -> bool:
    return http.load_keys(CHANNEL) is not None


def _ask(values: dict, transport=None, key: str = "") -> dict:
    key = key or (http.load_keys(CHANNEL) or {}).get("access", "")
    if not key:
        raise MallError("먼저 도매꾹에서 받은 무료 API 키를 넣어 주세요.")
    status, raw = (transport or http.send)("GET", API_URL + "?" + urlencode({"aid": key, "om": "json", **values}), {"User-Agent": "python", "Accept": "application/json"}, None)
    try:
        data = http.decode(status, raw)
    except MallError as exc:
        raise MallError(str(exc).replace(key, "[키]"), exc.code, exc.status) from None  # some errors repeat the address
    if data.get("errors") or "domeggook" not in data:
        problem = data.get("errors") or data
        message = str(problem.get("message") or problem.get("msg") or "") if isinstance(problem, dict) else ""
        raise MallError(f"도매꾹이 요청을 받지 않았습니다. {message.replace(key, '[키]')[:200]}".strip() + " 키가 맞는지 확인해 주세요.")
    return data["domeggook"]


def _number(value) -> int:
    digits = re.sub(r"[^\d.]", "", str(value or ""))
    try:
        return round(float(digits)) if digits else 0
    except ValueError:
        return 0


def _yes(value) -> bool:
    return str(value).strip().lower() in {"true", "y", "yes", "1"}


def _items(value) -> list[dict]:
    """One result comes as an object, several as a list."""
    value = value.get("item") if isinstance(value, dict) else value
    return [row for row in (value if isinstance(value, list) else [value]) if isinstance(row, dict)]


def tier_price(value, quantity: int = 1) -> int:
    """'1+3800|20+3500' means 3,800 from one piece and 3,500 from twenty."""
    text, price = str(value or ""), 0
    if "+" not in text:
        return _number(text)
    for part in text.split("|"):
        least, _, amount = part.partition("+")
        if not price or _number(least) <= quantity:
            price = _number(amount)
    return price


def search(words: str, *, low=None, high=None, sort: str = "rd", page: int = 1, good_only: bool = False, transport=None, key: str = "") -> dict:
    """Goods the 도매매 side sends one at a time to the customer."""
    if not words.strip():
        raise ValueError("찾을 상품 이름을 넣어 주세요.")
    values = {"ver": "4.1", "mode": "getItemList", "market": "supply", "kw": words.strip()[:60], "sz": 40, "pg": max(1, int(page)), "so": sort if sort in SORTS else "rd", "dfos": "false"}
    values |= {name: int(value) for name, value in (("mnp", low), ("mxp", high)) if value}
    if good_only:
        values["sgd"] = "true"
    data = _ask(values, transport, key)
    rows = []
    for item in _items(data.get("list")):
        deli = item.get("deli") or {}
        price, fee = tier_price(item.get("price")), 0 if deli.get("who") == "S" else _number(deli.get("fee"))
        rows.append({"no": str(item.get("no")), "name": html.unescape(str(item.get("title") or "")).strip(), "price": price, "ship": fee, "ship_who": {"S": "무료", "P": "선결제", "B": "착불", "C": "고를 수 있음"}.get(deli.get("who"), ""),
                     "least": _number(item.get("unitQty")) or 1, "thumb": str(item.get("thumb") or ""), "seller": str(item.get("nick") or item.get("id") or ""), "url": f"https://domeggook.com/{item.get('no')}",
                     "lowest": _yes(item.get("lwp")), "adult": _yes(item.get("adultOnly")), "stock": _number((item.get("qty") or {}).get("inventory"))})
    return {"total": _number((data.get("header") or {}).get("numberOfItems")), "rows": rows}


_TAGS = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.S | re.I)


def _plain(text) -> str:
    return re.sub(r"\n{2,}", "\n", re.sub(r"[ \t\xa0]+", " ", html.unescape(_TAGS.sub("\n", str(text or ""))))).strip()


def _kind(names: str) -> str:
    if re.search(r"화장품|스킨케어|메이크업|마스크팩|향수|뷰티", names):
        return store.BEAUTY
    if re.search(r"농산|수산|축산|과일|채소|쌀|잡곡", names):
        return store.FARM
    return store.HEALTH if re.search(r"식품|건강|음료|간식|소스", names) else store.GENERAL


def read_item(data: dict) -> dict:
    """One product as this program keeps it, with everything that decides whether it may be sold."""
    part = lambda name: data.get(name) if isinstance(data.get(name), dict) else {}
    basis, price, quantity, deli, detail = part("basis"), part("price"), part("qty"), part("deli"), part("detail")
    supply = deli.get("supply") if isinstance(deli.get("supply"), dict) else deli.get("dome") if isinstance(deli.get("dome"), dict) else {}
    licence = part("desc").get("license") if isinstance(part("desc").get("license"), dict) else {}
    resale, seller, category = price.get("resale") if isinstance(price.get("resale"), dict) else {}, part("seller"), part("category")
    parents = " ".join(str(row.get("name") or "") for row in _items({"item": (category.get("parents") or {}).get("elem")})) if isinstance(category.get("parents"), dict) else ""
    where = f"{parents} {(category.get('current') or {}).get('name', '')}".strip()
    pay = str(supply.get("pay") or deli.get("pay") or "")
    words = part("basis").get("keywords")
    words = words.get("kw") if isinstance(words, dict) else []
    thumb = part("thumb")
    return {"no": str(basis.get("no") or ""), "name": html.unescape(str(basis.get("title") or "")).strip(), "status": str(basis.get("status") or ""), "adult": _yes(basis.get("adult")),
            "tax_free": "면세" in str(basis.get("tax") or ""), "keywords": [str(word) for word in (words if isinstance(words, list) else [words]) if word][:10],
            "cost": tier_price(price.get("supply") or price.get("dome")), "tiers": str(price.get("supply") or ""), "least_price": _number(resale.get("minumum") or resale.get("minimum")),
            "stock": _number(quantity.get("inventory")), "unit": _number(quantity.get("supplyUnit")) or 1, "ship": 0 if "무료" in pay else tier_price(supply.get("fee")), "ship_pay": pay, "ship_type": str(supply.get("type") or ""),
            "wait": str(deli.get("wating") or ""), "days": str(deli.get("sendAvg") or deli.get("periodDeli") or ""), "abroad": _yes(deli.get("fromOversea")), "sold_here": _yes(part("channel").get("supply", True)),
            "image": str(thumb.get("original") or thumb.get("large") or ""), "may_use": _yes(licence.get("usable")), "use_note": _plain(licence.get("msg")), "notice": _plain(part("desc").get("notice"))[:600],
            "seller": str(seller.get("nick") or seller.get("id") or ""), "seller_type": str(seller.get("type") or ""), "seller_good": _yes(seller.get("good")), "seller_score": str((seller.get("score") or {}).get("avg") or "") if isinstance(seller.get("score"), dict) else "",
            "origin": str(detail.get("country") or ""), "maker": str(detail.get("manufacturer") or ""), "size": str(detail.get("size") or ""), "weight": str(detail.get("weight") or ""), "cert": bool(detail.get("safetyCert")),
            "has_options": bool(data.get("selectOpt")), "category": where, "kind": _kind(where), "url": f"https://domeggook.com/{basis.get('no')}"}


def details(numbers: list[str], transport=None, key: str = "") -> list[dict]:
    numbers = [str(number) for number in dict.fromkeys(numbers) if str(number).isdigit()]
    if not numbers:
        raise ValueError("상품을 먼저 골라 주세요.")
    found = []
    for start in range(0, len(numbers), MOST_DETAILS):
        part = numbers[start:start + MOST_DETAILS]
        data = _ask({"ver": "4.6", "mode": "getItemView", "no": ",".join(part), **({"multiple": "true"} if len(part) > 1 else {})}, transport, key)
        rows = [data] if "basis" in data else _items(data.get("list") if "list" in data else data)
        found += [read_item(row) for row in rows if row.get("basis")]
    return found


def judge(item: dict) -> list[Finding]:
    """Reasons not to sell it, and what to look at first."""
    found = []

    def add(level, text):
        found.append(Finding(level, text))

    if item["status"] != "판매중" or not item["sold_here"]:
        add(STOP, "지금 팔지 않는 상품입니다.")
    if item["adult"]:
        add(STOP, "성인 상품은 넣지 않습니다.")
    if not item["cost"]:
        add(STOP, "공급가를 읽지 못했습니다.")
    if item["stock"] < 1:
        add(STOP, "재고가 없습니다.")
    elif item["stock"] < 20:
        add(WARN, f"재고가 {item['stock']}개뿐입니다.")
    if not item["may_use"]:
        add(WARN, "공급처 사진과 상세페이지를 써도 된다는 표시가 없습니다. 사진을 넣지 않았으니 허락을 받거나 직접 찍으세요.")
    if item["unit"] > 1:
        add(WARN, f"{item['unit']}개 묶음으로만 삽니다. 공급가를 한 묶음 값으로 바꿨습니다.")
    if item["least_price"]:
        add(WARN, f"공급처가 정한 최저 판매가 {item['least_price']:,}원을 지켜야 합니다.")
    if "착불" in item["ship_pay"]:
        add(WARN, "배송비가 착불입니다. 손님이 택배비를 따로 내게 되니 선결제가 되는지 물어보세요.")
    if item["abroad"]:
        add(WARN, "해외에서 바로 보내는 상품입니다. 오래 걸리고 손님의 통관번호가 필요할 수 있습니다.")
    if item["has_options"]:
        add(WARN, "색이나 크기를 고르는 상품입니다. 고르는 값마다 추가금이 있는지 상품 화면에서 확인하세요.")
    if item["cert"]:
        add(WARN, "안전 인증이 필요한 상품입니다. 인증번호를 상세페이지에 옮겨 적으세요.")
    if "개인" in item["seller_type"]:
        add(WARN, "공급처가 개인 판매자라 세금계산서를 받지 못할 수 있습니다.")
    return found


def to_goods(item: dict) -> dict:
    extra = {"keywords": ", ".join(item["keywords"]), "source_url": item["url"], **({"min_price": item["least_price"]} if item["least_price"] else {}), **({"tax_free": True} if item["tax_free"] else {})}
    extra |= {key: item[key] for key in ("origin", "maker") if item[key] and "별도" not in item[key] and item[key] != "-"}
    return {"kind": item["kind"], "name": item["name"][:200], "supplier": SUPPLIER, "supplier_code": item["no"], "cost": item["cost"] * item["unit"], "ship_cost": item["ship"],
            "stock": item["stock"] // item["unit"], "images": [item["image"]] if item["may_use"] and item["image"].startswith("https://") else [], "extra": extra}


def bring(numbers: list[str], db=None, transport=None, key: str = "") -> dict:
    """Read the chosen goods in full and keep them in my goods.  Asking again only refreshes cost, shipping and stock."""
    rows, problems, good = details(numbers, transport, key), [], []
    for item in rows:
        for finding in judge(item):
            problems.append(f"{item['name'][:30]}: {finding.text}")
        if not any(finding.level == STOP for finding in judge(item)):
            good.append(to_goods(item))
    result = store.import_goods(good, db=db)
    return {**result, "problems": problems + result["problems"], "missing": len(set(map(str, numbers))) - len(rows)}


def refresh(db=None, transport=None, key: str = "") -> dict:
    """Look again at every product that came from here: gone, dearer, or running out."""
    mine = {goods["supplier_code"]: goods for goods in store.list_goods(db=db) if goods["supplier"] == SUPPLIER and goods["supplier_code"].isdigit()}
    if not mine:
        raise ValueError("도매꾹에서 가져온 상품이 아직 없습니다.")
    found, changes = {item["no"]: item for item in details(list(mine), transport, key)}, []
    for number, goods in mine.items():
        item = found.get(number)
        if item is None or item["status"] != "판매중" or not item["cost"]:
            if goods["stock"] > 0:
                store.save_goods({"stock": 0}, goods["goods_id"], db)
            changes.append(f"{goods['name']}: 공급처가 더 팔지 않습니다. 재고를 0으로 바꿨으니 쇼핑몰에서도 내려 주세요.")
            continue
        new = to_goods(item)
        if new["cost"] + new["ship_cost"] > goods["cost"] + goods["ship_cost"]:
            changes.append(f"{goods['name']}: 사 오는 값이 {goods['cost'] + goods['ship_cost']:,}원에서 {new['cost'] + new['ship_cost']:,}원으로 올랐습니다. 판매가를 확인하세요.")
        elif new["cost"] + new["ship_cost"] < goods["cost"] + goods["ship_cost"]:
            changes.append(f"{goods['name']}: 사 오는 값이 {new['cost'] + new['ship_cost']:,}원으로 내렸습니다.")
        if new["stock"] < 1 <= goods["stock"]:
            changes.append(f"{goods['name']}: 품절입니다.")
        store.save_goods({"cost": new["cost"], "ship_cost": new["ship_cost"], "stock": new["stock"], "extra": {key: value for key, value in new["extra"].items() if key == "min_price"}}, goods["goods_id"], db)
    return {"checked": len(mine), "changes": changes}


# ---- 1688 and AliExpress -------------------------------------------------------------------------------------------------

_FOREIGN_HEAD = {"name": ("商品标题", "标题", "商品名称", "产品名称", "title", "producttitle", "name", "상품명", "제목"), "price": ("价格", "单价", "批发价", "price", "saleprice", "가격", "단가"),
                 "url": ("链接", "商品链接", "网址", "url", "link", "producturl", "주소", "링크"), "image": ("图片", "主图", "图片链接", "image", "imageurl", "사진", "이미지")}


def _price(text) -> float | None:
    match = re.search(r"\d+(?:[.,]\d+)*", str(text or ""))
    if not match:
        return None
    digits = match.group()
    digits = digits.replace(",", ".") if re.fullmatch(r"\d+,\d{1,2}", digits) else digits.replace(",", "")
    try:
        return float(digits)
    except ValueError:
        return None


def read_foreign(data: bytes, filename: str) -> list[dict]:
    rows = [{"name": row["name"][:200], "price": _price(row.get("price")), "url": row.get("url", ""), "image": row.get("image", "")} for row in read_rows(data, filename, _FOREIGN_HEAD, ("name", "price")) if row["name"]]
    return _checked(rows)


def read_pasted(text: str) -> list[dict]:
    """One product per line: name, price and link in any order, split by tabs, | or /."""
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        link = re.search(r"https?://\S+", line)
        rest = line.replace(link.group(), " ") if link else line
        parts = [part.strip() for part in re.split(r"\t|\||\s/\s", rest) if part.strip()]
        price = next((part for part in reversed(parts) if len(parts) > 1 and re.fullmatch(r"[¥￥$]?\s*(?:US\s*\$)?\s*\d[\d.,]*\s*(?:元|위안|달러|CNY|USD|RMB)?", part, re.I)), None)
        names = [part for part in parts if part != price]
        if names:
            rows.append({"name": max(names, key=len)[:200], "price": _price(price), "url": link.group() if link else "", "image": ""})
    return _checked(rows)


def _checked(rows: list[dict]) -> list[dict]:
    if not rows:
        raise ValueError("상품을 찾지 못했습니다. 한 줄에 상품 이름, 값, 주소를 | 로 나눠 적어 주세요.")
    return [{**row, "ko": row["name"] if re.search("[가-힣]", row["name"]) else "", "url": row["url"] if row["url"].startswith(("https://", "http://")) else ""} for row in rows[:200]]


def translate_request(rows: list[dict]) -> str:
    return "\n".join(["해외 도매 상품 이름을 한국 쇼핑몰에 올릴 이름으로 옮겨 주세요.", "", "[부탁]", "- 한 줄에 하나씩, 번호 | 한국어 이름 모양으로만 답해 주세요. 다른 말은 쓰지 마세요.",
                      "- 이름은 40자 안쪽으로, 무엇인지와 특징만 남겨 주세요.", "- 원문에 없는 재질, 크기, 인증, 효과를 더하지 마세요.", "- 유명 상표나 캐릭터 이름이 있으면 이름 앞에 [상표 확인]을 붙여 주세요.", "",
                      "[상품]", *(f"{number} | {row['name']}" for number, row in enumerate(rows, 1))])


def apply_translation(rows: list[dict], answer: str) -> tuple[list[dict], int]:
    found = {}
    for line in answer.splitlines():
        match = re.match(r"\W*(\d{1,3})\s*[|.):\-]+\s*(.+)", line)
        if match:
            name = re.sub(r"[*`|]+", " ", match[2]).strip()
            if name and re.search("[가-힣]", name):
                found[int(match[1])] = " ".join(name.split())[:100]
    if not found:
        raise ValueError("번호와 한국어 이름을 찾지 못했습니다. AI의 답을 그대로 붙여 넣어 주세요.")
    return [{**row, "ko": found.get(number, row["ko"])} for number, row in enumerate(rows, 1)], len(set(found) & set(range(1, len(rows) + 1)))


def exchange(currency: str, db=None, transport=None) -> float:
    """Won per unit, read once a day from a free public service."""
    kept = store.cache_get(f"rate:{currency}", {}, db)
    if kept.get("day") == str(date.today()):
        return kept["rate"]
    status, raw = (transport or http.send)("GET", RATE_URL, {"User-Agent": "python"}, None)
    rate = ((json.loads(raw) if status == 200 else {}).get("rates") or {}).get(currency)
    if not rate:
        raise MallError("오늘 환율을 가져오지 못했습니다. 직접 넣어 주세요.")
    rate = round(1 / float(rate), 4)
    store.cache_set(f"rate:{currency}", {"day": str(date.today()), "rate": rate}, db)
    return rate


def landed(price: float, rate: float, *, local_ship: float = 0, abroad_ship: float = 0, duty: float = 8, vat: float = 10, agent: float = 0) -> dict:
    """What one piece costs when it reaches Korea.  Shipping values are per piece: ``local_ship`` in the same money as the price, ``abroad_ship`` in won."""
    if price <= 0 or rate <= 0 or min(local_ship, abroad_ship, duty, vat, agent) < 0:
        raise ValueError("값과 환율은 0보다 크게, 나머지는 0 이상으로 넣어 주세요.")
    goods = (price + local_ship) * rate
    fee = goods * agent / 100
    taxed = goods + abroad_ship
    customs = taxed * duty / 100
    tax = (taxed + customs) * vat / 100
    return {"goods": round(goods), "agent": round(fee), "ship": round(abroad_ship), "duty": round(customs), "vat": round(tax), "total": round(goods + fee + abroad_ship + customs + tax)}


FOREIGN_CARE = ("팔려고 들여오는 물건은 값이 작아도 수입신고를 해야 합니다. 개인이 쓴다고 하고 들여와 팔면 안 됩니다.",
                "전기, 어린이, 생활용품은 KC 인증이 필요할 수 있습니다. 상품마다 제품안전정보센터에서 확인하세요.",
                "상표나 캐릭터가 보이면 넣지 마세요. 사진과 글도 만든 사람의 권리가 있습니다.",
                "관세율은 품목마다 다릅니다. 8%는 시작 값이니 관세청이나 구매대행 업체에 물어보세요.")


def keep_foreign(rows: list[dict], currency: str, sums: dict, db=None) -> dict:
    """Save translated goods with their landed cost; photos are not taken over."""
    ready = []
    for row in rows:
        if row.get("use", True) and row["ko"] and row["price"] and "[상표 확인]" not in row["ko"]:
            ready.append({"name": row["ko"], "supplier": FOREIGN[currency].split()[0], "supplier_code": row["url"][:100], "cost": landed(row["price"], **sums)["total"],
                          "extra": {"origin": "중국 (포장에서 확인)" if currency == "CNY" else "", "source_url": row["url"], "imported": True}})
    if not ready:
        raise ValueError("저장할 상품이 없습니다. 한국어 이름과 값이 있는 상품만 저장합니다.")
    result = store.import_goods(ready, db=db)
    return {**result, "left_out": len(rows) - len(ready)}
