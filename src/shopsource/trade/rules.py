"""Checks made before a product or a notice is shown to customers.

These find common mistakes; they are not legal advice and passing them is not an approval.
Food claims: 식품 등의 표시·광고에 관한 법률 제8조.  Origin: 농수산물의 원산지 표시 등에 관한 법률 제5조.
Cosmetics: 화장품법 제13조 and the ministry's advertising guideline as reported on 2026-11-30.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .store import BEAUTY, FARM, HEALTH, sale_price, sellable

STOP, WARN = "STOP", "WARN"
FUNCTIONAL, PLAIN_FOOD = "FUNCTIONAL", "PLAIN"
FOOD_KINDS = {FUNCTIONAL: "건강기능식품 (포장에 인증 마크가 있음)", PLAIN_FOOD: "일반 식품"}


@dataclass(frozen=True)
class Finding:
    level: str
    text: str


_ILLNESS = "(?<![가-힣])암(?![소컷꽃모벽])|[위간폐]암|대장암|유방암|당뇨병?|고혈압|고지혈증|치매|관절염|위염|간염|지방간|비염|아토피|천식|탈모|불면증|우울증|변비|통풍|골다공증|뇌졸중|심장병|코로나|독감|감기|염증|질병|질환"
_CURE = re.compile(rf"(?:(?:{_ILLNESS})[^.!?\n]{{0,15}}?(?:치료|예방|완치|개선|완화|낫|없애|없어|사라|효과|효능))|완치|특효|만병통치|항암\s*(?:효과|작용)|치료제|치료\s*효과")
_ILLNESS_ONLY = re.compile(_ILLNESS)
_BOAST = {re.compile(r"부작용\s*(?:이|은)?\s*(?:전혀\s*)?(?:없|제로)"): "부작용이 없다는 말",
          re.compile(r"(?:의사|한의사|약사|교수|박사)\S*\s*(?:가|이|님이)?\s*(?:추천|보증|인정)"): "의사나 전문가가 추천한다는 말",
          re.compile(r"(?:복용|섭취|먹)\S*\s*(?:후기|체험기|체험담)"): "먹어 본 사람의 체험담",
          re.compile(r"(?:살|체중)\S*\s*(?:이|을)?\s*(?:쫙|쭉|확)?\s*(?:빠|빼|감량)|\d+\s*kg\s*감량"): "살이 빠진다는 말",
          re.compile(r"해독|디톡스|독소\s*배출"): "해독이나 독소 배출",
          re.compile(r"(?:100\s*%|무조건|반드시)\s*(?:효과|보장|환불)|최고의?\s*효과|기적"): "효과를 장담하는 말"}


def _all(pattern: re.Pattern, text: str) -> str:
    """Every hit once, so one reading fixes them all."""
    return ", ".join(f"“{hit[:30]}”" for hit in list(dict.fromkeys(match.group().strip() for match in pattern.finditer(text)))[:6])


def claim_findings(text: str, food: bool = True) -> list[Finding]:
    """Words that food advertising may not use, or that need a second look."""
    found = []
    if food:
        cure = _CURE.search(text)
        if cure:
            found.append(Finding(STOP, f"병을 낫게 하거나 막는다는 표현은 식품에 쓸 수 없습니다: {_all(_CURE, text)}"))
        elif _ILLNESS_ONLY.search(text):
            found.append(Finding(WARN, f"병 이름이 들어 있습니다: “{_ILLNESS_ONLY.search(text).group()}”. 효과가 있는 것처럼 읽히면 지우세요."))
        for pattern, label in _BOAST.items():
            match = pattern.search(text)
            if match:
                found.append(Finding(WARN, f"{label}이 들어 있습니다: “{match.group()[:30]}”. 과장 광고가 될 수 있습니다."))
    return found


_MEDICAL = re.compile(r"아토피|건선|비염|모낭충|습진|무좀|항염|소염|염증|면역|독소|디톡스|해독|근육\s*이완|이중턱|중안부|지방\s*분해|(?:세포|피부|조직)\s*재생|줄기세포|(?:여드름|흉터|기미|탈모)\S*\s*(?:치료|제거|완치)|치료|통증")
_FUNCTION = re.compile(r"미백|주름\s*(?:개선|완화|제거)|자외선\s*차단|탈모\s*(?:증상\s*)?(?:완화|개선)|SPF\s*\d+", re.I)


def beauty_findings(text: str, functional: bool = False) -> list[Finding]:
    """Words cosmetics may not use, or only as a reviewed or reported functional cosmetic."""
    found = []
    medical, function = _MEDICAL.search(text), _FUNCTION.search(text)
    if medical:
        found.append(Finding(STOP, f"화장품에 쓸 수 없는 의학 표현입니다: {_all(_MEDICAL, text)}"))
    if function and not functional:
        found.append(Finding(STOP, f"기능성화장품으로 심사받거나 보고한 상품에만 쓸 수 있는 말입니다: {_all(_FUNCTION, text)}"))
    if "여드름" in text and not medical:
        found.append(Finding(WARN, "여드름이라는 말은 증명할 자료가 있을 때만 쓸 수 있습니다. 공급처에 자료를 물어보세요."))
    boast = re.search(r"부작용\s*(?:이|은)?\s*(?:전혀\s*)?없|(?:의사|피부과|약사)\S*\s*(?:가|이)?\s*(?:추천|처방)|최고의?\s*효과|100\s*%\s*(?:효과|천연)", text)
    if boast:
        found.append(Finding(WARN, f"과장 광고가 될 수 있는 말입니다: “{boast.group()}”"))
    return found


def wording(text: str, kind: str, functional: bool = False) -> list[Finding]:
    """The claim check that belongs to this kind of goods."""
    return beauty_findings(text, functional) if kind == BEAUTY else claim_findings(text, kind in (HEALTH, FARM))


def seller_findings(kind: str, licences: dict) -> list[Finding]:
    found = []
    if not licences.get("mail_order_no"):
        found.append(Finding(WARN, "통신판매업 신고번호를 아직 적지 않았습니다. 온라인으로 팔기 전에 신고 대상인지 확인하세요."))
    if kind == HEALTH and not licences.get("health_no"):
        found.append(Finding(WARN, "건강기능식품을 팔려면 온라인 교육을 받고 건강기능식품판매업 영업신고를 해야 합니다."))
    return found


# What our own page draft leaves open.  Only these exact blanks stop a listing, so an operator's own [당일발송] is fine.
PAGE_BLANKS = ("[누가 쓸지]", "[사실인 장점 하나]", "[우리 상품은 어떤지 확인한 사실만 적기]", "[크기, 무게, 개수]", "[맞지 않는 경우 한 가지]", "[주문 뒤 며칠]",
               "[who will use it]", "[one true reason to buy]", "[size and quantity]")


def goods_findings(goods: dict, channel: str = "", licences: dict | None = None, db=None) -> list[Finding]:
    extra, kind = goods["extra"], goods["kind"]
    food = kind in (HEALTH, FARM)
    found: list[Finding] = []

    def need(condition, text, level=STOP):
        if not condition:
            found.append(Finding(level, text))

    need(goods["cost"], "공급가를 넣어 주세요.")
    need(goods["images"], "사진을 한 장 이상 넣어 주세요.")
    blanks = [blank for blank in PAGE_BLANKS if blank in (goods.get("description") or "")]
    need(not blanks, "상세페이지에서 아직 비어 있는 곳을 채우거나 지워 주세요: " + ", ".join(blanks))
    need(len(goods["name"]) <= 100, "상품 이름은 100자까지만 됩니다.")
    need(sellable(goods), "팔 수 있는 재고가 없습니다.")
    need(extra.get("origin"), "원산지를 적어 주세요." if food else "원산지나 제조국을 적어 주세요.")
    need(extra.get("maker"), "생산자나 제조사를 적어 주세요.", STOP if food else WARN)
    if food:
        need(extra.get("capacity"), "무게나 용량을 적어 주세요.")
        need(extra.get("expiry"), "소비기한이나 언제까지 먹어야 하는지 적어 주세요.")
        need(extra.get("storage"), "보관 방법을 적어 주세요.")
    if kind == HEALTH:
        need(extra.get("food_kind") in FOOD_KINDS, "건강기능식품인지 일반 식품인지 골라 주세요.")
        need(extra.get("ingredients"), "원재료를 적어 주세요.")
        if extra.get("food_kind") == FUNCTIONAL:
            need((licences or {}).get("health_no"), "건강기능식품판매업 신고번호가 없습니다. 신고한 뒤 번호를 적어야 팔 수 있습니다.")
            need(extra.get("report_no"), "포장에 적힌 품목제조신고번호를 적어 주세요. 수입품은 수입신고 내용을 적습니다.")
            need(extra.get("review_no"), "기능성을 광고하려면 자율심의를 받은 문구인지 공급처에 확인하고 심의번호를 적어 두세요.", WARN)
        elif re.search(r"건강\s*기능\s*식품", goods["name"] + goods["description"]):
            found.append(Finding(STOP, "일반 식품을 건강기능식품이라고 적으면 안 됩니다."))
    if kind == BEAUTY:
        need(extra.get("cosmetic_seller"), "포장에 적힌 화장품책임판매업자를 적어 주세요.")
        need(extra.get("ingredients"), "전성분을 포장에 적힌 그대로 적어 주세요.")
        need(extra.get("capacity"), "용량을 적어 주세요.")
        need(extra.get("expiry"), "사용기한이나 개봉 후 사용 기간을 적어 주세요.")
        if channel == "smartstore":
            found.append(Finding(STOP, "스마트스토어의 화장품 표시 항목은 아직 자동으로 채우지 못합니다. 이 상품은 스마트스토어센터에서 직접 올려 주세요."))
    found += wording(goods["name"] + "\n" + goods["description"], kind, bool(extra.get("functional")))
    if channel:
        price = sale_price(goods, channel, db)
        need(price, "가격 규칙이 없습니다. 쇼핑몰 화면에서 가격을 먼저 저장해 주세요.")
        if extra.get("min_price") and price and channel not in ("shopee", "qoo10"):
            need(price >= int(extra["min_price"]), f"공급처가 정한 최저 판매가 {int(extra['min_price']):,}원보다 쌉니다. 판매가를 올려 주세요.")
    if channel == "coupang":
        need(all(item.startswith(("http://", "https://")) for item in goods["images"]),
             "쿠팡은 인터넷 주소로 된 사진만 받습니다. 사진 주소를 넣어 주세요.")
        need(all(len(item) <= 200 for item in goods["images"]), "쿠팡에 보낼 사진 주소는 200자까지만 됩니다.")
    if channel == "qoo10":
        need(extra.get("name_ja"), "일본어 상품 이름을 적어 주세요.")
        need(extra.get("weight_kg"), "포장한 무게(kg)를 적어 주세요.")
        if kind == BEAUTY:
            found.append(Finding(WARN, "일본에 화장품을 팔 때는 성분 표시와 수입 절차를 큐텐과 배송업체에 먼저 확인하세요."))
        if food:
            found.append(Finding(WARN, "식품은 일본 수입 규정이 따로 있습니다. 보낼 수 있는 품목인지 먼저 확인하세요."))
    if channel == "shopee":
        need(extra.get("name_en"), "영어 상품 이름을 적어 주세요.")
        need(extra.get("weight_kg"), "포장한 무게(kg)를 적어 주세요.")
        if kind == BEAUTY:
            found.append(Finding(WARN, "화장품은 나라마다 등록이나 신고가 필요할 수 있습니다. 쇼피 셀러센터에서 먼저 확인하세요."))
        if food:
            found.append(Finding(WARN, "식품은 나라마다 수입 규정이 다릅니다. 보낼 수 있는 품목인지 쇼피에 먼저 확인하세요."))
    return found


def blocked(findings: list[Finding]) -> str:
    """One readable reason, or an empty string when nothing stops the product."""
    return " ".join(item.text for item in findings if item.level == STOP)
