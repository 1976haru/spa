"""Make the first product from nothing: pick, look around, count, name, write, check.

Every step leaves its result for the next one, and none needs an account or a licence.  Ideas are
only starting points for looking; no price, sales figure or claim is ever made up for the operator.
"""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import quote

from . import growth, store, workshop
from .guides import FEE_GUESS
from .rules import STOP, Finding, goods_findings, wording

ENGLISH = {"shopee"}                    # written in English from the start
ABROAD = {"shopee", "qoo10"}            # priced in local money; Qoo10 goods are written in Korean first, then translated
KIND_OF = {"health": store.HEALTH, "farm": store.FARM, "beauty": store.BEAUTY}
STEPS = (("pick", "상품 고르기"), ("market", "시장 보기"), ("money", "남는 돈 보기"), ("name", "이름 짓기"), ("page", "상세페이지"), ("finish", "확인하고 저장"))
EXAMPLE = {"cost": 9000, "ship": 3000, "price": 19900}
GOOD_SHARE = 15        # our own starting line for what should be left, not a rule of any mall


def _idea(name: str, words: str, why: str, ask: str) -> dict:
    return {"name": name, "words": words.split("|"), "why": why, "ask": ask}


_HOME = (
    _idea("냉장고 정리 용기", "냉장고 정리 용기|냉장고 수납함|반찬통 세트", "여러 개를 세트로 묶어 팔기 좋고 상하지 않습니다.", "크기, 겹쳐지는지, 식기세척기에 넣어도 되는지"),
    _idea("싱크대 물막이", "싱크대 물막이|설거지 물튐 방지|주방 실리콘 가림막", "쓰기 전과 뒤를 사진 두 장으로 보여 줄 수 있습니다.", "길이, 붙이는 방법, 떼고 난 자국"),
    _idea("욕실 미끄럼 방지 매트", "욕실 미끄럼 방지 매트|욕실 매트|화장실 발매트", "아이나 부모님이 있는 집이 사는 이유가 뚜렷합니다.", "크기, 물 빠짐, 곰팡이 관리"),
    _idea("멀티탭 정리함", "멀티탭 정리함|전선 정리함|콘센트 정리", "작고 잘 깨지지 않아 보내기 쉽습니다.", "안쪽 크기, 구멍 위치, 재질"),
    _idea("옷장 정리 바구니", "옷장 정리 바구니|옷 수납함|리빙박스", "이사철과 계절이 바뀔 때마다 찾습니다.", "접히는지, 버티는 무게, 냄새"))
_ABROAD = (
    _idea("헤어 집게핀", "hair claw clip|korean hair clip|large hair claw", "가볍고 잘 깨지지 않아 해외 배송비가 적게 듭니다.", "재질, 크기, 색 종류"),
    _idea("다이어리 스티커", "korean sticker sheet|diary deco sticker|journal sticker", "봉투에 넣어 보낼 수 있을 만큼 가볍습니다. 캐릭터 그림은 저작권을 꼭 확인하세요.", "장수, 크기, 그림의 권리"),
    _idea("수면 양말", "fuzzy socks|korean ankle socks|cozy sleep socks", "크기가 단순해 반품이 적은 편입니다.", "발 크기, 섬유 비율, 세탁 방법"),
    _idea("화장품 파우치", "makeup pouch|travel cosmetic bag|korean pouch", "납작하게 접혀 부피가 작습니다.", "크기, 안감, 지퍼"),
    _idea("휴대폰 손목 줄", "phone wrist strap|phone charm strap|beaded phone strap", "가볍고 여러 색을 함께 팔기 좋습니다.", "길이, 버티는 무게, 연결 방법"))
_JAPAN = (
    _idea("헤어 집게핀", "큰 집게핀|한국 집게핀|머리 집게", "가볍고 잘 깨지지 않아 일본 배송비가 적게 듭니다.", "재질, 크기, 색 종류"),
    _idea("수면 양말", "수면양말|두꺼운 양말|겨울 양말", "크기가 단순해 반품이 적은 편입니다. 일본은 센티미터로 크기를 적습니다.", "발 크기(cm), 섬유 비율, 세탁 방법"),
    _idea("화장품 파우치", "여행용 파우치|화장품 파우치|접이식 파우치", "납작하게 접혀 부피가 작습니다.", "크기, 안감, 지퍼"),
    _idea("머리띠와 곱창밴드", "세안 밴드|곱창 머리끈|극세사 머리띠", "여러 색을 묶어 한 봉투로 보내기 좋습니다.", "색 종류, 재질, 묶음 수"))
