"""The AI group-buy page: connecting suppliers with influencers.

Only drawing happens here; the work lives in ``shopsource.trade.broker``.  Texts are copied and
sent by the operator, one person at a time; nothing on this page writes to anyone by itself.
"""
from __future__ import annotations

from datetime import date, datetime

from ..paths import EXPORT_DIR
from ..trade import broker, course, groupbuy, growth, sheets
from ..trade.guides import WORDS
from ..trade.rules import beauty_findings
from .plan import PlanScreens

PLACES = {"deals": "진행 중인 공동구매", "companies": "업체와 상품", "influencers": "인플루언서", "money": "수익 계획", "me": "내 정보와 도움말"}
CARD = "w-full p-6 gap-3"
WHERE_TO_LOOK = {
    broker.COMPANY: ("써 봤거나 잘 아는 상품의 상세페이지 맨 아래에 있는 제휴·공급 문의", "스마트스토어의 판매자 정보에 적힌 제조사", "작은 브랜드의 인스타그램 공식 계정",
                     "식품·육아용품 박람회에 나온 업체 목록"),
    broker.INFLUENCER: ("인스타그램에서 ‘#공구’, ‘#공동구매’와 상품 분야를 함께 검색", "비슷한 상품을 이미 공동구매로 판 계정", "팔로워 수보다 댓글에 답을 잘 해 주는 계정",
                        "내가 평소에 보던 계정. 먼저 댓글로 이야기를 나누면 답이 잘 옵니다")}
READY = (
    ("사업자등록", "계속해서 중개로 돈을 벌면 등록해야 합니다. 홈택스에서 무료로 할 수 있고, 시작하고 20일 안에 합니다.", "https://www.hometax.go.kr"),
    ("통신판매업 신고", "내 쇼핑몰에서 결제를 받을 때 필요합니다. 업체 쇼핑몰에서만 결제하면 나는 판매자가 아니지만, 헷갈리면 구청에 물어보세요.", "https://www.gov.kr"),
    ("세금 떼고 보내기", "사업자가 없는 인플루언서에게 보낼 때는 세금을 떼고, 다음 달 10일까지 신고하고 냅니다. 내가 사업자등록 전이어도 해야 합니다.",
     "https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?cntntsId=7901"),
    ("광고라고 밝히기", "인플루언서의 글 첫 부분이나 사진 안에 ‘광고’라고 적어야 합니다. ‘소정의 수수료’, ‘AD’처럼 흐린 말은 안 됩니다.",
     "https://www.easylaw.go.kr/CSA/template/hwp/csm/1575/2-3-1-5/parsed/content.view.html"))


def won(value) -> str:
    return f"{value:,.0f}원"


