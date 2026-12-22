"""A field to begin with and makers to ask first, chosen for someone who has never sold anything.

The makers' facts were read on their own public pages on ``CHECKED``.  None of them has agreed to
anything, and only addresses they publish for customers or partners are kept here.
"""
from __future__ import annotations

from . import broker

CHECKED = "2026-12-22"
FIELD = "주방·살림"
TITLE = "주방·살림 소품"
WHY = (
    "반품이 적은 편입니다. 오래된 국내 연구에서 주방용품·유아완구의 반품은 5.5%, 옷은 19.5%였습니다.",
    "업체 쇼핑몰에서 결제하면 건강식품처럼 따로 받아야 할 판매 교육이나 영업신고가 없습니다.",
    "소개할 사람이 많습니다. 공동구매를 모아 보여 주는 ‘인공’에서 먼저 나오는 계정 24개 중 12개가 주방·청소 상품을 다뤘습니다.",
    "짧은 영상으로 좋은 점을 보여 주기 쉽고, 상하거나 녹지 않습니다.")
CARE = "한 개에 1만 원짜리는 남는 돈이 적습니다. 3만 원이 넘는 세트로 묶을 수 있는지부터 물어보세요."
HONEST = "분야별 공동구매 매출을 공개한 통계는 찾지 못했습니다. 위 자료를 견주어 처음 하기에 덜 위험한 쪽을 고른 것이고, 팔린다는 보장은 아닙니다."
OTHERS = (
    ("식품", "두 번째로 해 볼 분야", "공동구매 다섯 건 중 한 건이 식품일 만큼 많고 다시 삽니다. 한 번에 1만 원대가 많아 적게 남고, 상하면 환불해야 합니다."),
    ("육아용품", "두 번째로 해 볼 분야", "여는 계정이 많습니다. 어린이 제품은 안전 인증을 확인해야 하고, 큰 브랜드와 겨루게 됩니다."),
    ("건강식품", "익숙해진 다음", "값이 비싸 한 개에 많이 남을 수 있습니다. 광고 문구를 미리 심의받아야 해서 처음에는 어렵습니다."),
    ("뷰티", "익숙해진 다음", "수수료는 높은 편이지만 비슷한 상품이 많고, 효과를 말하는 문구를 조심해야 합니다."),
    ("옷", "권하지 않음", "사이즈 때문에 반품이 많습니다. 팔린 것처럼 보여도 정산할 때 크게 줄어듭니다."))
SOURCES = (("반품 비율 연구", "https://www.koreascience.or.kr/article/JAKO201021734882564.pdf"), ("인공에서 공동구매 여는 계정", "https://insta-gong.com/influencers"),
           ("식품 공동구매 집계", "https://1point.kr/blog/insights/food-groupbuy-influencer-guide/"))


def _maker(name, link, contact, product, price, hook, note, first=False) -> dict:
    return {"name": name, "link": link, "contact": contact, "product": product, "price": price, "hook": hook, "note": note, "first": first}


