"""What to do in which order for each mall, with the tool for each step.

The order follows what public course outlines, e-books and official guides teach (``SEEN``);
the wording and the tools are our own.  Steps the program can see are ticked by themselves,
the rest are ticked by the operator.  Nothing here contacts a mall.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..channels import CHANNELS, DEFAULT_CHANNEL, SHEET, list_malls
from ..db import connect, utc_now
from ..pricing import channel_scope, get_policy
from . import shopee, store

CHECKED = "2026-12-22"

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_course (
    mall TEXT NOT NULL,
    step TEXT NOT NULL,
    done INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(mall,step)
);
"""


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    how: str
    tool: str = ""      # a key of workshop.TOOLS
    path: str = ""      # a page of the program
    fact: str = ""      # a fact that ticks this step by itself


@dataclass(frozen=True)
class Week:
    title: str
    steps: tuple[Step, ...]


def _first(mall: str, *more: Step) -> Week:
    """The part that needs no account: one product from the idea to a finished page text."""
    return Week("1단계 · 상품 만들기 (가입 전에 해도 됩니다)", (
        Step("make", "첫 상품 만들기", "고르기, 시장 보기, 남는 돈, 이름, 상세페이지까지 한 화면에서 차례로 이어집니다. 예시 숫자로 연습해도 됩니다.", path=f"/make/{mall}", fact=f"made:{mall}"),
        *more))


def _papers(*more: Step) -> Week:
    return Week("2단계 · 가게 열기", (
        Step("papers", "사업자등록과 통신판매업 신고", "사업자등록은 홈택스, 통신판매업 신고는 정부24에서 합니다. 받은 신고번호를 판매자 정보에 적어 두세요.", fact="mail_order"),
        *more))


_FIND = Step("find", "팔 상품 고르기", "사람들이 찾는 말을 먼저 보고 상품을 고릅니다. 검색은 되는데 파는 곳이 적은 말이 좋습니다.", "keywords")
_ASK = Step("ask", "공급처에 물어보기", "보내는 데 걸리는 날, 반품, 사진 사용을 글로 받아 두세요. 물어볼 글이 준비되어 있습니다.", "supplier")
_GOODS = Step("goods", "상품 5개 적기", "공급처 엑셀을 넣거나 하나씩 적습니다.", path="/goods", fact="goods5")
_SUMS = Step("sums", "남는 돈 계산하기", "수수료, 배송비, 반품까지 빼고도 남는지 확인합니다. 남지 않으면 상품을 바꾸세요.", "sums")
_PRICE = Step("price", "가격 규칙 저장하기", "이 화면 아래의 가격 카드에서 수수료와 남길 이익을 저장합니다.", fact="price")
_PAGE = Step("page", "상세페이지 글 만들기", "무료 AI에 붙여 넣을 부탁 글을 만들어 드립니다. 받은 답은 검사한 뒤 상품에 저장합니다.", "page")
_ORDERS = Step("orders", "첫 주문 보내기", "주문함에서 왼쪽부터 차례로 누릅니다.", path="/orders", fact="order")
_REPLY = Step("reply", "손님 답변 준비하기", "늦은 배송, 파손, 반품에 답할 글을 미리 봐 두면 당황하지 않습니다.", "replies")
_CHECK = Step("check", "일주일에 한 번 성적 보기", "본 사람, 누른 사람, 산 사람 수를 넣으면 이름, 사진, 값 중 무엇을 고칠지 알려 줍니다.", "check")
_ADS = Step("ads", "광고비 정하기", "한 번 누를 때 얼마까지 써도 되는지 계산합니다. 남는 돈을 모르면 광고부터 켜지 마세요.", "ads")
_VIDEO = Step("video", "짧은 영상 하나 올리기", "15초 영상 대본을 만들어 드립니다. 상품을 쓰는 장면 하나면 됩니다.", "page")

