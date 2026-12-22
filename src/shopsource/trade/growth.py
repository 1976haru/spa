"""How a broker gets to a first income: the sums backwards from a goal, where to look, what to answer.

Every starting number here is a cautious guess, and the screens say so.  As soon as the operator
has records of their own, those are used instead.  Nothing here opens a page or reads a site.
"""
from __future__ import annotations

from datetime import date, timedelta
from math import ceil
from urllib.parse import quote

from . import broker
from .broker import AGREED, COMPANY, DONE, GENERAL_TAX, INFLUENCER, PERSON, SETTLING, THEIRS

ENOUGH_SENT, ENOUGH_SETTLED = 20, 3      # below this many records a share says nothing yet
WORK_DAYS, MOST_PER_DAY = 20, 10
# name: (sold in one group buy, answers per 100 proposals, agreements per 100 answers)
CASES = {"조심스럽게 보면": (5, 10, 20), "보통으로 보면": (30, 20, 30), "잘 팔리면": (100, 30, 40)}


# ---- the goal, backwards --------------------------------------------------------------------------------

def plan(goal: int, per_item: int, sold: int, answer_percent: float, agree_percent: float, *, repeat_percent: float = 0, costs: int = 0) -> dict:
    """Group buys, sales and proposals one month needs.  ``repeat_percent``: buys run again with someone known."""
    if goal <= 0 or costs < 0:
        raise ValueError("한 달에 남기고 싶은 돈을 넣어 주세요.")
    if per_item <= 0:
        raise ValueError("한 개 팔 때 남는 돈이 0원보다 커야 합니다. 지금 조건으로는 많이 팔아도 돈이 남지 않습니다.")
    if sold <= 0 or not 0 < answer_percent <= 100 or not 0 < agree_percent <= 100 or not 0 <= repeat_percent <= 100:
        raise ValueError("판매 수와 비율을 0보다 크게, 비율은 100 이하로 넣어 주세요.")
    items = ceil((goal + costs) / per_item)
    buys = ceil(items / sold)
    fresh = ceil(round(buys * (1 - repeat_percent / 100), 6))
    proposals = ceil(round(fresh * 10_000 / (answer_percent * agree_percent), 6))
    per_day = ceil(proposals / WORK_DAYS)
    return {"items": items, "buys": buys, "fresh": fresh, "proposals": proposals, "per_day": per_day, "possible": per_day <= MOST_PER_DAY and buys <= 8}


def cases(goal: int, per_item: int, *, costs: int = 0) -> list[dict]:
    return [{"name": name, "sold": sold, "answer": answer, "agree": agree, **plan(goal, per_item, sold, answer, agree, costs=costs)}
            for name, (sold, answer, agree) in CASES.items()]


def levers(goal: int, per_item: int, sold: int, answer: float, agree: float, *, repeat: float = 0, costs: int = 0) -> list[dict]:
    """The same goal with one thing changed, to show where effort pays."""
    def one(text, how, **change):
        values = {"per_item": per_item, "sold": sold, "answer_percent": answer, "agree_percent": agree, "repeat_percent": repeat, "costs": costs, **change}
        return {"text": text, "how": how, **plan(goal, **values)}

    return [one("한 개에 남는 돈을 두 배로", "값이 더 나가는 상품이나 세트를 고르고, 업체 수수료를 더 받습니다.", per_item=per_item * 2),
            one("한 번에 두 배로 팔기", "팔로워 수보다 구매 질문이 많은 계정, 요즘 공동구매를 여는 계정을 고릅니다.", sold=sold * 2),
            one("절반은 전에 함께한 분과 다시 열기", "잘 팔린 상품을 한두 달 뒤 다시 열면 제안을 새로 보낼 일이 줄어듭니다.", repeat_percent=max(repeat, 50))]


def break_even(costs: int, per_item: int) -> int | None:
    """How many must be sold before samples and other spending are earned back."""
    return ceil(costs / per_item) if per_item > 0 else None


# ---- the operator's own numbers ---------------------------------------------------------------------------