_HEALTH = (
    _idea("견과 한 봉지", "하루견과|견과류 소포장|혼합 견과", "일반 식품이라 건강기능식품 신고 없이 시작할 수 있습니다. 식품 영업신고가 필요한 방식인지는 확인하세요.", "견과 비율, 알레르기 표시, 소비기한"),
    _idea("곡물 선식", "아침 대용 선식|곡물 선식|미숫가루", "바쁜 아침이라는 쓰임이 뚜렷합니다.", "곡물 종류, 당류, 한 번 먹는 양"),
    _idea("배도라지 스틱", "배도라지 스틱|배도라지즙|도라지 배즙", "선물로 찾는 사람이 있습니다. 목에 좋다는 말은 쓸 수 없습니다.", "원재료 비율, 개수, 설탕을 넣었는지"),
    _idea("비타민 D", "비타민D 1000IU|비타민D 츄어블|온가족 비타민D", "건강기능식품입니다. 판매업 신고와 심의받은 문구가 있어야 팔 수 있습니다.", "신고번호, 심의번호, 하루 먹는 양"))
_BEAUTY = (
    _idea("핸드크림", "핸드크림 세트|끈적임 없는 핸드크림|휴대용 핸드크림", "향과 크기로 다르게 보이기 쉽고 선물로도 삽니다.", "향, 전성분, 사용기한"),
    _idea("시트 마스크", "시트 마스크팩|수분 마스크팩|마스크팩 대용량", "여러 장을 묶어 한 번에 보내는 돈을 줄일 수 있습니다.", "장수, 시트 재질, 전성분"),
    _idea("립밤", "무향 립밤|보습 립밤|스틱 립밤", "작고 가벼우며 다 쓰면 다시 삽니다.", "향, 색이 나는지, 전성분"),
    _idea("바디로션", "대용량 바디로션|무향 바디로션|온가족 바디로션", "가족이 함께 쓰는 큰 용량은 찾는 말이 뚜렷합니다.", "용량, 향, 펌프가 있는지"))


def ideas(mall: str, today: date | None = None) -> list[dict]:
    kind = KIND_OF.get(mall)
    if kind == store.FARM:
        rows, seen = [], set()
        for row in workshop.season((today or date.today()).month)[:2]:
            for name in (part.strip() for part in row["farm"].split(",")):
                clean = name.replace(" 예약", "")
                if clean not in seen:
                    seen.add(clean)
                    rows.append(_idea(clean, f"{clean} 산지직송|제철 {clean}|{clean} 택배", f"{row['month']}월 제철입니다. 산지마다 때가 다르니 먼저 물어보세요.", "크기와 등급, 한 상자 무게, 보내는 요일"))
        return rows
    return [dict(row) for row in {store.HEALTH: _HEALTH, store.BEAUTY: _BEAUTY}.get(kind, _ABROAD if mall in ENGLISH else _JAPAN if mall == "qoo10" else _HOME)]


def look_links(mall: str, word: str) -> list[tuple[str, str]]:
    """Where a person can look at other products; the program itself never reads these pages."""
    text = quote(word)
    if mall in ENGLISH:
        return [("쇼피 싱가포르에서 보기", f"https://shopee.sg/search?keyword={text}"), ("쇼피 말레이시아에서 보기", f"https://shopee.com.my/search?keyword={text}")]
    if mall == "qoo10":
        return [("큐텐 재팬에서 보기", f"https://www.qoo10.jp/s/?keyword={text}"), ("일본 아마존에서 보기", f"https://www.amazon.co.jp/s?k={text}")]
    naver = ("네이버 쇼핑에서 보기", f"https://search.shopping.naver.com/search/all?query={text}")
    coupang = ("쿠팡에서 보기", f"https://www.coupang.com/np/search?q={text}")
    return [coupang, naver] if mall == "coupang" else [naver, coupang]


SUPPLIERS = (("도매꾹", "https://domeggook.com", "낱개나 적은 수로 살 수 있는 도매 시장"), ("도매매", "https://domeme.domeggook.com", "한 개씩 대신 보내 주는 상품"),
             ("온채널", "https://www.onch3.co.kr", "대신 보내 주는 공급처와 상품"))


# ---- what has been filled in ------------------------------------------------------------------------------------

def _key(mall: str) -> str:
    return f"make:{mall}"


def load(mall: str, db=None) -> dict:
    return {"step": "pick", "idea": "", "words": [], "rivals": [], "worries": "", "cost": None, "ship": None, "price": None, "fee": FEE_GUESS.get(mall, 10),
            "vat": mall not in {*ABROAD, "farm"}, "practice": False, "brand": "", "details": "", "capacity": "", "buyer": "", "name": "", "page": "", "goods_id": None, "changed": False,
            **store.cache_get(_key(mall), {}, db)}