COURSES: dict[str, tuple[Week, ...]] = {
    "smartstore": (
        _first("smartstore", _ASK),
        _papers(Step("connect", "스토어를 만들고 연결하기", "이 화면의 연결 안내를 차례로 따라 합니다.", fact="connected")),
        Week("3단계 · 올리기", (_PRICE, Step("list", "상품 올리기", "숨김 상태로 올린 뒤 스마트스토어센터에서 보고 전시를 켭니다.", fact="listed"), _GOODS)),
        Week("4단계 · 첫 손님", (_REPLY, _ORDERS, _VIDEO, Step("review", "후기 부탁하기", "받은 손님에게 후기를 부탁합니다. 좋은 후기만 조건으로 걸면 안 됩니다.", "replies"))),
        Week("5단계 · 고치기", (_CHECK, _FIND, _ADS))),
    "coupang": (
        _first("coupang", _ASK),
        _papers(Step("connect", "WING에 가입하고 연결하기", "이 화면의 연결 안내를 차례로 따라 합니다.", fact="connected")),
        Week("3단계 · 올리기", (_PRICE, Step("winner", "같은 상품으로 묶이는지 보기", "같은 상품은 조건이 좋은 판매자 한 곳이 먼저 보입니다. 내 묶음 구성이나 사진이 다른지 확인하세요.", "rivals"),
                           Step("list", "상품 올리기", "임시저장으로 올린 뒤 WING에서 보고 판매 승인을 요청합니다.", fact="listed"), _GOODS)),
        Week("4단계 · 첫 손님", (_REPLY, _ORDERS, Step("late", "보내는 날 지키기", "약속한 날보다 늦으면 판매자 점수가 내려갑니다. 늦을 상품은 미리 멈추세요."))),
        Week("5단계 · 늘리기", (_CHECK, _FIND, _ADS, Step("growth", "로켓그로스는 나중에 정하기", "쿠팡 창고에 상품을 미리 사서 넣는 방식입니다. 꾸준히 팔린 상품만, 보관비와 반품비를 넣고 계산한 뒤 정하세요.", "sums")))),
    "shopee": (
        _first("shopee", _ASK),
        Week("2단계 · 가게 열기", (Step("join", "쇼피 한국 판매자 가입", "가입할 때 정산받을 해외 계정도 함께 준비합니다. 처음에는 나라 하나만 고르세요."),
                            Step("banned", "보낼 수 없는 품목 확인", "나라마다 화장품, 식품, 배터리 규칙이 다릅니다. 셀러센터에서 먼저 확인하세요."))),
        Week("3단계 · 올리기", (Step("price", "나라별 환율과 배송비 넣기", "아래 표에 넣으면 나라별 판매가가 바로 나옵니다.", fact="price"),
                           Step("list", "상품표를 받아 셀러센터에 올리기", "아래에서 상품표를 받아 셀러센터의 대량등록 양식에 옮깁니다."), _GOODS)),
        Week("4단계 · 보내기", (Step("reply", "영어 답변 준비하기", "자주 오는 질문의 영어 답을 준비해 두었습니다.", "replies"), _ORDERS,
                           Step("late", "보내는 마감 지키기", "늦거나 취소하면 벌점이 쌓입니다. 재고가 없는 상품은 바로 내리세요."))),
        Week("5단계 · 늘리기", (_CHECK, Step("event", "행사와 묶음 할인 하나 해 보기", "9월 9일, 11월 11일 같은 행사 달에 맞춰 준비합니다.", "season"), _ADS,
                           Step("more", "잘 팔린 상품만 다른 나라에 올리기", "한 나라에서 팔린 상품을 다음 나라의 규칙과 배송비로 다시 계산합니다.")))),
    "qoo10": (
        _first("qoo10", _ASK),
        Week("2단계 · 가게 열기", (Step("join", "큐텐 재팬 판매자 가입", "사업자 서류와 엔화를 받을 계좌를 준비합니다. 가입 뒤에는 QSM이라는 판매자 화면을 씁니다."),
                            Step("banned", "일본에 보낼 수 있는지 확인", "화장품, 식품, 전기제품은 규칙이 따로 있습니다. 큐텐과 배송업체에 먼저 물어보세요."))),
        Week("3단계 · 올리기", (Step("yen", "엔 환율과 배송비 넣기", "아래에 넣고 가격 규칙을 저장하면 엔화 판매가가 나옵니다.", fact="price"),
                           Step("japanese", "일본어 이름 만들기", "아래 상품표에서 상품을 고르고 [일본어 이름 만들기]를 누릅니다."), Step("list", "상품표를 받아 QSM에 올리기", "QSM에서 받은 대량등록 양식에 옮겨 붙입니다."), _GOODS)),
        Week("4단계 · 보내기", (_ORDERS, Step("late", "보내는 마감 지키기", "QSM에 적은 날보다 늦으면 점수가 깎입니다. 재고가 없으면 바로 내리세요."))),
        Week("5단계 · 늘리기", (_CHECK, Step("event", "큰 할인 행사 하나 준비하기", "행사 값에서도 남는지 계산한 다음 신청합니다.", "sums")))),
    "shopify": (
        Week("1단계 · 샵 디자인", (Step("shop", "팔 분야를 골라 샵 디자인하기", "분야만 고르면 첫 화면, 상품 화면, 안내 페이지까지 그려집니다. 가입하지 않아도 됩니다.", path="/design", fact="shop"),
                            Step("pages", "배송과 반품 약속 정하기", "샵 디자인의 [배송과 반품 약속]에서 지킬 수 있는 숫자를 적습니다. 모든 안내 페이지에 똑같이 들어갑니다.", path="/design"))),
        Week("2단계 · 아마존 소싱", (Step("price", "얼마를 남길지 정하기", "한 번 정하면 모든 상품 가격이 자동으로 계산됩니다.", path="/setup", fact="price"),
                             Step("collect", "아마존 상품 모으기", "스파크에 넣을 소싱 목록을 받아 모으고, 모은 상품을 가져옵니다. 크롬으로 모아도 됩니다.", path="/spark", fact="collected"),
                             Step("run", "자동 실행으로 상품 골라내기", "이 화면 아래의 [자동 실행]을 누르면 분야와 가격에 맞는 상품만 골라 판매가를 붙입니다.", fact="shipped"),
                             Step("rivals", "비슷한 샵 다섯 곳 보기", "값, 배송 기간, 나쁜 후기를 적어 내 샵이 다르게 할 점을 찾습니다.", "rivals"), _SUMS)),
        Week("3단계 · 쇼피파이에 올리기", (Step("send", "디자인을 진짜 샵에 보내기", "쇼피파이에 가입한 뒤 로그인 한 번이면 디자인과 페이지가 올라갑니다.", path="/design", fact="design_sent"),
                               Step("spark", "상품 5개로 시험하기", "스파크센터에서 작은 묶음 하나를 먼저 올려 봅니다.", path="/spark"),
                               Step("name", "영어 이름과 소개 글 만들기", "검색 결과에서 잘리지 않는 길이로 만들어 드립니다.", "names"), _PAGE,
                               Step("test", "내가 직접 한 번 사 보기", "테스트 결제로 주문, 메일, 환불까지 되는지 확인합니다."))),
        Week("4단계 · 손님 부르기", (_VIDEO, Step("ads", "광고를 작게 시험하기", "잃어도 되는 돈을 먼저 정하고, 그 안에서만 시험합니다.", "ads"),
                             Step("mail", "자동 메일 켜기", "장바구니에 두고 간 손님에게 가는 메일을 쇼피파이 관리자에서 켭니다."))),
        Week("5단계 · 고치기", (_CHECK, Step("reply", "영어 답변 준비하기", "배송 문의와 환불에 쓸 영어 답이 있습니다.", "replies"),
                           Step("own", "잘 팔린 상품만 남기기", "안 팔린 상품에 광고비를 더 쓰지 말고, 팔린 상품과 어울리는 상품을 더합니다.")))),
    "health": (
        _first("health", Step("ask", "공급처에 심의번호 물어보기", "심의받은 광고 문구와 심의번호, 소비기한, 판매 최저가 약속을 묻습니다.", "supplier")),
        _papers(Step("edu", "건강기능식품 교육 듣기", "일반판매업 온라인 교육입니다. 2시간쯤이고 비용은 2만 원이라고 안내합니다. 일반 식품만 판다면 필요 없습니다."),
                Step("licence", "건강기능식품판매업 영업신고", "정부24나 시·군·구청에서 합니다. 신고번호를 아래에 적으세요. 일반 식품만 판다면 필요 없습니다.", fact="health_no"),
                Step("right", "쇼핑몰의 판매 권한 받기", "스마트스토어는 판매자 정보에서 건강기능식품 판매 권한을 따로 신청합니다.")),
        Week("3단계 · 올리기", (Step("words", "광고 문구 검사하기", "병이 낫는다는 말, 체험담, 살이 빠진다는 말을 찾아 줍니다.", "words"),
                           Step("list", "쇼핑몰에 올리기", "아래에서 올릴 쇼핑몰을 고릅니다.", fact="kind_listed"))),
        Week("4단계 · 다시 사게 하기", (_REPLY, _ORDERS, Step("again", "다 먹을 때쯤 다시 알리기", "한 달분이면 25일쯤에 소식을 보냅니다. 광고 수신에 동의한 손님에게만 보내세요.", "replies"))),
        Week("5단계 · 넓히기", (_CHECK, _FIND, Step("group", "공동구매로 팔아 보기", "AI 공동구매 화면에서 이 상품을 소개할 사람을 찾습니다.", path="/mall/ai_group"),
                           Step("own", "내 상표는 나중에 정하기", "같은 상품이 꾸준히 팔린 다음에 제조를 맡기세요. 최소 수량만큼 미리 사야 합니다.")))),
    "beauty": (
        _first("beauty", Step("maker", "책임판매업자 확인하기", "포장에 화장품책임판매업자가 적힌 정식 상품인지 확인하고, 공급처에서 판매 허락을 글로 받으세요.", "supplier")),
        _papers(Step("kind", "내가 할 방식 고르기", "이미 팔리는 화장품을 받아 그대로 팔면 화장품 영업등록 대상이 아니라고 안내합니다. 내 상표로 만들거나 수입하면 화장품책임판매업 등록이 필요합니다.")),
        Week("3단계 · 올리기", (Step("words", "광고 문구 검사하기", "병 이름, 재생, 독소 배출처럼 화장품에 쓸 수 없는 말을 찾아 줍니다.", "words"),
                           Step("list", "쇼핑몰에 올리기", "아래에서 올릴 쇼핑몰을 고릅니다.", fact="kind_listed"))),
        Week("4단계 · 써 보게 하기", (Step("reply", "피부 트러블 답변 준비하기", "바르고 문제가 생겼다는 문의에는 사용을 멈추게 하는 말이 먼저입니다.", "replies"), _ORDERS, _VIDEO,
                              Step("review", "체험단은 광고라고 밝히기", "상품을 받고 쓴 후기에는 협찬이라고 적어야 합니다.", "replies"))),
        Week("5단계 · 넓히기", (_CHECK, _FIND, Step("abroad", "해외는 나라 규칙부터 보기", "화장품은 나라마다 등록이 필요할 수 있습니다. 쇼피 셀러센터에서 먼저 확인하세요.", path="/mall/shopee"),
                           Step("own", "내 상표 만들기는 나중에", "컨셉, 제조사 견적, 용기, 표시 문구, 등록 순서로 갑니다. 물어볼 글은 준비되어 있습니다.", "supplier")))),
    "farm": (
        _first("farm", Step("ask", "산지에 물어보기", "크기 기준, 하루에 보낼 수 있는 수, 쉬는 날을 묻습니다.", "supplier"),
               Step("taste", "직접 받아서 먹어 보기", "손님처럼 주문해서 포장, 도착한 날, 맛을 보고 사진을 찍습니다."),
               Step("rule", "환불 기준 먼저 정하기", "상했을 때 누가 얼마를 내는지, 사진은 언제까지 받는지 산지와 글로 정합니다.", "supplier")),
        _papers(),
        Week("3단계 · 올리기", (Step("list", "쇼핑몰에 올리기", "아래에서 올릴 쇼핑몰을 고릅니다.", fact="kind_listed"),
                           Step("cut", "주문 마감 시각 정하기", "금요일과 연휴 전날에는 보내지 않는 것이 안전합니다. 상품 글에 보내는 요일을 적으세요."))),
        Week("4단계 · 보내기", (_ORDERS, Step("reply", "상한 상품 답변 준비하기", "사진을 받고 바로 다시 보내거나 돌려주는 답이 준비되어 있습니다.", "replies"))),
        Week("5단계 · 이어 가기", (_CHECK, _ADS, Step("season", "다음 달 제철 보기", "산지 이야기와 사진 준비에 2~3주가 걸립니다. 지금이 아니라 다음 달 상품을 고르세요.", "season"),
                             Step("next", "다음 제철로 갈아타기", "끝나기 2주 전에 다음 상품을 올립니다. 산 손님에게 먼저 알리세요.", "season")))),
    "danggeun": (
        _first("danggeun"),
        Week("2단계 · 모으기", (Step("join", "비즈프로필 만들기", "사업자 인증까지 마칩니다."), Step("open", "공동구매 열기", "이웃 20명을 목표로 아래에서 엽니다."), Step("post", "모집 글 올리기", "아래에서 모집 글을 복사해 직접 올립니다."))),
        Week("3단계 · 나누기", (_REPLY, _ORDERS, Step("next", "다음 상품 묻기", "받은 이웃에게 다음에 함께 사고 싶은 것을 묻습니다.", "season")))),
}