def record(db=None, my_tax: str = GENERAL_TAX, today: date | None = None) -> dict:
    """From the first proposal to money earned, counted from what was written down."""
    deals = broker.list_deals(db, today)
    sent = [deal for deal in deals if deal["sent"]]
    settled = [deal for deal in deals if deal["stage"] in (SETTLING, DONE)]
    companies = broker.list_partners(COMPANY, db, hidden=True)
    numbers = {"asked": sum(bool(item["sent"]) for item in companies), "company_answers": sum(bool(item["sent"] and item["answered"]) for item in companies),
               "sent": len(sent), "answered": sum(bool(deal["answered"]) for deal in sent),
               "agreed": sum(deal["stage"] in (AGREED, SETTLING, DONE) for deal in sent), "settled": len(settled),
               "sold": sum(deal["final_count"] or 0 for deal in settled),
               "earned": sum(broker.settlement(deal["deal_id"], db, my_tax, today)["profit"] for deal in settled)}
    enough = numbers["sent"] >= ENOUGH_SENT
    numbers["answer_percent"] = round(numbers["answered"] / numbers["sent"] * 100, 1) if enough and numbers["answered"] else None
    numbers["agree_percent"] = round(min(1, numbers["agreed"] / numbers["answered"]) * 100, 1) if enough and numbers["answered"] and numbers["agreed"] else None
    several = numbers["settled"] >= ENOUGH_SETTLED and numbers["sold"]
    numbers["sold_each"] = max(1, round(numbers["sold"] / numbers["settled"])) if several else None
    return numbers


def advice(numbers: dict) -> str:
    """The one place where things are stuck, and what to change there."""
    if not numbers["sent"] and not numbers["settled"]:
        if numbers["company_answers"]:
            return "업체 답을 받았습니다. 상품과 조건을 적고 맞는 분을 찾아 제안해 보세요."
        if numbers["asked"] < 10:
            return f"업체 {numbers['asked']}곳에 물어봤습니다. 답이 없어도 열 곳까지는 물어보고 판단하세요."
        return "업체 답이 없습니다. 큰 브랜드보다 작은 제조사로 바꾸고, 첫 줄에 그 상품을 써 본 이야기를 적어 보세요."
    if numbers["sent"] < ENOUGH_SENT and not numbers["settled"]:
        return f"제안을 {numbers['sent']}번 보냈습니다. 스무 번은 보내야 무엇이 문제인지 알 수 있습니다."
    if numbers["sent"] and numbers["answered"] / numbers["sent"] < 0.1:
        return "답이 적습니다. 지금 공동구매를 여는 계정에 보내고 있는지, 첫 줄이 그 계정 이야기인지 확인하세요."
    if numbers["answered"] and numbers["agreed"] / numbers["answered"] < 0.15:
        return "답은 오는데 합의가 적습니다. 상품이 다른 곳보다 싼지, 인플루언서 몫과 샘플 조건이 분명한지 보세요."
    if numbers["settled"] and numbers["sold"] / numbers["settled"] < 10:
        return "열기는 했는데 적게 팔렸습니다. 상품을 바꾸거나, 댓글에 구매 질문이 있는 계정으로 바꿔 보세요."
    if numbers["settled"] and numbers["earned"] <= 0:
        return "팔렸지만 남지 않았습니다. 샘플값과 업체 수수료를 다시 정하세요."
    if numbers["settled"]:
        return "가장 잘 팔린 상품을 같은 분과 다시 여는 것이 새로 찾는 것보다 빠릅니다."
    return "합의한 공동구매를 정산까지 끝내면 내 숫자로 계획을 세울 수 있습니다."


# ---- places to look: opened by the operator, never read by the program ---------------------------------------

def places(role: str, word: str = "") -> list[tuple[str, str, str]]:
    """(name, address, what to look at there)"""
    word = " ".join(word.split())
    google = lambda text: "https://www.google.com/search?q=" + quote(text)  # noqa: E731
    if role == COMPANY:
        return [("구글에서 만드는 회사 찾기", google(f"{word or '주방용품'} 제조 국내 공장 브랜드"), "회사 소개와 문의 메일이 있는 작은 제조사를 고릅니다."),
                ("이 상품으로 이미 공동구매한 브랜드", google(f"{word or '주방용품'} 공동구매 인스타그램"), "공동구매를 해 본 업체는 수수료를 설명하지 않아도 됩니다."),
                ("인공 (공동구매 모아 보기)", "https://insta-gong.com/", "분야별로 지금 팔리는 상품과 브랜드를 봅니다. 비슷한 상품을 만드는 작은 업체를 찾는 실마리로 쓰세요."),
                ("맘캘린더 (공동구매 달력)", "https://momcalendar.com/", "날짜마다 어떤 브랜드가 공동구매를 여는지 봅니다."),
                ("판판대로 (작은 기업 판로 지원)", "https://fanfandaero.kr/", "판매할 곳을 찾는 작은 기업의 지원사업과 상품을 봅니다.")]
    tag = "".join(char for char in word if char.isalnum())
    return [("인공에서 지금 공동구매 여는 계정 보기", "https://insta-gong.com/", "지금 여는 계정은 제안을 받을 준비가 되어 있습니다. 분야가 맞는 계정부터 적으세요."),
            ("맘캘린더에서 셀러 보기", "https://momcalendar.com/", "셀러 이름과 공동구매 날짜를 함께 봅니다. 요즘 연 분부터 고르세요."),
            (f"인스타그램 #{tag or '주방'}공구", f"https://www.instagram.com/explore/tags/{quote((tag or '주방') + '공구')}/", "댓글에 ‘얼마예요’, ‘언제 열어요’ 같은 질문이 있는 계정이 좋습니다."),
            ("구글에서 인스타그램 계정 찾기", google(f"site:instagram.com {word or '주방 살림'} 공구"), "인스타그램에 들어가지 않고도 후보를 훑어볼 수 있습니다.")]