# In the order to ask.  ``hook`` goes into the first letter, so it holds only what the maker's page says.
MAKERS = (
    _maker("데이락", "https://daylock.kr/", "1daylock@naver.com / 070-8027-1212", "에코젠 밀폐용기 선물세트 10p", 54_900,
           "논패킹과 원터치 밀폐용기를 100% 국내에서 만드신다는 점을 보고 연락드렸습니다.", "1만 원대부터 5만 원대까지 세트가 이미 나뉘어 있어 구성을 정하기 쉽습니다.", True),
    _maker("도블레", "https://doblemall.co.kr/", "1899-7370 / 홈페이지 [문의하기]", "프리미어 항균 도마 3종 선물세트", 59_900,
           "칼집이 잘 나지 않는 도마를 직접 만들어 파신다는 점과 구매 후기를 보고 연락드렸습니다.", "제조사가 직접 운영하는 쇼핑몰이고 6만 원 가까운 세트가 있습니다.", True),
    _maker("실리만", "https://sillymann.com/", "https://sillymann.com/service/cooperation.php (광고/제휴 문의)", "똑똑 SUS 멀티찜기", 69_000,
           "실리콘 찜기와 조리도구를 다양하게 갖추신 점을 보고 연락드렸습니다.", "홈페이지에 제휴 문의와 대량구매 문의가 따로 있습니다. 이름이 알려진 곳이라 답이 늦을 수 있습니다.", True),
    _maker("하루의공간", "https://harugonggan.com/", "cs@harugonggan.com / 070-8098-8586", "항균 실리콘 도마", 23_330,
           "쌍둥이를 키우는 대표님이 직접 기획하신 새 실리콘 도마를 보고 연락드렸습니다.", "새 상품을 알리는 때라 이야기를 꺼내기 좋습니다.", True),
    _maker("탁가온", "https://tackaon.com/", "tackaon.info@gmail.com (홈페이지 [제휴문의])", "네모 유아 수저포크 풀세트", 19_000,
           "아이 성장 단계에 맞춘 실리콘 식기 구성을 보고 연락드렸습니다.", "조사한 날에도 공동구매가 열려 있었습니다. 방식을 이미 알지만 함께하는 중개인이 있을 수 있습니다.", True),
    _maker("동구밭", "https://www.donggubat.co.kr/", "collaboration@donggubat.com (마케팅 콜라보 문의)", "설거지바 기획세트", 0,
           "플라스틱을 줄인 포장과 발달장애인과 함께 일하시는 이야기를 보고 연락드렸습니다.", "협업 문의 메일이 따로 있습니다. 세제는 안전기준 신고번호를 받아 두세요."),
    _maker("디엠지팜", "https://dmzfarm.com/", "dmzfarmkorea@naver.com", "천연수세미 A등급 3개 세트", 10_000,
           "철원에서 수세미를 직접 재배하신다는 점을 보고 연락드렸습니다.", "이야깃거리가 분명한 작은 농장입니다. 값이 낮으니 큰 묶음이 가능한지 물어보세요."),
    _maker("별표수세미", "https://www.starsusemi.co.kr/", "help@trista.co.kr / 041-356-6201", "수세미 세트 (세트 제작 문의)", 0,
           "기획부터 생산, 포장까지 직접 하신다는 점을 보고 연락드렸습니다.", "제휴와 세트 제작을 받는 제조사입니다. 공동구매용 묶음을 만들 수 있는지 물어보세요."),
    _maker("가화", "https://www.gahwa.co.kr/", "gahwa3345@naver.com / 032-679-3535", "수세미·행주·샤워타올 묶음", 0,
           "제조시설을 갖춘 생활용품 전문 제조 기업이라는 소개를 보고 연락드렸습니다.", "공장이라 손님에게 한 개씩 보내 줄 수 있는지 먼저 확인해야 합니다."),
    _maker("지구사랑 작은실천", "https://www.smallactions.co.kr/", "hnoolee@naver.com / 031-473-2947", "국산 천연 수세미", 0,
           "국산 천연 수세미를 다루시는 사회적협동조합이라는 점을 보고 연락드렸습니다.", "작은 협동조합입니다. 준비할 수 있는 수량부터 물어보세요."))


def find(link: str) -> dict | None:
    """The maker behind an address, however it was typed."""
    return next((item for item in MAKERS if link and broker._same_link(item["link"]) == broker._same_link(link)), None)


def missing(db=None) -> list[dict]:
    """Makers not in the list yet; those the operator took out or marked as refusing count as known."""
    known = {broker._same_link(item["link"]) for item in broker.list_partners(broker.COMPANY, db, hidden=True) if item["link"]}
    return [item for item in MAKERS if broker._same_link(item["link"]) not in known]


def add(db=None) -> int:
    """Put the makers into the company list.  Pressing twice adds nothing, and nobody is contacted."""
    waiting = missing(db)
    for item in reversed(waiting):  # the newest entry is shown first
        price = f" {item['price']:,}원" if item["price"] else ""
        broker.save_partner({"role": broker.COMPANY, "name": item["name"], "link": item["link"], "contact": item["contact"], "category": FIELD,
                             "memo": f"먼저 물어볼 상품: {item['product']}{price}\n{item['note']}\n{CHECKED}에 홈페이지에서 확인함. 가격과 연락처는 바뀔 수 있습니다."}, db=db)
    return len(waiting)


def left_per_sale(price: int, my_tax: str = broker.GENERAL_TAX) -> int:
    """An example at 30 % from the maker and 20 % to the influencer; the real shares are still to be asked."""
    return round(broker.preview({"mode": broker.THEIRS, "price": price, "commission_percent": 30, "influencer_percent": 20}, 100, my_tax=my_tax)["profit"] / 100)