def _own(mall: str) -> tuple[Week, ...]:
    return (_first(mall, _ASK), Week("2단계 · 올리기", (Step("join", "판매자 가입하기", "수수료, 정산하는 날, 반품 규칙을 먼저 적어 두세요."), _PRICE, Step("list", "상품표를 받아 올리기", "아래에서 상품표를 받아 그 쇼핑몰의 양식에 옮깁니다."), _GOODS)),
            Week("3단계 · 팔기", (_REPLY, _ORDERS, _CHECK)))


# Tools worth having at hand beside the brokerage's own road.
BROKER_TOOLS = ("keywords", "rivals", "supplier", "page", "words", "season")

_KMONG_FOOD, _SELLER = "https://kmong.com/gig/486475", "https://www.selleruniv.co.kr/lecture/detail.php?id="
# (name, link, what its outline taught us to add).  Read on CHECKED; no text was copied.
SEEN: dict[str, tuple[tuple[str, str, str], ...]] = {
    "shopify": (("쇼피파이 출시 점검표 (쇼피파이 공식 글)", "https://www.shopify.com/blog/shopify-store-launch-checklist", "꼭 필요한 페이지, 테스트 결제, 자동 메일"),
                ("드롭쉬핑 강의 요약 (DPU SEO)", "https://www.dpuseo.com/shopify-dropshipping-atoz/", "상품 고르기, 광고 시험, 잘되는 것만 늘리기 순서")),
    "shopee": (("동남아 역직구 강의 (스터디파이)", "https://studypie.co/course/a/shopee", "가입, 상품, 판매, 물류, 매일 할 일의 순서"),
               ("쇼피 강의 48강 (클래스유)", "https://www.classu.co.kr/class/classDetail/18559", "금지 품목, 보내는 마감, 묶음 할인"),
               ("쇼피 실습 강의 (크몽)", "https://kmong.com/gig/502194", "손해 안 나는 값 정하기, 손님 답변 준비"),
               ("4주 완주 강의 (늘보스쿨)", "https://class.slothschool.com/", "1주 상품, 2주 등록, 3주 운영의 나눔")),
    "coupang": (("로켓그로스 30강 (클래스유)", "https://classu.co.kr/class/classDetail/18002", "마진표, 같은 상품 묶임, 반품, 광고 순서"),
                ("쿠팡 입문 (셀러대학)", _SELLER + "254", "입점 전 확인할 것과 등록 순서"),
                ("쿠팡 공식 판매자 교육", "https://marketplace.coupang.com/seminar", "무료로 들을 수 있는 교육")),
    "smartstore": (("스마트스토어 40강 (클래스유)", "https://www.classu.co.kr/new/class/18473", "찾는 말, 이름과 태그, 유입과 구매를 나눠 고치기"),
                   ("스마트스토어 창업하기 (경기도 지식)", "https://www.gseek.kr/course/online/career/startup-strategy/smartstore-startup-guide", "검색량, 경쟁 상품, 사는 이유 찾기"),
                   ("AI 쇼핑몰 운영 (랜선스퀘어)", "https://kimjaeseok.com/programs/ai-shopping-mall", "단계마다 AI에 부탁할 글을 주는 방식"),
                   ("상품 이름 공식 (파스토)", "https://blog.fassto.ai/contents/ecommerssue/2026keyworld", "브랜드, 찾는 말, 특징 순서와 같은 말 반복 금지")),
    "health": (("건강기능식품 위탁과 제조 강의 (업스킬)", "https://upskill.kr/product/685a500b8bb223d1525c17cd", "신고, 금지 문구, 이름 짓기 순서"),
               ("건강식품 브랜드 강의 (셀러대학)", _SELLER + "120", "위탁에서 제조로, 공동구매로 넓히기"),
               ("판매업 신고 안내 (윈들리)", "https://www.windly.cc/blog/health-functional-food-selling-guide", "교육, 신고, 판매 권한의 순서")),
    "beauty": (("화장품 창업 전자책 (크몽)", "https://kmong.com/gig/649777", "컨셉, 원가, 제조사, 표시 문구의 순서"),
               ("화장품 사업 전자책 (크몽)", "https://kmong.com/knowhow/gig/476248", "제조사 계약, 견본, 문구 검토"),
               ("내 브랜드 화장품 강의 (크몽)", "https://kmong.com/gig/238161", "상품기획서와 개발의뢰서"),
               ("단순 판매자 등록 안내 (이지코스)", "https://www.ezcos.co.kr/sub/info/faq.asp?mode=view&bid=2&s_type=&s_keyword=&s_cate=&idx=23044&page=7", "받아서 그대로 팔 때의 등록 여부"),
               ("식약처 광고 지침 개정 보도", "https://www.addnewsin.com/news/articleView.html?idxno=64201", "쓸 수 없는 말")),
    "farm": (("과일 위탁판매 전자책 (크몽)", _KMONG_FOOD, "산지에 물어볼 것, 값 정하기, 제철표"),
             ("농산물 위탁 17강 (행크에듀)", "https://www.hank-edu.com/course/774", "상품, 상세페이지, 광고, 4주 운영 순서")),
    "ai_group": (("공동구매 안내서와 계약서 (크몽)", "https://kmong.com/gig/566461", "제안서, 마진표, 계약서"),
                 ("1:1 컨설팅 자료 구성 (지공의 페이노트)", "https://jeegongpaynote.co.kr/shop_view/16", "제안 글, 전화 대본, 정산표, 행사 달력"),
                 ("공동구매 로드맵 7회 (셀러대학)", _SELLER + "301", "영상 첫마디와 소개 글"),
                 ("공동구매 248강 (클래스유)", "https://www.classu.co.kr/new/class/18096", "업체 목록, 정산표")),
}


