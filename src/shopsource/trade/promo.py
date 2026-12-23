"""Bringing people to the shop: what to post on which day, with the words, tags, subtitles and links ready.

The program writes and counts; a person films, posts and answers.  CapCut and AdCreative.ai have no
public connection we could find, so CapCut gets a subtitle file it can import and the rest is text to paste.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from ..paths import EXPORT_DIR
from . import store, workshop
from .sheets import write_xlsx

MOST_TAGS = 5       # Instagram and TikTok both cut to five: https://metricool.com/blog/how-many-hashtags-to-use/
PLACES = {"tiktok": "틱톡", "reels": "인스타그램 릴스", "feed": "인스타그램 게시물", "shorts": "유튜브 쇼츠", "blog": "네이버 블로그"}
KOREAN_WEEK, ENGLISH_WEEK = ("reels", "feed", "shorts", "reels", "blog", "tiktok", "feed"), ("tiktok", "reels", "feed", "tiktok", "shorts", "reels", "feed")
ENGLISH_MALLS = {"shopify", "shopee"}
# title, what to film, first words in Korean, first words in English
ANGLES = (
    ("불편한 장면", "이 상품이 없을 때 번거로운 순간을 3초 찍고, 바로 쓰는 장면으로 넘깁니다.", "아직도 이렇게 하세요?", "Still doing it this way?"),
    ("쓰는 방법", "꺼내서 쓰기까지 끊지 않고 한 번에 찍습니다.", "쓰는 법, 10초면 끝나요", "How it works in 10 seconds"),
    ("크기 비교", "손, 물병, 휴대폰 옆에 놓고 돌려 보여 줍니다.", "생각보다 클까요, 작을까요?", "Bigger or smaller than you think?"),
    ("포장하는 모습", "주문 한 건을 상자에 넣는 모습을 위에서 찍습니다.", "오늘 나가는 주문, 같이 포장해요", "Pack an order with me"),
    ("자주 묻는 질문", "질문을 글자로 띄우고 상품으로 답합니다.", "이거 제일 많이 물어보세요", "The question I get most"),
    ("전과 뒤", "같은 자리, 같은 빛에서 쓰기 전과 뒤를 찍습니다. 효과를 꾸미지 마세요.", "딱 하나 바꿨어요", "I changed one thing"),
    ("솔직한 단점", "맞지 않는 사람을 먼저 말하고, 맞는 사람을 말합니다.", "이런 분은 사지 마세요", "Don't buy this if..."),
    ("가까이 보기", "재질과 마감을 창가 빛에서 천천히 보여 줍니다.", "가까이서 보면 이래요", "Up close"))


def _english(mall: str) -> bool:
    return mall in ENGLISH_MALLS


def _name(goods: dict, mall: str) -> str:
    return goods["extra"].get("name_en") or goods["name"] if _english(mall) else goods["name"]


def points(goods: dict) -> list[str]:
    """True reasons already written on the product page; never invented."""
    found = [re.sub(r"^[-•·]\s*", "", line.strip()) for line in goods["description"].splitlines() if re.match(r"^\s*[-•·]\s*\S", line)]
    return [line for line in found if "[" not in line and len(line) <= 60][:3]


def hashtags(goods: dict, mall: str, angle: int = 0) -> list[str]:
    """At most five: what it is, how people search for it, and one about the scene."""
    words = [word.strip() for word in str(goods["extra"].get("keywords") or "").split(",") if word.strip()]
    if _english(mall):
        words = [word for word in words if not re.search("[가-힣]", word)]
    name = _name(goods, mall).split()
    words += [" ".join(name[:2]), *name[:2]]
    scene = (("unboxing", "howto", "sizecheck", "packanorder") if _english(mall) else ("사용법", "크기비교", "포장브이로그", "살림템"))[angle % 4]
    tags = {}
    for word in [*words[:4], scene, *words[4:]]:
        tag = re.sub(r"[^\w가-힣]", "", word)
        if tag and not tag.isdigit() and len(tag) <= 30:
            tags.setdefault(tag.lower(), "#" + tag)
    return list(tags.values())[:MOST_TAGS]


def caption(goods: dict, mall: str, place: str, angle: int, *, sponsored: bool = False) -> str:
    title, _film, korean, english = ANGLES[angle % len(ANGLES)]
    name, reasons, tags = _name(goods, mall), points(goods), " ".join(hashtags(goods, mall, angle))
    if _english(mall):
        lines = [("Ad. " if sponsored else "") + english, "", name, *(f"- {line}" for line in reasons if not re.search("[가-힣]", line)), "", "Questions? Ask below and I'll answer.", "Link in bio." if place != "shorts" else "Link in the description.", "", tags]
    else:
        lines = [("[광고] " if sponsored else "") + korean, "", name, *(f"- {line}" for line in reasons), "", "궁금한 점은 댓글로 물어봐 주세요. 직접 답할게요.", "프로필 링크에서 볼 수 있습니다." if place != "blog" else "아래 링크에서 볼 수 있습니다.", "", tags]
    return "\n".join(lines)


def calendar(goods: list[dict], mall: str, start: date, days: int = 14) -> list[dict]:
    """One thing a day.  Products and angles take turns, so nothing repeats two days running."""
    if not goods:
        raise ValueError("홍보할 상품을 하나 이상 골라 주세요.")
    if not 1 <= days <= 60:
        raise ValueError("기간은 1일부터 60일까지 고를 수 있습니다.")
    week, rows = ENGLISH_WEEK if _english(mall) else KOREAN_WEEK, []
    for number in range(days):
        item, day = goods[number % len(goods)], start + timedelta(days=number)
        angle = (number + number // len(ANGLES) * (len(goods) > 1)) % len(ANGLES)
        place = week[day.weekday()]
        rows.append({"day": day, "place": place, "goods_id": item["goods_id"], "goods": item["name"], "angle": angle, "title": ANGLES[angle][0], "film": ANGLES[angle][1], "caption": caption(item, mall, place, angle)})
    return rows


def calendar_table(rows: list[dict], root: Path | None = None) -> Path:
    days = "월화수목금토일"
    return write_xlsx((root or EXPORT_DIR / "promo") / f"홍보달력_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx", ["날짜", "올릴 곳", "상품", "주제", "찍을 것", "글과 해시태그", "본 사람", "링크 누른 사람", "주문"],
                      [[f"{row['day']} ({days[row['day'].weekday()]})", PLACES[row["place"]], row["goods"], row["title"], row["film"], row["caption"], "", "", ""] for row in rows], title="홍보 달력",
                      notes=["올린 뒤 사흘째에 본 사람, 누른 사람, 주문 수를 적으세요.", "잘된 주제 하나를 골라 첫 장면만 바꿔 세 번 더 찍는 편이 새 주제를 찾는 것보다 쉽습니다."])


# ---- a short video ------------------------------------------------------------------------------------------------------------

def script(goods: dict, mall: str, angle: int = 0) -> list[dict]:
    """Fifteen seconds: start, end, what to film and the words on screen."""
    _title, film, korean, english = ANGLES[angle % len(ANGLES)]
    name, reasons = _name(goods, mall), points(goods)
    if _english(mall):
        reasons = [line for line in reasons if not re.search("[가-힣]", line)]
        words = [english, name, reasons[0] if reasons else "[one true reason to buy]", reasons[1] if len(reasons) > 1 else "[show the size]", "Ask me anything below"]
    else:
        words = [korean, name, reasons[0] if reasons else "[사실인 장점 하나]", reasons[1] if len(reasons) > 1 else "[크기를 보여 주는 말]", "궁금하면 댓글로 물어보세요"]
    shots = [film, "상품을 화면 가운데에 크게 보여 줍니다.", "그 장점이 보이는 장면을 가까이 찍습니다.", "손이나 물건 옆에 두어 크기를 보여 줍니다.", "쓰고 난 자리를 잠깐 멈춰 보여 줍니다."]
    times = ((0, 2.5), (2.5, 5), (5, 9), (9, 12.5), (12.5, 15))
    return [{"start": start, "end": end, "shot": shot, "words": text} for (start, end), shot, text in zip(times, shots, words)]


def srt(rows: list[dict]) -> str:
    """The words as a subtitle file, which CapCut on a computer can import."""
    stamp = lambda second: f"00:00:{int(second):02d},{round(second % 1 * 1000):03d}"
    return "\n".join(f"{number}\n{stamp(row['start'])} --> {stamp(row['end'])}\n{row['words']}\n" for number, row in enumerate(rows, 1))


def save_srt(goods: dict, rows: list[dict], root: Path | None = None) -> Path:
    if any("[" in row["words"] for row in rows):
        raise ValueError("[ ] 안을 먼저 채워 주세요. 빈칸이 자막에 그대로 나옵니다.")
    path = (root or EXPORT_DIR / "promo") / f"자막_{goods['goods_id']}_{datetime.now():%m%d_%H%M%S}.srt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(srt(rows), encoding="utf-8-sig")
    return path


VIRAL = ("첫 2초에 결과나 불편한 장면이 나오나요? 로고나 인사로 시작하면 넘깁니다.", "소리를 끄고 봐도 무슨 상품인지 알 수 있나요?", "한 영상에 말하고 싶은 것이 하나뿐인가요?",
         "마지막에 댓글을 달고 싶은 질문이 있나요?", "음악은 상업용으로 써도 되는 것인가요? 사업 계정은 상업용 음악 모음에서 고르세요.", "협찬이나 대가를 받았다면 맨 앞에 광고라고 적었나요?")
TAG_RULES = ("인스타그램과 틱톡은 이제 해시태그를 다섯 개까지만 받는다고 알려져 있습니다. 많이 붙이는 것보다 정확한 말 세 개에서 다섯 개가 낫습니다.",
             "글 첫 줄에 사람들이 찾는 말을 그대로 넣으세요. 요즘은 해시태그보다 글과 화면 속 글자로 찾습니다.", "상관없는 유행 해시태그는 넣지 마세요. 엉뚱한 사람이 보고 바로 넘기면 덜 보입니다.")
INSTAGRAM_SHOP = ("인스타그램을 비즈니스 계정으로 바꿉니다.", "쇼피파이는 관리자에서 Facebook & Instagram 앱을 넣고 상품 목록을 연결합니다. 카페24 같은 자사몰도 같은 방식입니다.",
                  "메타의 커머스 관리자에서 상품 목록 심사를 받습니다. 스마트스토어 주소만으로는 연결되지 않을 수 있습니다.", "승인되면 게시물과 릴스에 상품 태그를 붙입니다. 결제는 내 쇼핑몰에서 이루어집니다.",
                  "아직 안 되면 프로필 링크 하나에 상품 주소를 두고, 아래의 표시 붙은 링크로 어디서 왔는지 셉니다.")


# ---- search text and links ----------------------------------------------------------------------------------------------------------

def seo(goods: dict, mall: str, shop: str = "") -> dict:
    """Title, description and address for a search result, cut at whole words."""
    name, reasons, english = _name(goods, mall), points(goods), _english(mall)

    def cut(text, most):
        text = " ".join(text.split())
        return text if len(text) <= most else text[:most + 1].rsplit(" ", 1)[0].rstrip(" ,-|") if " " in text[:most] else text[:most]

    tail = f" | {shop.strip()}" if shop.strip() else ""
    if english:
        reasons = [line for line in reasons if not re.search("[가-힣]", line)]
    text = ". ".join([name, *reasons]) + (". See sizes, photos and shipping times." if english else ". 크기, 사진, 배송 안내를 확인하세요.")
    slug = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-")[:60] if english else ""
    return {"title": cut(name, 60 - len(tail)) + tail, "text": cut(text, 155), "address": slug, "photo": cut(name, 100)}


def link(address: str, place: str, name: str) -> str:
    """The shop's address with a mark that shows where a visitor came from."""
    parts = urlsplit(address.strip() if "://" in address else "https://" + address.strip())
    if parts.scheme not in ("http", "https") or "." not in parts.netloc or re.search(r"\s", parts.netloc):
        raise ValueError("상품이나 쇼핑몰 주소를 https:// 부터 넣어 주세요.")
    campaign = re.sub(r"[^\w가-힣-]+", "-", name.strip())[:40].strip("-") or "post"
    marks = {"utm_source": place, "utm_medium": "social", "utm_campaign": campaign}
    kept = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key not in marks]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept + list(marks.items()), quote_via=quote), parts.fragment))