# ---- how much can be given away ---------------------------------------------------------------------------------

def _left(terms: dict, tax: str, my_tax: str) -> float:
    return broker.money(terms, 1000, 1000 * terms["price"], 1000, influencer_tax=tax, my_tax=my_tax)["profit"] / (1000 * terms["price"]) * 100


def most_for_influencer(terms: dict, keep: float = 5, *, tax: str = PERSON, my_tax: str = GENERAL_TAX) -> float | None:
    """The highest share (in halves of a percent) that still leaves ``keep`` percent of the sales."""
    return next((half / 2 for half in range(180, -1, -1) if _left({**terms, "influencer_percent": half / 2}, tax, my_tax) >= keep), None)


def counter(deal: dict, asked: float, keep: float = 5, *, my_tax: str = GENERAL_TAX) -> dict:
    """What to answer when the influencer asks for a larger share."""
    if not 0 < asked <= 90:
        raise ValueError("상대가 말한 수수료를 1에서 90 사이로 넣어 주세요.")
    tax = deal.get("influencer_tax") or PERSON
    most = most_for_influencer(deal, keep, tax=tax, my_tax=my_tax)
    left = round(_left({**deal, "influencer_percent": asked}, tax, my_tax), 1)
    result = {"most": most, "left": left, "ok": left >= keep, "company": None}
    if result["ok"]:
        result["text"] = f"좋습니다. 판매 수수료 {asked:g}%로 진행하겠습니다. 가능한 날짜와 샘플 받으실 곳을 알려 주시면 합의 내용을 글로 정리해 보내 드리겠습니다."
        return result
    if deal["mode"] == THEIRS:
        need = next((half / 2 for half in range(int(deal["commission_percent"] * 2), 181)
                     if _left({**deal, "influencer_percent": asked, "commission_percent": half / 2}, tax, my_tax) >= keep), None)
        if need:
            result["company"] = (f"제안드린 인플루언서께서 판매 수수료 {asked:g}%를 원하십니다. 지금 조건으로는 진행이 어려워 여쭙니다. "
                                 f"전체 수수료를 {need:g}%로 조정하시거나, 이번에만 쓸 사은품이나 세트 구성을 더해 주실 수 있을까요?")
    if most and most > deal["influencer_percent"]:
        result["text"] = (f"말씀 감사합니다. 이 상품에서 드릴 수 있는 가장 높은 수수료는 {most:g}%입니다. 처음 {broker.ROLE_KO[INFLUENCER]} 몫을 {deal['influencer_percent']:g}%로 말씀드렸는데, "
                          f"이번에는 {most:g}%로 맞춰 드리겠습니다. 이 조건으로 괜찮으실까요?")
    else:
        result["text"] = (f"말씀 감사합니다. 이번 상품은 {deal['influencer_percent']:g}%가 드릴 수 있는 가장 높은 수수료입니다. 업체에 사은품이나 세트 구성을 더할 수 있는지 물어보겠습니다. "
                          "어려우시면 다음에 조건이 더 좋은 상품으로 다시 여쭤보겠습니다.")
    return result


# ---- answers to the questions that come back -------------------------------------------------------------------------