def weeks(mall: str) -> tuple[Week, ...]:
    channel = CHANNELS.get(mall)
    return COURSES.get(mall) or (_own(mall) if channel is None or channel.desk == SHEET else ())


def install(db=None) -> None:
    store.install(db)
    with connect(db) as con:
        con.executescript(SCHEMA)


def mark(mall: str, step: str, done: bool, db=None) -> None:
    if step not in {item.key for week in weeks(mall) for item in week.steps}:
        raise ValueError("목록에 없는 단계입니다.")
    install(db)
    with connect(db) as con:
        con.execute("""INSERT INTO trade_course(mall,step,done,updated_at) VALUES(?,?,?,?)
            ON CONFLICT(mall,step) DO UPDATE SET done=excluded.done,updated_at=excluded.updated_at""", (mall, step, int(done), utc_now()))


KIND_OF = {"health": store.HEALTH, "farm": store.FARM, "beauty": store.BEAUTY}


def facts(mall: str, db=None) -> dict[str, bool]:
    """What the program can already see for this mall."""
    numbers, seller = store.summary(db), store.cache_get("settings:seller", {}, db)
    kind = KIND_OF.get(mall)
    with connect(db) as con:
        kind_listed = bool(kind) and con.execute("SELECT 1 FROM trade_listings l JOIN trade_goods g USING(goods_id) WHERE g.kind=? AND l.remote_id<>'' LIMIT 1", (kind,)).fetchone() is not None
        marks = "('REQUESTED','SHIPPED')"
        ordered = con.execute(f"SELECT 1 FROM trade_orders o JOIN trade_goods g USING(goods_id) WHERE g.kind=? AND o.status IN {marks} LIMIT 1", (kind,)) if kind else \
            con.execute(f"SELECT 1 FROM trade_orders WHERE channel=? AND status IN {marks} LIMIT 1", (mall,))
        order = ordered.fetchone() is not None
        collected = con.execute("SELECT 1 FROM products WHERE archived=0 LIMIT 1").fetchone() is not None
        tables = {row["name"] for row in con.execute("SELECT name FROM sqlite_master WHERE name IN ('autopilot_shipments','shop_designs')")}
        shipped = "autopilot_shipments" in tables and con.execute("SELECT 1 FROM autopilot_shipments LIMIT 1").fetchone() is not None
        design_sent = "shop_designs" in tables and con.execute("SELECT 1 FROM shop_designs WHERE theme_id<>'' LIMIT 1").fetchone() is not None
    if mall == DEFAULT_CHANNEL:
        rule, shop = get_policy(db=db) is not None, any(item["key"] == mall and item["shops"] for item in list_malls(db))
    else:
        shop = False
        rule = any(row["rate"] and row["shipping"] for row in shopee.country_settings(db).values()) if mall == "shopee" else \
            get_policy(channel_scope(mall), currency="KRW", channel=mall, db=db) is not None
    made = store.cache_get(f"make:{mall}", {}, db)
    return {f"made:{mall}": bool(made.get("goods_id") or (numbers["kinds"].get(kind) if kind else sum(numbers["kinds"].values()))), "mail_order": bool(seller.get("mail_order_no")), "health_no": bool(seller.get("health_no")), "goods5": sum(numbers["kinds"].values()) >= 5,
            "kind1": bool(kind and numbers["kinds"].get(kind)), "kind_listed": kind_listed, "listed": bool(numbers["listed"].get(mall)), "order": order,
            "connected": bool(store.cache_get(f"settings:{mall}", {}, db).get("connected")), "price": rule, "shop": shop, "collected": collected, "shipped": shipped, "design_sent": design_sent}


def progress(mall: str, db=None) -> dict:
    """Every step with its state, and the one to do now.  The operator's own tick wins over what the program sees."""
    install(db)
    with connect(db) as con:
        ticks = dict(con.execute("SELECT step,done FROM trade_course WHERE mall=?", (mall,)).fetchall())
    seen, result, now = facts(mall, db), [], None
    for week in weeks(mall):
        rows = []
        for step in week.steps:
            done = bool(ticks[step.key]) if step.key in ticks else bool(step.fact and seen[step.fact])
            row = {"step": step, "done": done, "now": False}
            if not done and now is None:
                row["now"], now = True, step
            rows.append(row)
        result.append({"title": week.title, "steps": rows, "done": sum(row["done"] for row in rows)})
    return {"weeks": result, "now": now, "done": sum(week["done"] for week in result), "total": sum(len(week["steps"]) for week in result)}