def keep(mall: str, db=None, **values) -> dict:
    before = load(mall, db)
    state = {**before, **values}
    if before["goods_id"] and "changed" not in values and any(before.get(key) != values[key] for key in values if key != "step"):
        state["changed"] = True  # the saved product has to follow
    store.cache_set(_key(mall), state, db)
    return state


def again(mall: str, db=None) -> dict:
    """Begin the next product; the saved one stays in the goods list."""
    store.cache_set(_key(mall), {}, db)
    return load(mall, db)


def pick(mall: str, name: str, words: list[str], db=None) -> dict:
    name, words = " ".join(str(name or "").split())[:60], [word for word in (" ".join(str(item).split()) for item in words) if word]
    if not name:
        raise ValueError("상품을 하나 고르거나 직접 적어 주세요.")
    bad = next((row.text for row in wording(" ".join([name, *words]), KIND_OF.get(mall, store.GENERAL)) if row.level == STOP), "")
    if bad:
        raise ValueError(bad)
    before = load(mall, db)
    fresh = {} if before["idea"] == name else {"rivals": [], "worries": "", "price": None, "cost": None, "ship": None, "name": "", "page": "", "practice": False, "goods_id": None,
                                               "details": "", "capacity": "", "brand": "", "buyer": ""}
    return keep(mall, db, idea=name, words=(words or [name])[:10], step="market", **fresh)


def market(mall: str, rivals: list[dict], db=None) -> dict:
    """What was seen in the mall; the middle price becomes the first guess of my price."""
    rows = [row for row in rivals if row.get("price")]
    if not rows:
        return {"state": keep(mall, db, step="money", rivals=[], worries=""), "result": None}
    result = workshop.compare(0, rows)
    state = load(mall, db)
    return {"state": keep(mall, db, step="money", rivals=rows, worries=result["worries"], price=state["price"] or round(result["middle"])), "result": result}


def count(state: dict) -> dict:
    """What one sale leaves, and the price from which enough is left."""
    cost, ship, fee = (max(0.0, float(state.get(key) or 0)) for key in ("cost", "ship", "fee"))
    if not cost:
        raise ValueError("공급처에서 사 오는 값을 넣어 주세요.")

    def plan(price):
        return growth.shop_plan(300_000, price, cost, ship, fee, 0, 3, 6000, vat=bool(state.get("vat")))

    need = next((price for price in range(900, 5_000_900, 1000) if price > cost and plan(price)["share"] >= GOOD_SHARE), None)
    price = float(state.get("price") or 0)
    if not price:
        raise ValueError("팔 값을 넣어 주세요.")
    result = plan(price)
    verdict = "good" if result["share"] >= GOOD_SHARE else "thin" if result["left"] > 0 else "loss"
    return {**result, "need": need, "verdict": verdict}


def money(mall: str, cost, ship, price, fee, vat: bool, practice: bool = False, db=None) -> dict:
    state = {**load(mall, db), "cost": cost, "ship": ship, "price": price, "fee": fee, "vat": vat}
    result = count(state)
    if result["verdict"] == "loss":
        raise ValueError("이 값으로는 팔수록 손해입니다. 판매가를 올리거나 다른 상품을 골라 주세요.")
    return keep(mall, db, cost=round(cost), ship=round(ship or 0), price=round(price), fee=fee, vat=vat, practice=practice, step="name")


def names(mall: str, state: dict) -> list[str]:
    return workshop.make_names(mall if mall in workshop.NAME_RULES else "smartstore", brand=state["brand"], words=state["words"], details=state["details"], capacity=state["capacity"])