# ---- mail ----------------------------------------------------------------------------------------------------------------------------

MAILS = {
    "welcome": ("가입 인사", "가입한 바로 뒤", "반갑습니다. {shop}입니다", "안녕하세요, {shop}입니다.\n\n저희는 [무엇]을 고르고 [어떤 기준]으로 확인해 보냅니다.\n처음이시라면 {item}부터 보시면 됩니다.\n\n궁금한 점은 이 메일에 답장해 주세요. 직접 답합니다.",
                "Welcome to {shop}", "Hi,\n\nThanks for joining {shop}. We pick [what] and check every item for [what you check].\nNew here? Start with {item}.\n\nJust reply to this email if you have a question. A real person will answer."),
    "cart": ("장바구니에 두고 갔을 때", "4시간 뒤, 그다음 날 한 번 더", "담아 두신 상품이 있습니다", "안녕하세요, {shop}입니다.\n\n{item}을(를) 담아 두고 가셨습니다. 크기나 배송이 걱정되셨다면 아래를 봐 주세요.\n- 크기: [크기]\n- 도착: [며칠]\n- 반품: [기준]\n\n[장바구니로 가기]",
             "You left something behind", "Hi,\n\nYou left {item} in your cart. In case something was unclear:\n- Size: [size]\n- Delivery: [days]\n- Returns: [policy]\n\n[Return to cart]"),
    "after": ("받은 뒤 확인", "도착하고 3일 뒤", "잘 받으셨나요?", "안녕하세요, {shop}입니다.\n\n{item}은(는) 잘 도착했나요? 문제가 있으면 답장해 주세요. 먼저 해결하겠습니다.\n쓰시는 방법: [한 줄]\n\n괜찮으셨다면 좋은 점과 아쉬운 점을 솔직하게 남겨 주세요.",
              "Did everything arrive okay?", "Hi,\n\nDid your {item} arrive safely? If anything is wrong, just reply and we'll fix it first.\nQuick tip: [one line]\n\nIf you have a minute, an honest review, good or bad, helps other buyers."),
    "again": ("오랜만에 소식", "마지막 구매 60일 뒤", "그동안 새로 들어온 것", "안녕하세요, {shop}입니다.\n\n{item}을(를) 사신 뒤 새로 들어온 상품이 있습니다.\n- [새 상품 하나와 이유]\n\n다 쓰셨다면 여기서 다시 사실 수 있습니다: [주소]",
              "What's new since your last order", "Hi,\n\nSince you bought {item}, we've added something you may like:\n- [one new item and why]\n\nNeed a refill? You can order again here: [link]"),
}
MAIL_RULES = {"ko": ("광고 메일은 미리 동의한 분에게만 보내세요.", "제목 맨 앞에 (광고)를 붙이고, 본문에 보내는 사람 이름과 연락처, 무료로 그만 받는 방법을 넣어야 합니다.", "밤에는 보내지 마세요. 밤 시간 광고는 따로 동의를 받아야 한다고 안내합니다. 자세한 기준은 한국인터넷진흥원 안내서에서 확인하세요."),
              "en": ("미국 손님에게 보내는 광고 메일에는 실제 우편 주소와 그만 받기 링크가 있어야 합니다.", "제목이 내용과 달라서는 안 됩니다.", "쇼피파이의 자동 메일 기능에 붙여 넣으면 그만 받기 링크가 자동으로 들어갑니다. 주소는 샵 설정에 적어 두세요.")}