REPLIES = {
    COMPANY: (
        ("전에 해 본 적이 있나요?", "아직 시작하는 단계라 내세울 판매 기록은 없습니다. 그래서 미리 받는 비용 없이 팔린 만큼만 수수료를 받습니다. 어떤 계정에 제안할지 명단을 먼저 보여 드리고, 허락하신 곳에만 연락하겠습니다."),
        ("수수료가 너무 높아요", "말씀하신 수수료에는 인플루언서에게 주는 몫이 들어 있습니다. 광고비를 먼저 쓰는 대신 팔린 다음에만 내시는 비용입니다. 가능한 비율을 알려 주시면 그 안에서 진행할 수 있는지 계산해 답을 드리겠습니다."),
        ("몇 개나 팔릴까요?", "팔리는 수량은 약속드릴 수 없습니다. 처음에는 준비하신 수량을 작게 잡고 [3]일만 열어 본 뒤, 결과를 보고 다음을 정하면 좋겠습니다."),
        ("다른 곳 가격이 무너질까 걱정돼요", "정한 기간에만 주문 링크를 열고, 끝나면 바로 닫겠습니다. 가격을 글에 크게 적지 않거나 세트로 구성하는 방법도 있습니다."),
        ("샘플은 유료예요", "이해합니다. 제가 먼저 써 볼 샘플 값은 제가 내겠습니다. 인플루언서에게 보낼 샘플은 몇 개까지, 어떤 조건으로 가능한지 알려 주세요."),
        ("이번에는 어려워요", "답 주셔서 감사합니다. 더 연락드리지 않겠습니다. 나중에 필요하시면 이 연락처로 편하게 말씀해 주세요.")),
    INFLUENCER: (
        ("샘플을 먼저 받을 수 있나요?", "네, 써 보시고 정하시면 됩니다. 받으실 곳을 알려 주시면 업체에 확인해 보내 드리겠습니다. 써 보신 뒤 마음에 들지 않으시면 진행하지 않으셔도 됩니다. 샘플을 돌려주셔야 하는지는 [업체 조건]입니다."),
        ("글 쓰는 값(원고료)도 주시나요?", "이번 제안은 팔린 만큼 수수료를 드리는 조건이고 원고료는 없습니다. 원고료가 꼭 필요하시면 업체에 가능한지 물어보고 답을 드리겠습니다."),
        ("돈은 언제 받나요?", "판매가 끝나고 교환과 반품이 정리되면 판매 수량과 금액을 적은 정산서를 먼저 보내 드립니다. 날짜는 합의서에 적고, 늦어질 일이 생기면 미리 알려 드리겠습니다."),
        ("배송이나 반품 문의는 누가 하나요?", "주문, 배송, 교환, 반품은 [맡는 곳]에서 맡습니다. 댓글이나 메시지로 문의가 오면 [연락처]로 안내해 주시면 됩니다."),
        ("다른 분도 같은 상품을 파나요?", "같은 기간에 다른 분이 이 상품을 여는지 업체에 확인해 알려 드리겠습니다. 기간이 겹치지 않게 날짜를 먼저 잡아 두겠습니다."),
        ("이미 다른 일정이 있어요", "일정이 있으시군요. 다음에 비는 때를 알려 주시면 그때에 맞춰 준비하겠습니다. 이번에는 더 연락드리지 않겠습니다."))}


def materials_message(company_id: int, seller: dict | None = None, db=None, product: str = "") -> str:
    """The facts a post is written from, asked once instead of in ten messages."""
    company = broker.get_partner(company_id, db)
    broker._may_write(company)
    wanted = ("상품을 한 줄로 소개하는 말", "평소 가격과 공동구매 가격, 온라인에서 가장 싼 가격", "준비한 수량과 더 만드는 데 걸리는 날", "보내는 날, 택배사, 섬 지역 추가 배송비",
              "교환과 반품을 맡는 곳과 연락처", "가장 만족한 손님은 어떤 분이었는지", "써 보는 모습의 사진이나 영상, 그리고 써도 되는 범위", "인증서, 시험 성적서, 신고 번호 (해당하면)",
              "쓰면 안 되는 말과 올리면 안 되는 곳", "이번에 얼마나 팔리면 다음에도 하고 싶으신지")
    return "\n".join([f"안녕하세요, {company['name']} 담당자님. {broker._sender(seller)}입니다.", "", f"{product or '[상품 이름]'} 공동구매를 준비하려고 합니다. 아래 자료를 보내 주시면 한 번에 준비하겠습니다.", "",
                      *(f"{number}. {text}" for number, text in enumerate(wanted, 1)), "", "없는 자료는 ‘없음’이라고만 적어 주셔도 됩니다."])


