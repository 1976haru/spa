"""The tool for each step of the course: words, names, page texts, checks, sums and ready answers.

Everything runs on this computer without keys or fees.  AI is used by copying a prepared request
into any free chat service and pasting the answer back, where it is checked before it is saved.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import median

from . import store
from .rules import Finding, STOP, WARN, wording
from .sheets import _heading, _text, read_table

TOOLS = {
    "keywords": ("검색어 고르기", "search", "사람들이 찾는 말 가운데 처음 하기에 알맞은 말을 골라 줍니다."),
    "rivals": ("경쟁 상품 비교", "compare_arrows", "다른 상품 다섯 개와 값, 후기를 견줘 내가 채울 점을 찾습니다."),
    "names": ("상품 이름 만들기", "title", "쇼핑몰마다 다른 글자 수에 맞춰 이름과 검색어를 만듭니다."),
    "page": ("AI에게 부탁할 글", "auto_awesome", "상세페이지, 영상 대본, 사진 부탁 글을 만들고 답을 검사합니다."),
    "words": ("광고 문구 검사", "spellcheck", "식품과 화장품에 쓸 수 없는 말을 찾아 줍니다."),
    "sums": ("남는 돈 계산", "calculate", "수수료, 배송비, 반품을 빼고 얼마가 남는지 봅니다."),
    "supplier": ("공급처에 물어볼 글", "forum", "분야마다 꼭 물어야 할 것을 글로 만들어 줍니다."),
    "ads": ("광고비 계산", "campaign", "한 번 누를 때 얼마까지 써도 되는지 봅니다."),
    "check": ("성적 진단", "insights", "이름, 사진, 값 중 무엇을 고칠지 알려 줍니다."),
    "replies": ("손님 답변 모음", "support_agent", "늦은 배송, 파손, 반품에 답할 글입니다."),
    "season": ("제철과 행사 달력", "calendar_month", "지금 준비할 상품과 행사를 보여 줍니다."),
}


# ---- words people search for ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Word:
    word: str
    volume: int                 # searches in a month
    rivals: int | None = None   # products found for it, when the operator looked it up
    level: str = ""             # the source's own word for how fierce it is


SMALL, LARGE, FEW_RIVALS = 1_000, 30_000, 10  # a beginner's band one seller guide gives; no mall publishes such a rule
_HEAD = {"word": ("연관키워드", "키워드", "검색어", "단어"), "pc": ("월간검색수pc", "pc검색수", "pc"), "mobile": ("월간검색수모바일", "모바일검색수", "모바일", "mobile"),
         "volume": ("월간검색수", "검색수", "검색량", "총검색수", "합계"), "rivals": ("상품수", "상품량", "경쟁상품수"), "level": ("경쟁정도", "경쟁강도")}


def _count(value) -> int:
    text = _text(value).replace(",", "").strip()
    if text.startswith("<"):
        return 5  # '< 10' in Naver's table
    number = re.search(r"\d+(?:\.\d+)?", text)
    return round(float(number.group())) if number else 0


def read_words(table: list[list]) -> list[Word]:
    """Rows of a keyword table, from a file or pasted; the heading may be anywhere in the first lines."""
    for top, row in enumerate(table[:10]):
        names = [_heading(cell) for cell in row]
        places = {key: next((index for index, name in enumerate(names) if name in known), None) for key, known in _HEAD.items()}
        if places["word"] is not None:
            below = [_heading(cell) for cell in table[top + 1]] if top + 1 < len(table) else []
            if places["pc"] is None and "pc" in below and "모바일" in below:  # a heading over two rows
                places |= {"pc": below.index("pc"), "mobile": below.index("모바일")}
                top += 1
            break
    else:
        top, places = -1, {"word": 0, "volume": 1, "rivals": 2, "pc": None, "mobile": None, "level": None}
    cell = lambda row, key: row[places[key]] if places[key] is not None and places[key] < len(row) else None
    found: dict[str, Word] = {}
    for row in table[top + 1:]:
        word = " ".join(_text(cell(row, "word")).split())
        if not word or len(word) > 40 or word.replace(",", "").isdigit():
            continue
        split = places["pc"] is not None and places["mobile"] is not None
        volume = _count(cell(row, "pc")) + _count(cell(row, "mobile")) if split else _count(cell(row, "volume"))
        rivals = _count(cell(row, "rivals")) if _text(cell(row, "rivals")) else None
        found.setdefault(word.replace(" ", "").lower(), Word(word, volume, rivals, _text(cell(row, "level"))))
    if not found:
        raise ValueError("검색어를 찾지 못했습니다. 첫 줄에 연관키워드와 월간검색수가 있는 표를 넣어 주세요.")
    return list(found.values())


def words_from_file(data: bytes, filename: str) -> list[Word]:
    return read_words(read_table(data, filename))


def words_from_text(text: str) -> list[Word]:
    """Lines pasted from a table, or typed as 'word, searches, products'."""
    table = []
    for line in text.splitlines():
        if line.strip():
            line = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", line)
            table.append([part.strip() for part in (line.split("\t") if "\t" in line else line.split(","))])
    return read_words(table)


def judge_words(words: list[Word], kind: str = store.GENERAL, *, leave_out: str = "") -> list[dict]:
    """Best first.  Words an advert may not use are kept at the end with the reason, never silently dropped."""
    unwanted = [part.strip().lower() for part in re.split(r"[,\n]", leave_out) if part.strip()]
    rows = []
    for item in words:
        stop = next((finding.text for finding in wording(item.word, kind) if finding.level in (STOP, WARN)), "")
        out = next((part for part in unwanted if part in item.word.lower()), "")
        ratio = item.rivals / item.volume if item.rivals is not None and item.volume else None
        if stop or out:
            score, verdict = -1, "쓰지 마세요: " + ("광고에 쓰기 위험한 말" if stop else f"빼기로 한 말 ‘{out}’")
        elif item.volume < SMALL:
            score, verdict = 20, "찾는 사람이 적음"
        elif item.volume > LARGE:
            score, verdict = 30, "너무 큰 말. 이름 뒤쪽에만 쓰기"
        else:
            score, verdict = 60, "처음 하기에 알맞음"
        if score > 0:
            if ratio is not None:
                score += 30 if ratio <= FEW_RIVALS else 10 if ratio <= FEW_RIVALS * 5 else -15
                verdict += f" · 검색 한 번에 상품 {ratio:,.1f}개"
            else:
                score += {"낮음": 20, "중간": 10, "높음": 0}.get(item.level, 0)
                verdict += f" · 광고 경쟁 {item.level}" if item.level else ""
            score += min(10, len(item.word.replace(" ", "")))  # longer words say more clearly what is wanted
        rows.append({"word": item.word, "volume": item.volume, "rivals": item.rivals, "score": score, "verdict": verdict, "ok": score >= 60})
    return sorted(rows, key=lambda row: (-row["score"], -row["volume"]))


# ---- product names -------------------------------------------------------------------------------------------

# most: the longest name we make.  ``tags``: how many search words the mall takes.  Limits marked in ``note``.
NAME_RULES = {
    "smartstore": {"label": "스마트스토어", "most": 50, "tags": 10, "tag_most": 20, "note": "50자 안쪽이 좋습니다. 기호는 [ ] ( ) - / 만 씁니다."},
    "coupang": {"label": "쿠팡", "most": 100, "tags": 20, "tag_most": 20, "note": "휴대폰에서는 뒤가 잘리니 중요한 말을 앞에 둡니다."},
    "shopee": {"label": "쇼피 (영어)", "most": 100, "tags": 10, "tag_most": 20, "note": "무엇인지, 특징, 크기 순서로 씁니다."},
    "qoo10": {"label": "큐텐 (우리말로 먼저)", "most": 50, "tags": 10, "tag_most": 20, "note": "우리말로 정한 다음 큐텐 화면의 [일본어 이름 만들기]로 옮깁니다."},
    "shopify": {"label": "쇼피파이 (영어)", "most": 70, "tags": 10, "tag_most": 30, "note": "검색 결과에서 잘리지 않게 70자 안쪽으로 만듭니다."},
}
_PUFF = re.compile(r"무료\s*배송|최저가|특가|세일|할인|이벤트|사은품|당일\s*발송|1위|베스트|강추|best\s*seller|free\s*shipping|on\s*sale|cheapest", re.I)
_SIGNS = re.compile(r"[^\w\s\[\]()\-/.%&+]")


def _clean(text) -> list[str]:
    return _SIGNS.sub(" ", _PUFF.sub(" ", str(text or ""))).split()


def make_names(mall: str, *, brand: str = "", words: list[str], details: str = "", capacity: str = "") -> list[str]:
    """Up to three names: brand, searched words, details, size; every word once and never cut in the middle."""
    rule = NAME_RULES.get(mall, NAME_RULES["smartstore"])
    words = [" ".join(_clean(word)) for word in words if _clean(word)]
    if not words:
        raise ValueError("이름에 넣을 말을 하나 이상 넣어 주세요.")
    size, names = _clean(capacity), []
    for turn in range(min(3, len(words))):
        order = [words[0], *(words[1:] if turn == 0 else words[1 + turn:] + words[1:1 + turn])] if turn < 2 else [words[1], words[0], *words[2:]]
        room = rule["most"] - len(" ".join(size)) - bool(size)
        used, seen = [], {part.lower() for part in size}
        for part in [*_clean(brand), *(piece for word in order for piece in word.split()), *_clean(details)]:
            if part.lower() not in seen and len(" ".join([*used, part])) <= room:
                used.append(part)
                seen.add(part.lower())
        name = " ".join([*used, *size])
        if name and name not in names:
            names.append(name)
    return names


def make_tags(mall: str, words: list[str]) -> list[str]:
    rule, tags = NAME_RULES.get(mall, NAME_RULES["smartstore"]), {}
    for word in words:
        tag = "".join(_clean(word)) if mall not in ("shopee", "shopify") else " ".join(_clean(word))
        if tag and len(tag) <= rule["tag_most"]:
            tags.setdefault(tag.lower(), tag)
    return list(tags.values())[:rule["tags"]]


def name_findings(mall: str, name: str, kind: str = store.GENERAL, functional: bool = False) -> list[Finding]:
    rule, found = NAME_RULES.get(mall, NAME_RULES["smartstore"]), []
    if len(name) > rule["most"]:
        found.append(Finding(WARN, f"{len(name)}자입니다. {rule['most']}자 안쪽으로 줄여 보세요."))
    puff = _PUFF.search(name)
    if puff:
        found.append(Finding(WARN, f"이름에는 ‘{puff.group()}’ 같은 홍보 말을 빼세요."))
    repeated = {part for part in name.lower().split() if name.lower().split().count(part) > 1}
    if repeated:
        found.append(Finding(WARN, f"같은 말이 되풀이됩니다: {', '.join(sorted(repeated))}"))
    if _SIGNS.search(name):
        found.append(Finding(WARN, f"빼는 것이 좋은 기호가 있습니다: {_SIGNS.search(name).group()}"))
    return found + wording(name, kind, functional)


# ---- requests for an AI chat ----------------------------------------------------------------------------------

REQUESTS = {"page": "상세페이지 글", "video": "15초 영상 대본", "photo": "사진 찍을 목록", "post": "소개 글과 첫마디"}
_ENGLISH = {"shopee", "shopify"}
_BANS = {store.HEALTH: "병을 막거나 낫게 한다는 말, 체험담, 살이 빠진다는 말, 의사 추천은 쓰지 마세요.",
         store.FARM: "먹으면 병에 좋다는 말은 쓰지 마세요. 원산지와 무게는 아래에 적힌 그대로만 쓰세요.",
         store.BEAUTY: "아토피, 여드름 치료, 재생, 독소 배출, 면역 같은 의학 표현을 쓰지 마세요. 미백, 주름 개선, 자외선 차단은 기능성화장품이라고 적힌 경우에만 쓰세요."}


def ask_ai(what: str, goods: dict, mall: str = "", *, buyer: str = "", worries: str = "") -> str:
    """A complete request to paste into a chat.  Only facts already written down go in; gaps are named."""
    if what not in REQUESTS:
        raise ValueError("무엇을 만들지 골라 주세요.")
    extra = goods["extra"]
    facts = [(label, value) for label, value in (("상품", goods["name"]), ("용량·무게", extra.get("capacity")), ("원산지", extra.get("origin")), ("제조사", extra.get("maker")),
             ("원재료·전성분", extra.get("ingredients")), ("보관 방법", extra.get("storage")), ("소비기한·사용기한", extra.get("expiry")), ("기능성화장품", "예" if extra.get("functional") else ""),
             ("지금 있는 설명", goods.get("description"))) if value]
    shape = {"page": ["순서대로 써 주세요.", "1. 첫 줄: 누구의 어떤 불편을 덜어 주는지 한 문장", "2. 사는 이유 세 가지. 이유마다 제목 한 줄과 설명 두 줄", "3. 걱정하는 점과 솔직한 답",
                      "4. 크기, 구성, 쓰는 방법", "5. 이런 분께는 맞지 않아요 한두 줄", "6. 배송과 교환 안내에 들어갈 빈칸", "7. 자주 묻는 질문 세 개와 답"],
             "video": ["세로 영상 15초 대본을 세 가지로 써 주세요.", "표로 나눠 주세요: 초, 화면에 보일 장면, 자막, 말", "첫 2초에는 불편한 장면이나 결과를 보여 주세요.", "혼자 휴대폰으로 찍을 수 있어야 합니다."],
             "photo": ["찍을 사진 8장을 순서대로 적어 주세요.", "대표 사진은 흰 배경에 상품만 나오게 해 주세요.", "나머지는 크기 비교, 쓰는 장면, 재질 확대, 구성품, 포장 상태를 넣어 주세요.", "휴대폰과 창가 빛으로 찍는 방법을 한 줄씩 적어 주세요."],
             "post": ["인스타그램 소개 글 세 가지를 써 주세요.", "글마다 첫마디는 25자 안쪽으로 다르게 써 주세요.", "광고나 협찬이면 맨 앞에 [광고]를 넣어 주세요.", "마지막 줄은 댓글로 물어보게 하는 질문으로 끝내 주세요."]}[what]
    lines = [f"온라인 쇼핑몰에 쓸 {REQUESTS[what]}이 필요합니다.", "", "[상품 정보]", *(f"- {label}: {str(value).strip()[:1500]}" for label, value in facts)]
    if buyer.strip():
        lines.append(f"- 살 사람: {buyer.strip()[:200]}")
    if worries.strip():
        lines += ["", "[비슷한 상품에 달린 나쁜 후기]", worries.strip()[:1500], "이 걱정에 답하되, 우리 상품이 해결한다는 근거가 없으면 [확인 필요]라고 쓰세요."]
    lines += ["", "[부탁]", *shape, "", "[지킬 것]", "- 위에 없는 숫자, 인증, 수상, 후기를 지어내지 마세요. 모르는 것은 [확인 필요]라고 쓰세요.",
              "- 최고, 1위, 100% 같은 말은 쓰지 마세요.", *([f"- {_BANS[goods['kind']]}"] if goods["kind"] in _BANS else []),
              "- 미국과 동남아 손님이 읽을 쉬운 영어로 쓰고, 아래에 한국어 뜻을 붙여 주세요." if mall in _ENGLISH else "- 중학생도 읽을 수 있는 쉬운 한국어로, 한 문장은 짧게 써 주세요."]
    return "\n".join(lines)


def answer_findings(text: str, kind: str = store.GENERAL, functional: bool = False) -> list[Finding]:
    found = wording(text, kind, functional)
    if re.search(r"\[[^\]\n]{1,40}\]", text):
        found.append(Finding(WARN, "[ ] 안이 아직 비어 있습니다. 확인해서 채우거나 지우세요."))
    boast = re.search(r"최고|1위|유일|100\s*%|완벽|best in the world|#1|guaranteed", text, re.I)
    if boast:
        found.append(Finding(WARN, f"증명할 자료가 없으면 빼야 하는 말입니다: “{boast.group()}”"))
    return found


# ---- other products ----------------------------------------------------------------------------------------------

def compare(price: float, rivals: list[dict]) -> dict:
    """``rivals``: price including shipping, reviews and what unhappy buyers said."""
    rivals = [row for row in rivals if row.get("price")]
    if len(rivals) < 3:
        raise ValueError("비슷한 상품을 세 개 이상 적어 주세요.")
    prices, reviews = sorted(row["price"] for row in rivals), [row.get("reviews") or 0 for row in rivals]
    middle, lines = median(prices), []
    if price:
        cheaper = sum(value < price for value in prices)
        lines.append(f"내 값보다 싼 상품이 {len(prices)}개 중 {cheaper}개입니다. 가운데 값은 {middle:,.0f}입니다.")
        if price > middle * 1.15:
            lines.append("가운데 값보다 많이 비쌉니다. 구성을 늘리거나, 비싼 이유를 첫 사진에서 보여 주세요.")
        elif price < prices[0]:
            lines.append("가장 쌉니다. 남는 돈을 다시 계산하고, 값을 조금 올려도 되는지 보세요.")
        else:
            lines.append("값은 비슷한 자리에 있습니다. 값을 더 내리기보다 사진과 구성으로 다르게 하세요.")
    if median(reviews) >= 1000:
        lines.append("후기가 1,000개 넘는 상품이 많습니다. 처음이라면 더 자세한 검색어로 옮기는 편이 낫습니다.")
    elif min(reviews) < 100:
        lines.append("후기가 100개도 안 되는 상품이 앞에 있습니다. 새 상품도 들어갈 틈이 있습니다.")
    worries = [str(row.get("worry") or "").strip() for row in rivals if str(row.get("worry") or "").strip()]
    if worries:
        lines.append(f"나쁜 후기 {len(worries)}개를 상세페이지에서 먼저 답하세요. [AI에게 부탁할 글]에 함께 들어갑니다.")
    return {"middle": middle, "low": prices[0], "high": prices[-1], "lines": lines, "worries": "\n".join(f"- {text}" for text in worries)}


# ---- adverts and results ---------------------------------------------------------------------------------------------

def ad_plan(price: float, left: float, click: float, buys: float, budget: float) -> dict:
    """``left``: what one sale leaves before adverts.  ``buys``: buyers among 100 clicks.  Click cost includes VAT."""
    if price <= 0 or click <= 0 or not 0 < buys <= 100 or budget < 0:
        raise ValueError("판매가, 한 번 누르는 값, 100번 누를 때 사는 사람 수를 넣어 주세요.")
    if left <= 0:
        raise ValueError("광고를 빼고도 남는 돈이 없습니다. 광고보다 값이나 상품을 먼저 바꾸세요.")
    per_sale, clicks = click * 100 / buys, budget / click
    sold = clicks * buys / 100
    return {"per_sale": per_sale, "left_after": left - per_sale, "most_click": left * buys / 100, "needed_return": price / left * 100, "clicks": clicks, "sold": sold,
            "result": sold * left - budget, "test_budget": click * 100}


ENOUGH_SEEN, ENOUGH_CLICKS, LOW_CLICK, LOW_BUY = 1000, 100, 1.0, 1.0  # our starting lines, not a mall's rule


def diagnose(seen: float, clicks: float, orders: float, returns: float = 0) -> dict:
    """One place to fix, looked for in the order a customer meets it."""
    if min(seen, clicks, orders, returns) < 0 or clicks > seen or orders > clicks or returns > orders:
        raise ValueError("숫자를 확인해 주세요. 본 사람, 누른 사람, 산 사람, 반품 순서로 작아져야 합니다.")
    click, buy = (clicks / seen * 100 if seen else 0), (orders / clicks * 100 if clicks else 0)
    if seen < ENOUGH_SEEN:
        place, todo = "아직 본 사람이 적습니다", [("검색어를 더 자세한 말로 바꾸기", "keywords"), ("상품 이름 앞쪽에 찾는 말 넣기", "names"), ("상품 분류와 빈 정보 칸 모두 채우기", "")]
    elif click < LOW_CLICK:
        place, todo = "보고도 누르지 않습니다", [("대표 사진 바꾸기", "page"), ("비슷한 상품과 값 견주기", "rivals"), ("이름 첫 15자에 무엇인지 쓰기", "names")]
    elif clicks < ENOUGH_CLICKS:
        place, todo = "누른 사람이 100명이 될 때까지 기다리세요", [("아직 값이나 글을 바꾸지 않기", ""), ("영상 하나 더 올리기", "page")]
    elif buy < LOW_BUY:
        place, todo = "들어와서 사지 않습니다", [("나쁜 후기에 대한 답을 상세페이지 위쪽에 넣기", "page"), ("배송비를 넣은 값 견주기", "rivals"), ("첫 후기 부탁하기", "replies")]
    elif orders >= 10 and returns / orders > 0.1:
        place, todo = "반품이 많습니다", [("반품 이유를 적어 상세페이지에 먼저 알리기", "page"), ("포장과 품질을 공급처에 묻기", "supplier"), ("반품을 넣고 다시 계산하기", "sums")]
    else:
        place, todo = "잘 가고 있습니다", [("광고를 조금씩 시험하기", "ads"), ("묶음이나 어울리는 상품 더하기", "rivals"), ("다른 쇼핑몰에도 올리기", "")]
    return {"click": click, "buy": buy, "place": place, "todo": todo}


# ---- letters ------------------------------------------------------------------------------------------------------------

_ASK_ALL = ("공급가와 배송비, 부가세가 들어 있는지", "내가 지켜야 할 최저 판매가가 있는지", "주문은 몇 시까지, 어떤 방법으로 넘기면 되는지", "평소 며칠 만에 보내고 송장은 언제 주는지",
            "품절이 되면 언제 알려 주는지", "반품과 불량은 누가 받고 비용은 누가 내는지", "상품 사진과 설명을 써도 되는지", "먼저 받아 볼 견본이 있는지")
QUESTIONS = {
    store.GENERAL: (), store.HEALTH: ("건강기능식품인지 일반 식품인지, 품목제조신고번호", "심의를 받은 광고 문구와 심의번호", "보내는 상품의 남은 소비기한", "온라인 판매를 허락하는 쇼핑몰"),
    store.FARM: ("크기와 등급, 한 상자의 개수와 무게 기준", "하루에 보낼 수 있는 상자 수와 쉬는 날", "수확을 시작하고 끝내는 때", "상했을 때 사진을 언제까지 받고 어떻게 보상하는지", "원산지 증명 서류를 받을 수 있는지"),
    store.BEAUTY: ("포장에 적힌 화장품제조업자와 화장품책임판매업자", "전성분과 사용기한, 개봉 후 사용 기간", "기능성화장품이면 심사받거나 보고한 자료", "온라인에서 팔아도 된다는 확인", "피부에 문제가 생겼을 때 연락할 곳"),
    "MAKE": ("최소로 만들 수 있는 수량과 견본 비용", "내용물, 용기, 인쇄를 나눈 견적", "만드는 데 걸리는 날", "화장품이면 책임판매업 등록과 표시 문구를 어디까지 도와주는지", "불량이 나왔을 때 다시 만들어 주는 기준")}
ASK_KINDS = {store.GENERAL: "일반 상품", store.HEALTH: "건강식품", store.BEAUTY: "화장품", store.FARM: "농수산물", "MAKE": "내 상표로 만들기"}


def supplier_letter(kind: str, seller: dict, product: str = "") -> str:
    questions = [*QUESTIONS[kind], *(_ASK_ALL if kind != "MAKE" else ())]
    return "\n".join([f"안녕하세요. 온라인에서 상품을 파는 {seller.get('name') or '[내 상호]'}입니다.",
                      f"{product.strip() or '[상품 이름]'}{'을(를) 제 상표로 만들고 싶어' if kind == 'MAKE' else '을(를) 위탁으로 팔고 싶어'} 연락드렸습니다.", "",
                      "아래 내용을 알려 주시면 준비해서 다시 연락드리겠습니다.", *(f"{number}. {text}" for number, text in enumerate(questions, 1)), "",
                      "편하실 때 답 주시면 감사하겠습니다."])


REPLIES = {
    "late": ("배송이 늦을 때", "안녕하세요. 기다리게 해서 죄송합니다. 확인해 보니 [늦는 이유] 때문에 [날짜]에 보내 드릴 수 있습니다. 기다리기 어려우시면 바로 취소하고 전액 돌려드리겠습니다. 편하신 쪽을 알려 주세요.",
             "Hi, I'm sorry for the wait. Your order was delayed because of [reason] and will ship on [date]. If you'd rather not wait, I can cancel it and refund you in full. Which would you prefer?"),
    "broken": ("파손되거나 잘못 왔을 때", "안녕하세요. 불편을 드려 죄송합니다. 받으신 상태와 송장이 보이는 사진을 보내 주시면 바로 확인하겠습니다. 저희 잘못이면 배송비 없이 다시 보내 드리거나 돌려드립니다.",
               "Hi, I'm sorry about that. Please send a photo of the item and the shipping label. If it's our mistake, we'll send a replacement or refund you at no cost."),
    "return": ("마음이 바뀌어 반품할 때", "안녕하세요. 상품을 받은 날부터 7일 안에 신청하시면 반품할 수 있습니다. 쓰지 않은 상태로 보내 주시고, 오가는 배송비 [금액]은 손님께서 내 주셔야 합니다. 상품을 확인한 뒤 돌려드리겠습니다.",
               "Hi, you can return unused items within [days] days of delivery. Return shipping is [amount]. We'll refund you once we've checked the item."),
    "stock": ("품절됐을 때", "안녕하세요. 주문하신 상품이 품절되어 보내 드리지 못하게 됐습니다. 정말 죄송합니다. 바로 전액 돌려드리겠습니다. 비슷한 [다른 상품]은 오늘 보내 드릴 수 있으니 원하시면 알려 주세요.",
              "Hi, I'm very sorry, but this item is out of stock. I'll refund you in full right away. We do have [similar item] ready to ship today if you'd like it instead."),
    "review": ("후기를 부탁할 때", "안녕하세요. 상품은 잘 받으셨나요? 써 보신 느낌을 좋은 점과 아쉬운 점 모두 솔직하게 남겨 주시면 다음 손님께 큰 도움이 됩니다. 불편한 점이 있으면 먼저 말씀해 주세요. 바로 살펴보겠습니다.",
               "Hi, I hope your order arrived safely. An honest review, good or bad, would really help other buyers. If anything is wrong, please message me and I'll fix it."),
    "bad": ("나쁜 후기에 답할 때", "써 보시고 솔직하게 알려 주셔서 감사합니다. 말씀하신 [불편한 점]은 저희가 부족했습니다. [고친 점]으로 바꾸겠습니다. 문의로 주문번호를 남겨 주시면 해결해 드리겠습니다.",
            "Thank you for telling us. I'm sorry about [problem]. We're changing [fix]. Please message us with your order number so we can make it right."),
}
KIND_REPLIES = {
    store.FARM: ("rotten", "상하거나 무른 것이 왔을 때", "안녕하세요. 신선한 상품을 보내 드리지 못해 죄송합니다. 상한 것과 전체 상자가 보이는 사진을 [시간] 안에 보내 주시면, 상한 만큼 돌려드리거나 새로 보내 드리겠습니다. 상한 것은 보내지 않으셔도 됩니다."),
    store.BEAUTY: ("skin", "바르고 피부에 문제가 생겼을 때", "안녕하세요. 많이 놀라셨겠습니다. 먼저 사용을 멈추시고, 증상이 이어지면 피부과 전문의와 상담해 주세요. 구매하신 날, 쓰신 부위와 증상을 알려 주시면 판매업체에 바로 전하고 환불을 도와드리겠습니다."),
    store.HEALTH: ("ill", "먹고 몸이 불편하다고 할 때", "안녕하세요. 많이 불편하셨겠습니다. 먼저 섭취를 멈추시고 의사나 약사와 상담해 주세요. 건강기능식품 때문에 생긴 불편은 이상사례 신고 전화(1577-2488)로도 알리실 수 있습니다. 주문번호를 알려 주시면 환불을 도와드리겠습니다."),
}


def replies(mall: str = "", kind: str = store.GENERAL) -> list[tuple[str, str]]:
    first = [KIND_REPLIES[kind][1:]] if kind in KIND_REPLIES and mall not in _ENGLISH else []
    return first + [(title, english if mall in _ENGLISH else korean) for title, korean, english in REPLIES.values()]


# ---- the year ----------------------------------------------------------------------------------------------------------------

# Usual months in Korea.  Weather and variety move them, so the farm is always asked.
MONTHS = {
    1: ("한라봉, 딸기, 굴, 꼬막", "설 선물, 새해 정리용품"), 2: ("한라봉, 딸기, 봄동, 꼬막", "새 학기, 이사와 청소"), 3: ("딸기, 봄나물, 주꾸미", "새 학기, 봄맞이 청소"),
    4: ("참외, 두릅, 주꾸미", "나들이, 어린이날 준비"), 5: ("참외, 매실 예약, 오이", "어버이날, 여름 침구"), 6: ("매실, 감자, 자두", "장마 준비, 제습용품"),
    7: ("복숭아, 옥수수, 수박", "휴가, 여름 주방용품"), 8: ("포도, 복숭아, 고추", "추석 선물 예약, 새 학기"), 9: ("사과, 배, 꽃게, 새우", "추석 선물, 가을 침구"),
    10: ("고구마, 단감, 꽃게", "김장 예약, 겨울 난방용품"), 11: ("절임배추, 감귤, 굴", "김장, 11월 할인 행사"), 12: ("감귤, 굴, 과메기", "연말 선물, 설 선물 예약")}
ABROAD = {1: "설 (Lunar New Year)", 2: "밸런타인데이", 3: "라마단과 르바란 준비 (해마다 날짜가 다름)", 5: "어머니날", 6: "6월 6일 행사", 7: "7월 7일 행사, 미국 새 학기 준비", 8: "8월 8일 행사",
          9: "9월 9일 행사", 10: "10월 10일 행사, 핼러윈", 11: "11월 11일 행사, 블랙프라이데이", 12: "12월 12일 행사, 크리스마스"}


def season(month: int) -> list[dict]:
    """This month to sell, the next two to prepare."""
    rows = []
    for step, what in enumerate(("지금 파는 때", "지금 준비할 때", "산지와 공급처에 미리 물을 때")):
        number = (month - 1 + step) % 12 + 1
        rows.append({"month": number, "what": what, "farm": MONTHS[number][0], "events": MONTHS[number][1], "abroad": ABROAD.get(number, "")})
    return rows