def draft_page(mall: str, state: dict) -> str:
    """A first page text from what was written down.  Unknown things stay as [ ] so nothing untrue is published."""
    points = [part.strip() for part in re.split(r"[,\n]", state["details"]) if part.strip()]
    worries = [line.strip("- ").strip() for line in state["worries"].splitlines() if line.strip("- ").strip()]
    if mall in ENGLISH:
        lines = [state["name"] or state["words"][0], f"Made for {state['buyer'] or '[who will use it]'}.", "", "WHY YOU'LL LIKE IT", *(f"- {point}" for point in points or ["[one true reason to buy]"]),
                 "", "SIZE & WHAT'S INCLUDED", f"- {state['capacity'] or '[size and quantity]'}", "- Please check the size before you order.", "", "GOOD TO KNOW",
                 "- Colors may look slightly different on your screen.", "- Ships from Korea. Delivery time depends on your country.", "", "NEED HELP?", "- Send us a message. If your item arrives damaged, please send a photo and we'll make it right."]
        return "\n".join(lines)
    lines = [f"{state['buyer'] or '[누가 쓸지]'}에게 맞는 {state['idea']}입니다.", "", "■ 이런 점이 좋습니다", *(f"- {point}" for point in points or ["[사실인 장점 하나]"])]
    if worries:
        lines += ["", "■ 많이 걱정하시는 점"]
        for worry in worries[:5]:
            lines += [f"Q. “{worry.rstrip('?.! ')}”라는 후기를 봤어요. 이 상품은 괜찮나요?", "A. [우리 상품은 어떤지 확인한 사실만 적기]"]
    lines += ["", "■ 크기와 구성", f"- {state['capacity'] or '[크기, 무게, 개수]'}", "- 재는 방법에 따라 조금 다를 수 있습니다.", "", "■ 이런 분께는 맞지 않습니다", "- [맞지 않는 경우 한 가지]", "",
              "■ 배송과 반품", "- 보내는 날: [주문 뒤 며칠]", "- 받으신 날부터 7일 안에 반품을 신청하실 수 있습니다." if mall != "farm" else "- 상한 상품은 받으신 날 사진을 보내 주시면 다시 보내거나 돌려드립니다.",
              "- 상품이 깨지거나 잘못 왔으면 배송비 없이 바꿔 드립니다."]
    return "\n".join(lines)


PHOTOS = ("흰 바탕에 상품만 나온 대표 사진", "손이나 물병 옆에 두어 크기를 알 수 있는 사진", "실제로 쓰는 장면", "재질이 보이는 가까운 사진", "받는 구성품을 모두 늘어놓은 사진")


def page_findings(mall: str, text: str) -> list[Finding]:
    return workshop.answer_findings(text, KIND_OF.get(mall, store.GENERAL))


def finish(mall: str, db=None) -> int:
    """Put the product into the goods list; it can be listed only after the missing facts are filled in."""
    state = load(mall, db)
    if state["practice"]:
        raise ValueError("예시 숫자로 연습한 상품입니다. [남는 돈 보기]에서 진짜 값을 넣으면 저장할 수 있습니다.")
    if not state["name"] or not state["cost"]:
        raise ValueError("이름과 사 오는 값을 먼저 정해 주세요.")
    bad = next((row.text for row in page_findings(mall, state["name"] + "\n" + state["page"]) if row.level == STOP), "")
    if bad:
        raise ValueError(bad)
    kind = KIND_OF.get(mall, store.GENERAL)
    extra = {"keywords": ", ".join(workshop.make_tags(mall, state["words"])), "maker": state["brand"], "capacity": state["capacity"], **({"fresh": True} if kind == store.FARM else {}),
             **({"name_en": state["name"]} if mall in ENGLISH else {})}
    values = {"kind": kind, "name": state["idea"] if mall in ENGLISH else state["name"], "cost": state["cost"], "ship_cost": state["ship"] or 0,
              "price": None if mall in ABROAD else state["price"], "description": state["page"], "extra": extra}
    current = state["goods_id"]
    try:
        if current and store.get_goods(current, db):
            values["extra"] = {key: value for key, value in extra.items() if value}  # facts filled in later stay
    except ValueError:
        current = None
    goods_id = store.save_goods(values, current, db)
    keep(mall, db, goods_id=goods_id, step="finish", changed=False)
    return goods_id


def follow(mall: str, db=None) -> dict:
    """Bring draft and saved product together: newer steps are saved, edits made in the goods list are read back."""
    state = load(mall, db)
    if not state["goods_id"]:
        return state
    try:
        goods = store.get_goods(state["goods_id"], db)
    except ValueError:
        return keep(mall, db, goods_id=None, changed=False)
    if state["changed"]:
        finish(mall, db)
        return load(mall, db)
    values = {"page": goods["description"], "cost": goods["cost"], "ship": goods["ship_cost"], "capacity": goods["extra"].get("capacity", ""),
              "brand": goods["extra"].get("maker", ""), "name": (goods["extra"].get("name_en") or state["name"]) if mall in ENGLISH else goods["name"]}
    if goods["price"] and mall not in ABROAD:
        values["price"] = goods["price"]
    return keep(mall, db, changed=False, **values)


def missing(mall: str, state: dict, licences: dict | None = None, db=None) -> list[str]:
    """What still has to be known before a mall may show it."""
    if not state["goods_id"]:
        return []
    channel = mall if mall in {"smartstore", "coupang", *ABROAD} else ""
    return [row.text for row in goods_findings(store.get_goods(state["goods_id"], db), channel, licences, db) if row.level == STOP]