def result_message(deal_id: int, side: str, seller: dict | None = None, db=None) -> str:
    """The result, told to one side, with the question whether to do it again."""
    deal = broker.get_deal(deal_id, db)
    if deal["stage"] not in (SETTLING, DONE):
        raise ValueError("정산을 시작한 다음에 결과를 보낼 수 있습니다.")
    partner = broker.get_partner(deal["company_id"] if side == COMPANY else deal["influencer_id"], db)
    broker._may_write(partner)
    name = f"{partner['name']} 담당자님" if side == COMPANY else f"{partner['name']}님"
    lines = [f"안녕하세요, {name}. {broker._sender(seller)}입니다.", "", f"{deal['title']} 공동구매 결과를 알려 드립니다.", f"- 기간: {deal['start_on']} ~ {deal['end_on']}",
             f"- 판매: {deal['final_count']:,}개, {deal['final_sales']:,}원 (취소와 반품을 뺀 숫자)", "- 손님이 자주 물어본 것: [질문]", "- 다음에 고칠 것: [한 가지]", ""]
    return "\n".join(lines + ["다시 연다면 [한두 달 뒤]가 어떨까요? 준비할 수량과 이번에 바꾸고 싶은 조건을 알려 주세요." if side == COMPANY else
                              "함께해 주셔서 감사합니다. 다시 여신다면 언제가 좋으신지, 다음에 소개하고 싶은 상품이 있는지 알려 주세요."])


def last_time(influencer_id: int, db=None) -> str:
    """The first line for someone we already finished a sale with; empty for a new person."""
    past = next((deal for deal in broker.list_deals(db) if deal["influencer_id"] == influencer_id and deal["stage"] == DONE and deal["final_count"]), None)
    return f"지난번 {past['title']} 공동구매를 함께해 주셔서 감사했습니다. 덕분에 {past['final_count']:,}개가 팔렸습니다." if past else ""


def timeline(deal: dict) -> list[tuple[date, str]]:
    """What happens on which day, from the sample to the money."""
    if not deal["start_on"] or not deal["end_on"]:
        return []
    start, end = date.fromisoformat(deal["start_on"]), date.fromisoformat(deal["end_on"])
    rows = [(start - timedelta(14), "샘플이 도착했는지 확인하고, 써 본 느낌과 질문을 모읍니다."), (start - timedelta(7), "소개 글과 광고 표시를 함께 봅니다. 업체에 재고를 다시 묻습니다."),
            (start - timedelta(3), "예고 글을 올립니다. 주문 링크로 직접 들어가 가격과 옵션을 확인합니다."), (start, "여는 날입니다. 첫 한 시간은 주문이 제대로 들어오는지 지켜봅니다.")]
    if (end - start).days >= 2:
        rows.append((start + timedelta((end - start).days // 2), "자주 나온 질문에 답하는 글을 올리고 남은 수량을 확인합니다."))
    if end > start:
        rows.append((end, "오늘 끝난다고 알리고, 밤에 주문 링크를 닫습니다."))
    return rows + [(end + timedelta(1), "업체에서 주문 목록을 받아 넣습니다."), (end + timedelta(7), "배송이 끝났는지, 교환과 반품이 남았는지 묻습니다."),
                   (end + timedelta(deal["settle_days"]), "정산하기로 한 날입니다. 양쪽에 결과를 보냅니다.")]


# ---- any other mall: how many must be sold ------------------------------------------------------------------------------

def shop_plan(goal: float, price: float, cost: float, ship: float, fee_percent: float, ad_percent: float = 0, return_percent: float = 0,
              return_cost: float = 0, *, vat: bool = True, costs: float = 0) -> dict:
    """What one sale leaves, and how many a month's goal needs.  With VAT, all sums hold a tenth that is not mine."""
    if price <= 0 or cost < 0 or goal <= 0:
        raise ValueError("목표, 판매가, 상품값을 넣어 주세요.")
    if min(ship, fee_percent, ad_percent, return_percent, return_cost, costs) < 0 or return_percent > 100:
        raise ValueError("숫자를 0 이상으로 넣어 주세요.")
    parts = {"상품값": cost, "배송비": ship, "쇼핑몰 수수료": price * fee_percent / 100, "광고비": price * ad_percent / 100, "반품으로 잃는 돈": return_cost * return_percent / 100}
    before = price - sum(parts.values())
    if vat:
        parts["내야 할 부가세"] = before - before / 1.1 if before > 0 else 0
    left = price - sum(parts.values())
    count = ceil(round((goal + costs) / left, 6)) if left > 0 else None
    return {"parts": parts, "left": left, "share": left / price * 100, "count": count, "per_day": ceil(count / 30) if count else None}