def mail(kind: str, mall: str, shop: str, goods: dict | None) -> dict:
    title, when, *_rest = MAILS[kind]
    korean, body, english, english_body = _rest
    names = {"shop": shop.strip() or ("[shop name]" if _english(mall) else "[샵 이름]"), "item": _name(goods, mall) if goods else ("[product]" if _english(mall) else "[상품]")}
    subject, text = (english, english_body) if _english(mall) else (korean, body)
    if _english(mall):
        text += "\n\n{shop}\n[postal address]\n[Unsubscribe]"
    elif kind in ("welcome", "cart", "again"):
        subject, text = "(광고) " + subject, text + "\n\n보내는 곳: {shop} [연락처]\n그만 받기: [무료 수신거부 주소]"
    return {"title": title, "when": when, "subject": subject.format(**names), "text": text.format(**names)}


# ---- the brand ---------------------------------------------------------------------------------------------------------------------------

def brand_lines(name: str, things: str, buyer: str, promise: str) -> list[str]:
    """Plain English messages from the operator's own answers."""
    name, things, buyer, promise = (" ".join(str(value or "").split()) for value in (name, things, buyer, promise))
    if not name or not things:
        raise ValueError("샵 이름과 파는 것을 영어로 넣어 주세요.")
    buyer = buyer or "[who it is for]"
    promise = promise or "[what you always check]"
    return [f"{things[:1].upper() + things[1:]} for {buyer}.", f"{name}: {things} we'd keep ourselves.", f"Simple {things}. {promise[:1].upper() + promise[1:]}."]