class BrokerScreens(PlanScreens):
    """Mixed into the hub; uses its ``ui``, ``trade``, ``_host``, ``_ask``, ``_report``, ``_findings`` and ``_call``."""

    def _broker_desk(self, mall: dict) -> None:
        ui = self.ui
        self._broker_mall, self._broker_place = mall, "deals"
        self._broker_board = ui.column().classes("w-full gap-5")
        self._broker_draw()

    def _my_tax(self) -> str:
        return self.trade.settings("broker").get("my_tax") or broker.GENERAL_TAX

    def _go(self, place: str) -> None:
        self._broker_place = place
        self._broker_draw()
        self.ui.run_javascript(f"getHtmlElement({self._broker_tabs.id})?.scrollIntoView({{behavior:'smooth',block:'start'}})")

    def _broker_draw(self) -> None:
        ui, numbers = self.ui, broker.glance()
        ready = bool(self.trade.licences().get("name") and self.trade.settings("broker").get("my_tax"))
        steps = broker.road(numbers, ready)
        self._broker_board.clear()
        with self._broker_board:
            self._stage_cards(self._broker_mall, list(zip(self._broker_mall["stages"], (
                f"업체 {numbers['companies']}곳, 상품 {numbers['offers']}개", f"인플루언서 {numbers['influencers']}명",
                f"진행 {numbers['open']}건, 판매 중 {numbers['selling']}건", f"끝낸 공동구매 {numbers['done']}건"), (True,) * 4,
                [lambda place=place: self._go(place) for place in ("companies", "influencers", "deals", "money")])))
            if not numbers["agreed"]:
                self._starter_card()
            if not all(step["done"] for step in steps):
                self._road_card(steps)
            tasks = broker.todo()
            if tasks:
                self._todo_card(tasks)
            self._tools_card(self._broker_mall["key"], course.BROKER_TOOLS)
            self._broker_tabs = ui.toggle(PLACES, value=self._broker_place, on_change=lambda event: self._go(event.value)).props(
                "unelevated no-caps toggle-color=primary").classes("flex-wrap").style("scroll-margin-top:90px")
            {"deals": self._deals_place, "companies": self._companies_place, "influencers": self._influencers_place, "money": self._money_place, "me": self._me_place}[self._broker_place]()

    def _road_card(self, steps: list[dict]) -> None:
        ui = self.ui
        with ui.card().classes(CARD):
            ui.label("첫 정산까지 가는 길").classes("ss-card-title")
            ui.label("상품을 사 둘 필요가 없습니다. 업체와 인플루언서를 이어 주고, 팔린 만큼 수수료를 받는 일입니다. "
                     "날짜는 첫 업체나 인플루언서를 적은 날부터 셉니다. 늦어져도 괜찮습니다.").classes("ss-help")
            ui.button("돈이 되는지 먼저 계산해 보기", on_click=lambda: self._go("money"), icon="calculate").props("outline").classes("self-start")
            for number, step in enumerate(steps, 1):
                with ui.row().classes("w-full items-start gap-3 no-wrap" + (" bg-slate-100 rounded-xl p-4" if step["now"] else " px-4")):
                    ui.icon("check_circle" if step["done"] else "arrow_circle_right" if step["now"] else "radio_button_unchecked").classes(
                        "text-2xl " + ("text-green-700" if step["done"] else "text-slate-800" if step["now"] else "text-slate-400"))
                    with ui.column().classes("gap-1 grow"):
                        ui.label(f"{number}. {step['title']}" + (f" ({step['count']})" if step["count"] else "") + ("" if step["done"] else f" · {step['by']}일째까지")).classes("font-bold" if step["now"] else "")
                        if step["now"]:
                            ui.label(step["text"] + (f" 하루에 {step['today']}번씩이면 됩니다." if step["today"] else ""))
                            ui.button("하러 가기", on_click=lambda _, place=step["place"]: self._go(place)).props("color=primary unelevated")

    def _todo_card(self, tasks: list[dict]) -> None:
        ui = self.ui
        with ui.card().classes(CARD):
            ui.label(f"오늘 할 일 {len(tasks)}개").classes("ss-card-title")
            for task in tasks[:8]:
                with ui.row().classes("w-full items-center justify-between gap-3 border-b border-slate-200 pb-2"):
                    with ui.column().classes("gap-0 grow").style("flex-basis:260px"):
                        ui.label(task["text"]).classes("font-semibold")
                        ui.label(f"{task['title']} · {task['why']}").classes("ss-help")
                    ui.button("열기", on_click=lambda _, deal_id=task["deal_id"]: self._deal_dialog(deal_id)).props("outline")
            if len(tasks) > 8:
                ui.label(f"그 밖에 {len(tasks) - 8}개가 더 있습니다.").classes("ss-help")

    # ---- dialogs with one text to copy ------------------------------------------------------------------------

    def _window_dialog(self, title: str, width: int = 720):
        """An open dialog and its card; it is removed when closed."""
        ui = self.ui
        with self._host:
            dialog = ui.dialog()
        with dialog:
            card = ui.card().classes(f"w-[{width}px] max-w-[96vw] gap-4 rounded-2xl p-6")
        with card:
            ui.label(title).classes("ss-card-title")
        dialog.on("hide", dialog.delete)
        dialog.open()
        return dialog, card

    def _text_dialog(self, title: str, text: str, help_text: str = "", *, sent=None, check=None) -> None:
        """``sent`` runs after the operator says the text was really sent."""
        ui = self.ui
        dialog, card = self._window_dialog(title)
        with card:
            if help_text:
                ui.label(help_text).classes("ss-help")
            field = ui.textarea(value=text).classes("w-full").props("autogrow outlined")
            found = ui.column().classes("w-full gap-1")

            def look():
                findings = check(field.value or "") if check else []
                found.clear()
                with found:
                    self._findings(findings)

            if check:
                field.on("blur", look)
                look()

            def copy():
                ui.clipboard.write(field.value or "")
                blank = "[" in (field.value or "")
                ui.notify("복사했습니다. [ ] 안은 직접 채워 주세요." if blank else "복사했습니다.", type="warning" if blank else "positive")

            async def done():
                await sent(field.value or "")
                dialog.close()

            with ui.row().classes("w-full justify-end"):
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("복사", on_click=copy, icon="content_copy").props("color=primary unelevated")
                if sent:
                    ui.button("보냈어요", on_click=done, icon="done").props("outline")

    # ---- companies and their products ------------------------------------------------------------------------------

    def _where_to_look(self, role: str) -> None:
        ui = self.ui
        with ui.expansion("어디에서 찾나요?", icon="travel_explore", value=not broker.list_partners(role)).classes("w-full"):
            word = ui.input("찾는 상품" if role == broker.COMPANY else "찾는 분야", placeholder="예: 도마" if role == broker.COMPANY else "예: 주방").props(
                "outlined dense debounce=400").classes("w-64")
            box = ui.column().classes("w-full gap-3 pt-2")

            def draw():
                box.clear()
                with box:
                    for name, address, look in growth.places(role, word.value or ""):
                        with ui.column().classes("gap-0"):
                            ui.link(name, address, new_tab=True).classes("font-semibold")
                            ui.label(look).classes("ss-help")
                    for line in WHERE_TO_LOOK[role]:
                        ui.label("• " + line)
                    ui.label("눈으로 보고 마음에 드는 곳만 직접 적습니다. 이 프로그램은 다른 사이트의 명단을 긁어 오지 않습니다.").classes("ss-help")

            word.on_value_change(draw)
            draw()

    def _partner_tools(self, role: str) -> None:
        ui, name = self.ui, broker.ROLE_KO[role]

        async def read(event):
            from .trade import uploaded
            data, filename = await uploaded(event)
            result = await self._call(broker.import_partners, role, data, filename)
            if result:
                self._report(f"{name} {result['added']}곳을 넣었습니다." if role == broker.COMPANY else f"{name} {result['added']}명을 넣었습니다.", result["problems"])
                self._broker_draw()

        with ui.row().classes("w-full items-center gap-3 flex-wrap"):
            ui.button(f"{name} 적기", on_click=lambda: self._partner_dialog(role), icon="add").props("color=primary unelevated")
            with ui.expansion("엑셀로 한꺼번에 넣기", icon="table_view"):
                ui.label("‘이름’ 칸만 있으면 됩니다. 주소, 연락처, 분야, 팔로워, 평균 반응 칸도 읽습니다. 남의 연락처를 사고파는 목록은 쓰지 마세요.").classes("ss-help")
                ui.upload(label="엑셀 파일 고르기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-72")

    def _companies_place(self) -> None:
        ui, companies, offers = self.ui, broker.list_partners(broker.COMPANY), broker.list_offers()
        with ui.card().classes(CARD):
            ui.label("업체").classes("ss-card-title")
            self._where_to_look(broker.COMPANY)
            self._partner_tools(broker.COMPANY)
            for item in companies:
                mine = sum(offer["company_id"] == item["partner_id"] for offer in offers)
                self._partner_row(item, f"상품 {mine}개", self._company_message)
            self._replies(broker.COMPANY)
        with ui.card().classes(CARD):
            ui.label("공동구매할 상품").classes("ss-card-title")
            if not companies:
                ui.label("업체를 먼저 적어 주세요.")
                return
            ui.button("상품과 조건 적기", on_click=lambda: self._offer_dialog(), icon="add").props("color=primary unelevated").classes("self-start")
            for offer in offers:
                left = broker.money(offer, 100, 100 * offer["price"], 100, my_tax=self._my_tax())["profit"]
                with ui.row().classes("w-full items-center justify-between gap-3 border-b border-slate-200 pb-3"):
                    with ui.column().classes("gap-0 grow").style("flex-basis:280px"):
                        ui.label(offer["name"]).classes("font-bold")
                        ui.label(f"{offer['company']} · {won(offer['price'])} · 100개 팔면 약 {won(left)} 남음").classes("ss-help" if left > 0 else "text-red-800")
                        rated = broker.offer_score(offer)
                        ui.label(rated["hold"] or f"상품 점수 {rated['score']}점" + (" · 제안해 볼 만합니다" if rated["good"] else f" · 다음에 확인할 것: {rated['missing'][0]}" if rated["missing"] else "")).classes(
                            "text-red-800" if rated["hold"] else "text-green-800" if rated["good"] else "ss-help")
                    with ui.row().classes("gap-2"):
                        ui.button("맞는 사람 찾기", on_click=lambda _, offer_id=offer["offer_id"]: self._match_dialog(offer_id), icon="group").props("color=primary unelevated")
                        ui.button("고치기", on_click=lambda _, offer_id=offer["offer_id"]: self._offer_dialog(offer_id)).props("outline")

    def _influencers_place(self) -> None:
        ui, people = self.ui, broker.list_partners(broker.INFLUENCER)
        with ui.card().classes(CARD):
            ui.label("인플루언서").classes("ss-card-title")
            self._where_to_look(broker.INFLUENCER)
            self._partner_tools(broker.INFLUENCER)
            for item in people:
                share = f" · 반응 {item['reactions'] / item['followers'] * 100:.1f}%" if item["followers"] and item["reactions"] else ""
                bought = f" · 마지막 공동구매 {item['last_buy_on']}" if item["last_buy_on"] else ""
                self._partner_row(item, (f"팔로워 {item['followers']:,}명{share}" if item["followers"] else "팔로워 수를 적어 주세요") + bought, None)
            if people:
                ui.label("제안은 [업체와 상품]에서 상품의 [맞는 사람 찾기]를 눌러 시작합니다.").classes("ss-help")
            self._replies(broker.INFLUENCER)

    def _partner_row(self, item: dict, facts: str, write) -> None:
        ui = self.ui
        with ui.row().classes("w-full items-center justify-between gap-3 border-b border-slate-200 pb-3"):
            with ui.column().classes("gap-0 grow").style("flex-basis:260px"):
                ui.label(item["name"]).classes("font-bold")
                state = "연락을 원하지 않음" if item["refused"] else "답을 받음" if item["answered"] else f"{item['sent']}번 연락함" if item["sent"] else "아직 연락 전"
                ui.label(f"{item['category']} · {facts} · {state}").classes("text-red-800" if item["refused"] else "ss-help")
                if item["contact"]:
                    ui.label(f"연락처: {item['contact']}").classes("ss-help")
                if item["link"].startswith(("https://", "http://")):
                    ui.link("홈페이지 열기" if item["role"] == broker.COMPANY else "계정 열기", item["link"], new_tab=True)
            with ui.row().classes("gap-2"):
                if write and not item["refused"]:
                    if item["answered"]:
                        ui.button("자료 요청 글", on_click=lambda: self._materials(item), icon="checklist").props("color=primary unelevated")
                    else:
                        ui.button("물어보는 글", on_click=lambda: write(item), icon="edit_note").props("color=primary unelevated")
                ui.button("기록", on_click=lambda: self._log_dialog(item)).props("outline")
                ui.button("고치기", on_click=lambda: self._partner_dialog(item["role"], item["partner_id"])).props("outline")

    def _company_message(self, item: dict) -> None:
        async def sent(text):
            await self._call(broker.add_log, item["partner_id"], broker.SENT, text)
            self._broker_draw()

        self._text_dialog(f"{item['name']}에 물어보는 글", broker.company_message(item["partner_id"], self.trade.licences()),
                          "[ ] 안을 채우고, 홈페이지를 본 느낌을 한 줄 더하면 답을 받기 쉽습니다. 메일이나 메시지로 직접 보내고 [보냈어요]를 누르세요.", sent=sent)

    def _partner_dialog(self, role: str, partner_id: int | None = None) -> None:
        ui, name = self.ui, broker.ROLE_KO[role]
        item = broker.get_partner(partner_id) if partner_id else {}
        dialog, card = self._window_dialog(f"{name} 고치기" if partner_id else f"새 {name}", 640)
        fields = {}
        with card:
            fields["name"] = ui.input("업체나 브랜드 이름" if role == broker.COMPANY else "이름이나 계정 이름", value=item.get("name", "")).classes("w-full")
            fields["link"] = ui.input("홈페이지 주소" if role == broker.COMPANY else "계정 주소 (예: instagram.com/계정)", value=item.get("link", "")).classes("w-full")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                fields["contact"] = ui.input("공개된 연락처 (메일 등)", value=item.get("contact", "")).classes("w-64")
                fields["category"] = ui.select(list(broker.CATEGORIES), value=item.get("category", "기타"), label="분야").classes("w-40")
            if role == broker.INFLUENCER:
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    fields["followers"] = ui.input("팔로워 수 (예: 1.2만)", value=str(item.get("followers") or "")).classes("w-48")
                    fields["reactions"] = ui.input("글 하나의 좋아요와 댓글 수", value=str(item.get("reactions") or "")).classes("w-64")
                with ui.row().classes("w-full gap-4 flex-wrap items-center"):
                    fields["last_buy_on"] = ui.input("마지막으로 공동구매를 연 날 (대략)", value=item.get("last_buy_on", "")).props("type=date stack-label").classes("w-64")
                    fields["buying_questions"] = ui.checkbox("댓글에 구매 질문이 있음 (얼마예요, 언제 열어요)", value=bool(item.get("buying_questions")))
                fields["tax_type"] = ui.select(broker.TAX_KO, value=item.get("tax_type", broker.PERSON), label="사업자가 있나요?").classes("w-full")
            fields["memo"] = ui.textarea("메모", value=item.get("memo", "")).classes("w-full").props("autogrow")

            async def save():
                if await self._call(broker.save_partner, {"role": role, **{key: field.value for key, field in fields.items()}}, partner_id):
                    dialog.close()
                    self._broker_draw()

            async def hide():
                await self._call(broker.hide_partner, partner_id)
                dialog.close()
                self._broker_draw()

            async def refuse():
                await self._call(broker.set_refused, partner_id, not item["refused"])
                dialog.close()
                self._broker_draw()

            with ui.row().classes("w-full items-center"):
                if partner_id:
                    ui.button("다시 연락할 수 있음" if item["refused"] else "연락을 원하지 않음", on_click=refuse).props("flat")
                    ui.button("목록에서 빼기", on_click=hide).props("flat color=negative")
                ui.space()
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("저장", on_click=save, icon="save").props("color=primary unelevated")

    def _log_dialog(self, item: dict) -> None:
        ui = self.ui
        dialog, card = self._window_dialog(f"{item['name']} 연락 기록", 640)
        names = {broker.SENT: "보냄", broker.ANSWERED: "답 받음", broker.NOTE: "메모"}
        with card:
            ui.label("정산율과 날짜처럼 약속한 말을 그대로 붙여 두세요. 나중에 다툼이 생기면 근거가 됩니다.").classes("ss-help")
            kind = ui.toggle({key: names[key] for key in (broker.ANSWERED, broker.NOTE)}, value=broker.ANSWERED).props("unelevated no-caps toggle-color=primary")
            text = ui.textarea("내용").classes("w-full").props("autogrow outlined")

            async def add():
                if not (text.value or "").strip():
                    ui.notify("내용을 적어 주세요.", type="warning")
                    return
                await self._call(broker.add_log, item["partner_id"], kind.value, text.value)
                dialog.close()
                self._broker_draw()

            with ui.column().classes("w-full gap-2 max-h-72 overflow-auto"):
                for row in broker.list_log(item["partner_id"]):
                    ui.label(f"{row['happened_on']} · {names.get(row['kind'], '')}").classes("ss-help")
                    ui.label(row["text"] or "—").classes("whitespace-pre-wrap")
            with ui.row().classes("w-full justify-end"):
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("기록 남기기", on_click=add).props("color=primary unelevated")

    # ---- terms: shared by a product and a deal ---------------------------------------------------------------------------

    def _terms_fields(self, item: dict) -> tuple[dict, object]:
        """Inputs for price and shares, with what is left shown while typing."""
        ui, fields = self.ui, {}
        fields["mode"] = ui.radio(broker.MODES, value=item.get("mode", broker.THEIRS))
        ui.label("처음이라면 업체 쇼핑몰에서 결제하는 쪽이 쉽습니다. 환불과 배송을 업체가 맡기 때문입니다.").classes("ss-help")
        with ui.row().classes("w-full gap-4 flex-wrap"):
            fields["normal_price"] = ui.number("평소 판매가 (원)", value=item.get("normal_price") or None, min=0, format="%d").classes("w-44")
            fields["price"] = ui.number("공동구매 가격 (원)", value=item.get("price") or None, min=0, format="%d").classes("w-44")
        with ui.row().classes("w-full gap-4 flex-wrap") as theirs:
            fields["commission_percent"] = ui.number("업체가 주는 수수료 전체 (%)", value=item.get("commission_percent") or None, min=0, max=90).classes("w-60")
        with ui.row().classes("w-full gap-4 flex-wrap") as mine:
            fields["supply_price"] = ui.number("업체에 줄 공급가 (원)", value=item.get("supply_price") or None, min=0, format="%d").classes("w-48")
            fields["ship_cost"] = ui.number("한 주문 배송비 (원)", value=item.get("ship_cost") or 0, min=0, format="%d").classes("w-44")
            fields["fee_percent"] = ui.number("쇼핑몰 결제 수수료 (%)", value=item.get("fee_percent") or 0, min=0, max=30).classes("w-52")
        theirs.bind_visibility_from(fields["mode"], "value", backward=lambda value: value == broker.THEIRS)
        mine.bind_visibility_from(fields["mode"], "value", backward=lambda value: value == broker.MINE)
        fields["influencer_percent"] = ui.number("인플루언서에게 줄 수수료 (%)", value=item.get("influencer_percent") or None, min=0, max=90).classes("w-60")
        with ui.row().classes("gap-4 flex-wrap"):
            fields["vat_added"] = ui.checkbox("수수료에 부가세를 따로 더하기로 했음", value=bool(item.get("vat_added")))
            fields["tax_free"] = ui.checkbox("부가세가 없는 상품 (쌀, 과일 같은 농수산물)", value=bool(item.get("tax_free")))
        box = ui.column().classes("w-full gap-1 bg-slate-100 rounded-xl p-4")

        def show():
            values = {key: field.value for key, field in fields.items()}
            box.clear()
            with box:
                try:
                    sums, findings = broker.preview(values, 100, my_tax=self._my_tax()), broker.terms_findings(values, self._my_tax())
                except ValueError as exc:
                    ui.label(str(exc)).classes("ss-help")
                    return
                ui.label(f"100개 팔면 내게 약 {won(sums['profit'])} 남습니다").classes("text-lg font-bold")
                self._sums(sums, values["mode"])
                self._findings(findings)

        for field in fields.values():
            field.on_value_change(show)
        show()
        return fields, show

    def _sums(self, sums: dict, mode: str) -> None:
        if mode == broker.THEIRS:
            rows = [("손님이 낸 돈 (업체가 받음)", sums["sales"]), ("업체에서 받을 수수료", sums["income"]), ("인플루언서 몫", -sums["influencer_cost"])]
        else:
            rows = [("손님이 낸 돈", sums["sales"]), ("그 안의 부가세", -sums["vat_on_sales"]), ("상품값", -sums["goods"]), ("배송비", -sums["shipping"]),
                    ("결제 수수료", -sums["fee"]), ("인플루언서 몫", -sums["influencer_cost"])]
        rows += [("샘플값과 그 밖의 비용", -sums["extra_cost"]), ("남는 돈", sums["profit"])]
        for label, value in rows:
            if value or label == "남는 돈":
                with self.ui.row().classes("w-full max-w-md justify-between"):
                    self.ui.label(label)
                    self.ui.label(won(value)).classes("font-semibold")
        self.ui.label("부가세는 빼고, 내 소득세는 아직 빼지 않은 금액입니다.").classes("ss-help")

    def _offer_dialog(self, offer_id: int | None = None) -> None:
        ui, offer = self.ui, broker.get_offer(offer_id) if offer_id else {}
        companies = {item["partner_id"]: item["name"] for item in broker.list_partners(broker.COMPANY, hidden=bool(offer_id)) if not item["refused"] or offer_id}
        dialog, card = self._window_dialog("상품과 조건 고치기" if offer_id else "상품과 조건 적기", 760)
        with card:
            about = {"company_id": ui.select(companies, value=offer.get("company_id") or next(iter(companies), None), label="업체").classes("w-full"),
                     "name": ui.input("상품 이름", value=offer.get("name", "")).classes("w-full")}
            with ui.row().classes("w-full gap-4 flex-wrap"):
                about["category"] = ui.select(list(broker.CATEGORIES), value=offer.get("category", "기타"), label="분야").classes("w-40")
                about["link"] = ui.input("상품 주소", value=offer.get("link", "")).classes("w-96 max-w-full")
            about["points"] = ui.textarea("이 상품의 좋은 점 (한 줄에 하나, 업체가 확인해 준 사실만)", value=offer.get("points", "")).classes("w-full").props("autogrow")
            fields, _ = self._terms_fields(offer)
            ui.label("팔릴 만한 상품인지 보기").classes("font-bold")
            fields["market_price"] = ui.number("온라인에서 가장 싼 가격, 배송비 포함 (원)", value=offer.get("market_price") or None, min=0, format="%d").classes("w-80")
            with ui.column().classes("gap-0"):
                boxes = {key: ui.checkbox(text, value=key in offer.get("facts", "")) for key, (text, _) in broker.FACTS.items()}

            async def save():
                values = {key: field.value for key, field in {**about, **fields}.items()} | {"facts": [key for key, box in boxes.items() if box.value]}
                if await self._call(broker.save_offer, values, offer_id):
                    dialog.close()
                    self._broker_draw()

            async def hide():
                await self._call(broker.hide_offer, offer_id)
                dialog.close()
                self._broker_draw()

            with ui.row().classes("w-full items-center"):
                if offer_id:
                    ui.button("목록에서 빼기", on_click=hide).props("flat color=negative")
                    ui.label("진행 중인 공동구매의 조건은 바뀌지 않습니다.").classes("ss-help")
                ui.space()
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("저장", on_click=save, icon="save").props("color=primary unelevated")

    # ---- matching and proposing ---------------------------------------------------------------------------------------------

    def _match_dialog(self, offer_id: int) -> None:
        ui, offer, people = self.ui, broker.get_offer(offer_id), broker.suggest(offer_id)
        dialog, card = self._window_dialog("맞는 사람 찾기", 760)
        with card:
            ui.label(offer["name"]).classes("ss-help")

            def ask_ai():
                ui.clipboard.write(broker.ai_request(offer_id))
                ui.notify("복사했습니다. 쓰는 AI 대화창에 붙여넣으면 찾을 검색어와 첫 문장을 만들어 줍니다.", type="positive")

            ui.button("AI에게 물어볼 글 복사", on_click=ask_ai, icon="auto_awesome").props("outline")
            if not people:
                ui.label("제안할 인플루언서가 없습니다. 먼저 몇 명을 적어 주세요.")
                ui.button("인플루언서 적기", on_click=lambda: (dialog.close(), self._go("influencers"))).props("color=primary unelevated")
            with ui.column().classes("w-full gap-3 max-h-[60vh] overflow-auto"):
                for number, person in enumerate(people[:30]):
                    with ui.row().classes("w-full items-center justify-between gap-3 border-b border-slate-200 pb-3"):
                        with ui.column().classes("gap-0 grow").style("flex-basis:260px"):
                            ui.label(person["name"] + (" · 가장 잘 맞음" if number == 0 and person["score"] >= 50 else "")).classes("font-bold")
                            ui.label(". ".join(person["reasons"])).classes("ss-help")

                        async def start(_=None, person=person):
                            deal_id = await self._call(broker.start_deal, offer_id, person["partner_id"])
                            if deal_id:
                                dialog.close()
                                self._go("deals")
                                self._propose(deal_id)

                        ui.button("제안하기", on_click=start, icon="send").props("color=primary unelevated")

    def _propose(self, deal_id: int) -> None:
        deal = broker.get_deal(deal_id)

        async def sent(text):
            await self._call(broker.add_log, deal["influencer_id"], broker.SENT, text, deal_id)
            self._broker_draw()

        again = deal["sent"] > 0
        text = broker.reminder_message(deal_id, self.trade.licences()) if again else broker.influencer_message(
            deal["offer_id"], deal["influencer_id"], self.trade.licences(), personal=growth.last_time(deal["influencer_id"]))
        self._text_dialog(f"{deal['influencer']}님에게 보낼 글", text,
                          "한 사람씩 직접 보내세요. 같은 글을 여러 사람에게 한꺼번에 보내면 광고로 신고되거나 계정이 막힐 수 있습니다.", sent=sent)

    # ---- deals ---------------------------------------------------------------------------------------------------------------------

    def _deals_place(self) -> None:
        ui, deals = self.ui, broker.list_deals()
        going = [deal for deal in deals if deal["stage"] not in (broker.DONE, broker.STOPPED)]
        with ui.card().classes(CARD):
            ui.label(f"진행 중인 공동구매 {len(going)}건").classes("ss-card-title")
            if not going:
                ui.label("[업체와 상품]에서 상품을 고르고 [맞는 사람 찾기]를 누르면 시작됩니다.")
            for deal in going:
                self._deal_row(deal)
            past = [deal for deal in deals if deal not in going]
            if past:
                with ui.expansion(f"지난 공동구매 {len(past)}건", icon="history").classes("w-full"):
                    for deal in past:
                        self._deal_row(deal)
        if groupbuy.list_groups(self._broker_mall["key"]):
            with ui.expansion("전에 직접 모집하던 공동구매", icon="groups").classes("w-full"):
                self._group_desk(self._broker_mall)

    def _deal_row(self, deal: dict) -> None:
        ui = self.ui
        with ui.row().classes("w-full items-center justify-between gap-3 border-b border-slate-200 pb-3"):
            with ui.column().classes("gap-0 grow").style("flex-basis:280px"):
                ui.label(deal["title"]).classes("font-bold")
                days = f" · {deal['start_on']} ~ {deal['end_on']}" if deal["start_on"] and deal["end_on"] else ""
                ui.label(f"{deal['company']} → {deal['influencer']} · {deal['phase']}{days}").classes("ss-help")
            ui.button("열기", on_click=lambda: self._deal_dialog(deal["deal_id"])).props("color=primary unelevated")

    def _deal_dialog(self, deal_id: int) -> None:
        ui = self.ui
        dialog, card = self._window_dialog("공동구매", 820)

        def draw():
            deal = broker.get_deal(deal_id)
            card.clear()
            with card:
                with ui.row().classes("w-full items-start justify-between no-wrap"):
                    with ui.column().classes("gap-0"):
                        ui.label(deal["title"]).classes("ss-card-title")
                        ui.label(f"{deal['company']} → {deal['influencer']} · {deal['phase']}").classes("ss-help")
                    ui.button(icon="close", on_click=dialog.close).props('flat round aria-label="닫기"')
                {broker.TALKING: self._talking, broker.AGREED: self._agreed, broker.SETTLING: self._settling, broker.DONE: self._settling,
                 broker.STOPPED: self._stopped}[deal["stage"]](deal, draw)

        def refresh():
            draw()
            self._broker_draw()

        self._deal_refresh, self._deal_close = refresh, dialog.close
        draw()

    def _step_button(self, label: str, function, *args, icon: str = "", props: str = "outline", done: str = ""):
        async def go():
            before = object()
            result = await self._call(lambda: (function(*args), before)[1])
            if result is before:
                if done:
                    self.ui.notify(done, type="positive")
                self._deal_refresh()

        return self.ui.button(label, on_click=go, icon=icon or None).props(props)

    def _talking(self, deal: dict, draw) -> None:
        ui, deal_id = self.ui, deal["deal_id"]
        ui.label("1. 제안하고 답 받기").classes("font-bold")
        with ui.row().classes("gap-3 flex-wrap items-center"):
            if deal["sent"] < broker.MAX_CONTACTS and not deal["answered"]:
                ui.button("보낼 글 보기" if not deal["sent"] else "한 번 더 물어보는 글", on_click=lambda: self._propose(deal_id), icon="edit_note").props(
                    "outline" if deal["sent"] else "color=primary unelevated")
            if not deal["answered"]:
                self._step_button("답을 받았어요", broker.add_log, deal["influencer_id"], broker.ANSWERED, "답을 받음", deal_id, icon="mark_chat_read")
            ui.label(f"{deal['sent']}번 보냄" + (", 답을 받음" if deal["answered"] else "") if deal["sent"] or deal["answered"] else "아직 보내지 않음").classes("ss-help")
        if deal["sent"] or deal["answered"]:
            self._replies(broker.INFLUENCER)
            self._counter_box(deal)
        ui.label("2. 조건과 날짜 정하기").classes("font-bold")
        with ui.expansion("가격과 수수료", icon="payments", value=False).classes("w-full"):
            fields, _ = self._terms_fields(deal)
        with ui.row().classes("w-full gap-4 flex-wrap"):
            fields["start_on"] = ui.input("시작 날짜", value=deal["start_on"]).props("type=date stack-label").classes("w-44")
            fields["end_on"] = ui.input("끝나는 날짜 (보통 3~5일)", value=deal["end_on"]).props("type=date stack-label").classes("w-52")
            fields["settle_days"] = ui.number("끝나고 며칠 안에 정산하나요?", value=deal["settle_days"], min=0, max=120, format="%d").classes("w-60")
        ui.label("반품이 끝나야 금액이 정해집니다. 보통 2주쯤 뒤로 잡습니다.").classes("ss-help")

        def values():
            return {**{key: field.value for key, field in fields.items()}, "checks": [key for key, box in boxes.items() if box.value]}

        def agreement(side):
            async def show():
                if await self._call(lambda: (broker.save_deal(deal_id, values()), True)[1]):
                    name = deal["company"] if side == broker.COMPANY else deal["influencer"]
                    self._text_dialog(f"{name}에게 보낼 합의서", broker.agreement(deal_id, side, self.trade.licences()),
                                      "[ ] 안을 채워 보내고 ‘동의합니다’라는 답을 받아 두세요. 변호사가 검토한 계약서는 아닙니다. 금액이 크면 따로 검토를 받으세요. "
                                      "상대에게는 다른 쪽의 수수료가 보이지 않습니다.")
            return show

        ui.label("3. 글로 합의하기").classes("font-bold")
        with ui.row().classes("gap-3 flex-wrap"):
            ui.button("업체에 보낼 합의서", on_click=agreement(broker.COMPANY), icon="description").props("outline")
            ui.button("인플루언서에게 보낼 합의서", on_click=agreement(broker.INFLUENCER), icon="description").props("outline")
        ui.label("4. 시작 전에 확인하기").classes("font-bold")
        with ui.column().classes("gap-0"):
            boxes = {key: ui.checkbox(text, value=key in deal["checks"]) for key, text in broker.CHECKS.items()}
        found = ui.column().classes("w-full gap-1")

        async def save():
            if await self._call(lambda: (broker.save_deal(deal_id, values()), True)[1]):
                ui.notify("저장했습니다.", type="positive")
                self._broker_draw()

        async def finish():
            if not await self._call(lambda: (broker.save_deal(deal_id, values()), True)[1]):
                return
            findings = broker.deal_findings(deal_id, my_tax=self._my_tax())
            if any(item.level == broker.STOP for item in findings):
                found.clear()
                with found:
                    self._findings(findings)
                self._broker_draw()
                return
            if await self._call(lambda: (broker.agree(deal_id, my_tax=self._my_tax()), True)[1]):
                ui.notify("합의한 조건을 잠갔습니다.", type="positive")
                self._deal_refresh()

        with ui.row().classes("w-full items-center"):
            self._step_button("그만두기", broker.stop, deal_id, props="flat color=negative")
            ui.space()
            ui.button("저장", on_click=save, icon="save").props("outline")
            ui.button("합의 끝, 진행하기", on_click=finish, icon="handshake").props("color=primary unelevated")

    def _agreed(self, deal: dict, draw) -> None:
        ui, deal_id = self.ui, deal["deal_id"]
        over = date.today().isoformat() > deal["end_on"]
        ui.label(f"{deal['start_on']} ~ {deal['end_on']} · {won(deal['price'])} · 끝나고 {deal['settle_days']}일 안에 정산").classes("font-semibold")

        def post():
            self._text_dialog("인플루언서에게 줄 글 초안", broker.notice(deal_id), "첫 줄의 광고 표시는 지우지 마세요. 써 본 느낌은 인플루언서가 직접 적습니다.",
                              check=lambda text: broker.notice_findings(text, deal["category"] in broker.FOOD_CATEGORIES) + (beauty_findings(text) if deal["category"] == "뷰티" else []))

        ui.button("소개 글 초안과 점검", on_click=post, icon="article").props("outline").classes("self-start")
        self._timeline(deal)
        ui.label("판매 기록").classes("font-bold")
        ui.label("업체에서 받은 주문 목록을 넣으세요. 주문번호, 수량, 결제금액, 주문상태만 읽고 손님 이름과 주소는 저장하지 않습니다. "
                 "새 파일을 다시 넣어도 같은 주문은 한 번만 셉니다.").classes("ss-help")

        async def read(event):
            from .trade import uploaded
            data, filename = await uploaded(event)
            rows = await self._call(broker.read_sales, data, filename)
            if rows is None:
                return
            products = sorted({row["product_name"] for row in rows})
            if len(products) > 1:
                self._pick_products(deal, rows, products)
            else:
                await self._take_sales(deal_id, rows)

        with ui.row().classes("w-full gap-4 flex-wrap items-center"):
            ui.upload(label="주문 목록 엑셀 고르기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-72")
            with ui.column().classes("gap-2"):
                ui.label("파일이 없으면 숫자만 적기").classes("ss-help")
                with ui.row().classes("gap-3 items-end"):
                    count = ui.number("판 수량", value=deal["manual_count"], min=0, format="%d").classes("w-28")
                    refund = ui.number("취소·반품", value=deal["manual_refund"] or 0, min=0, format="%d").classes("w-28")

                    async def typed():
                        if count.value is None:
                            ui.notify("판 수량을 적어 주세요.", type="warning")
                        elif await self._call(lambda: (broker.set_counts(deal_id, count.value, refund.value), True)[1]):
                            self._deal_refresh()

                    ui.button("적기", on_click=typed).props("outline")
                    if deal["manual_count"] is not None and deal["lines"]:
                        self._step_button("파일 숫자 쓰기", broker.set_counts, deal_id, None, props="flat")
        sums = broker.settlement(deal_id, my_tax=self._my_tax())
        if sums["source"] != "아직 없음":
            ui.label(f"{sums['count']:,}개 팔림 · 취소와 반품 {sums['refunds']:,}개 뺌 ({sums['source']})").classes("font-semibold")
            self._sums(sums, deal["mode"])
        with ui.row().classes("w-full items-end"):
            self._step_button("조건 다시 맞추기", broker.reopen, deal_id, props="flat")
            self._step_button("그만두기", broker.stop, deal_id, props="flat color=negative")
            ui.space()
            if over:
                extra = ui.number("샘플값과 그 밖에 쓴 돈 (원)", value=deal["extra_cost"], min=0, format="%d").classes("w-56")

                def settle():
                    async def go():
                        if await self._call(lambda: (broker.settle(deal_id, extra_cost=extra.value or 0, my_tax=self._my_tax()), True)[1]):
                            self._deal_refresh()

                    self._ask("이 숫자로 정산할까요?", [f"판매 수량 {sums['count']:,}개, 판매 금액 {won(sums['sales'])}",
                              "취소와 반품이 모두 끝났는지 업체에 먼저 확인하세요."], "정산 시작", go)

                ui.button("정산 시작", on_click=settle, icon="calculate").props("color=primary unelevated")
            else:
                ui.label("정산은 판매가 끝난 다음 날부터 할 수 있습니다.").classes("ss-help")

    async def _take_sales(self, deal_id: int, rows: list[dict]) -> None:
        result = await self._call(broker.add_sales, deal_id, rows)
        if result:
            self._report(f"새 주문 {result['new']}건을 넣고 {result['again']}건을 다시 확인했습니다.", [])
            self._deal_refresh()

    def _pick_products(self, deal: dict, rows: list[dict], products: list[str]) -> None:
        ui = self.ui
        dialog, card = self._window_dialog("이 공동구매의 상품만 골라 주세요", 640)
        with card:
            ui.label(f"파일에 상품이 {len(products)}가지 들어 있습니다.").classes("ss-help")
            with ui.column().classes("w-full gap-0 max-h-96 overflow-auto"):
                boxes = {name: ui.checkbox(name or "(이름 없음)", value=name == deal["title"]) for name in products}

            async def go():
                chosen = [row for row in rows if boxes[row["product_name"]].value]
                if not chosen:
                    ui.notify("상품을 골라 주세요.", type="warning")
                    return
                dialog.close()
                with self._host:
                    await self._take_sales(deal["deal_id"], chosen)

            ui.button("고른 상품만 넣기", on_click=go).props("color=primary unelevated").classes("self-end")

    def _settling(self, deal: dict, draw) -> None:
        ui, deal_id = self.ui, deal["deal_id"]
        sums = broker.settlement(deal_id, my_tax=self._my_tax())
        ui.label(f"{sums['count']:,}개, {won(sums['sales'])} 팔았습니다").classes("text-lg font-bold")
        self._sums(sums, deal["mode"])

        def sheet(side):
            async def make():
                rows = broker.statement(deal_id, side, my_tax=self._my_tax())
                name = "업체" if side == broker.COMPANY else "인플루언서"
                path = EXPORT_DIR / "broker" / f"정산서_{deal_id}_{name}_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx"
                if await self._call(sheets.write_xlsx, path, ["항목", "내용"], [list(row) for row in rows], title="정산서"):
                    ui.download(path)
            return make

        def block(side, title, amount, done_on, button, help_text):
            with ui.column().classes("w-full gap-2 bg-slate-100 rounded-xl p-4"):
                with ui.row().classes("w-full justify-between"):
                    ui.label(title).classes("font-bold")
                    ui.label(won(amount)).classes("text-lg font-bold")
                ui.label(help_text).classes("ss-help")
                with ui.row().classes("items-end gap-3 flex-wrap"):
                    ui.button("정산서 받기", on_click=sheet(side), icon="download").props("outline")
                    if done_on:
                        ui.label(f"{done_on}에 끝냈습니다").classes("font-semibold text-green-800")
                    else:
                        day = ui.input("은행에서 확인한 날", value=date.today().isoformat()).props("type=date").classes("w-44")
                        ui.button(button, icon="done", on_click=lambda: self._paid(deal, side, day.value, amount)).props("color=primary unelevated")

        theirs = deal["mode"] == broker.THEIRS
        block(broker.COMPANY, f"{deal['company']}에서 받을 돈" if theirs else f"{deal['company']}에 보낼 상품값", sums["company_total"], deal["company_on"],
              "받았어요" if theirs else "보냈어요", f"약속한 날은 {sums['due_on']}입니다." + (" 일반과세 사업자라면 이 금액으로 세금계산서를 끊어 줍니다." if theirs and sums["company_vat"] else ""))
        kind = deal["influencer_tax"]
        help_text = {broker.PERSON: f"세금 {won(sums['withheld'])}({sums['rate'] * 1.1:.1f}%)을 떼고 보냅니다. 2027년 1월 1일부터 보내는 돈은 3.3%에서 2.2%로 바뀔 예정이니, 보내기 전에 홈택스에서 확인하세요.",
                     broker.GENERAL_TAX: "세금계산서를 먼저 받고 보냅니다.", broker.SIMPLE_TAX: "세금계산서를 못 끊는 사업자입니다. 현금영수증 같은 증빙을 받아 두세요."}[kind]
        if theirs and not deal["company_on"]:
            help_text += " 업체에서 돈을 받은 다음에 보내는 편이 안전합니다."
        block(broker.INFLUENCER, f"{deal['influencer']}님에게 보낼 돈", sums["influencer_pay"], deal["influencer_on"], "보냈어요", help_text)
        if broker.needs_tax_report(deal):
            with ui.column().classes("w-full gap-2 bg-amber-50 rounded-xl p-4"):
                ui.label(f"뗀 세금 {won(sums['withheld'])} 신고하기").classes("font-bold")
                ui.label(f"{broker.tax_due(deal['influencer_on']):%Y년 %m월 %d일}까지 홈택스(소득세)와 위택스(지방소득세)에 신고하고 냅니다. "
                         "같은 달 말일까지 사업소득 간이지급명세서도 내야 합니다. 날짜가 주말이면 다음 평일까지입니다.")
                self._step_button("신고하고 냈어요", broker.report_tax, deal_id, icon="done", props="color=primary unelevated").classes("self-start")
        self._again(deal)
        if deal["stage"] == broker.DONE:
            ui.label("모두 끝났습니다.").classes("font-semibold")
        elif not deal["company_on"] and not deal["influencer_on"]:
            self._step_button("판매 기록 다시 고치기", broker.reopen, deal_id, props="flat").classes("self-start")

    def _paid(self, deal: dict, side: str, day: str, amount: int) -> None:
        async def go():
            if await self._call(lambda: (broker.record_payment(deal["deal_id"], side, day), True)[1]):
                self._deal_refresh()

        receiving = side == broker.COMPANY and deal["mode"] == broker.THEIRS
        note = "" if side == broker.COMPANY or deal["influencer_tax"] != broker.PERSON else "떼는 세금은 보낸 날짜의 비율로 다시 계산합니다."
        self._ask("은행에서 받은 것을 확인했나요?" if receiving else "은행에서 이미 보냈나요?",
                  [f"{won(amount)} · {day}", "이 프로그램은 돈을 보내지 않고 기록만 합니다. 적은 뒤에는 되돌릴 수 없습니다."], "네, 적어 주세요", go, warn=note)

    def _stopped(self, deal: dict, draw) -> None:
        self.ui.label("그만둔 공동구매입니다.")
        self._step_button("다시 시작하기", broker.reopen, deal["deal_id"], icon="replay")

    # ---- my details and help -----------------------------------------------------------------------------------------------------------

    def _me_place(self) -> None:
        ui, seller, fields = self.ui, self.trade.licences(), {}
        with ui.card().classes(CARD):
            ui.label("내 정보").classes("ss-card-title")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                for key, label in (("name", "상호나 이름"), ("business_no", "사업자등록번호 (있으면)"), ("phone", "연락받을 전화")):
                    fields[key] = ui.input(label, value=seller.get(key, "")).classes("w-60")
            tax = ui.select(broker.MY_TAX, value=self.trade.settings("broker").get("my_tax"), label="나는 어떤 사업자인가요?").classes("w-80")

            def save():
                if not (fields["name"].value or "").strip() or not tax.value:
                    ui.notify("이름과 사업자 종류를 넣어 주세요.", type="warning")
                    return
                self.trade.save_settings("seller", {**seller, **{key: (item.value or "").strip() for key, item in fields.items()}})
                self.trade.save_settings("broker", {"my_tax": tax.value})
                ui.notify("저장했습니다.", type="positive")
                self._broker_draw()

            ui.button("저장", on_click=save, icon="save").props("color=primary unelevated").classes("self-start")
        with ui.card().classes(CARD):
            ui.label("미리 알아 둘 것").classes("ss-card-title")
            for title, text, link in READY:
                with ui.column().classes("w-full gap-0 border-b border-slate-200 pb-3"):
                    ui.label(title).classes("font-bold")
                    ui.label(text)
                    ui.link("공식 안내 보기", link, new_tab=True)
            ui.label("일반적인 안내입니다. 세금과 계약은 상황마다 다르니 국세청 상담(126)이나 세무사에게 확인하세요.").classes("ss-help")
        self._course_card()
        with ui.card().classes(CARD):
            ui.label("쉬운 말 풀이").classes("ss-card-title")
            for word, meaning in WORDS.items():
                with ui.row().classes("w-full gap-2 no-wrap"):
                    ui.label(word).classes("font-bold").style("min-width:104px")
                    ui.label(meaning)