def brand_request(name: str, things: str, buyer: str, promise: str) -> str:
    return "\n".join(["미국 손님에게 파는 작은 온라인 샵의 브랜드를 정하려고 합니다.", "", f"- 샵 이름: {name or '[아직 없음]'}", f"- 파는 것: {things or '[파는 것]'}", f"- 살 사람: {buyer or '[살 사람]'}", f"- 지킬 약속: {promise or '[약속]'}", "", "[부탁]",
                      "1. 이름이 없으면 영어 이름 10개. 발음하기 쉽고 두 단어 안쪽으로, 뜻과 함께 주세요.", "2. 한 줄 소개 5개와 샵 소개 글 80단어", "3. 색 세 가지(#코드), 글꼴 느낌, 말투 규칙 세 가지", "4. 로고 그림 AI에 넣을 영어 부탁 글 3개. 글자 없이 단순한 기호로, 한 가지 색으로 해 주세요.", "",
                      "[지킬 것]", "- 이미 있는 유명 상표와 비슷한 이름은 빼고, 의심되면 [상표 확인]을 붙여 주세요.", "- 설립 연도, 수상, 손님 수처럼 확인할 수 없는 말은 쓰지 마세요.", "- 영어 문장 아래에 한국어 뜻을 붙여 주세요."])


NAME_CHECKS = (("미국 상표 찾기 (USPTO)", "https://tmsearch.uspto.gov/"), ("한국 상표 찾기 (KIPRIS)", "https://www.kipris.or.kr/"))


def text_findings(text: str, goods: dict | None):
    return workshop.answer_findings(text, goods["kind"] if goods else store.GENERAL, bool(goods and goods["extra"].get("functional")))
