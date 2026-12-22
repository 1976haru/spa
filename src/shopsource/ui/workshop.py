"""The step-by-step course on every mall page and the tools its steps open.

Only drawing happens here; the steps live in ``trade.course`` and the work in ``trade.workshop``.
"""
from __future__ import annotations

from datetime import date

from ..channels import list_malls
from ..trade import course, store, workshop
from ..trade.rules import STOP
from ..trade.workshop import TOOLS

CARD = "w-full p-6 gap-3"
PANEL = "w-full gap-1 bg-slate-100 rounded-xl p-4"
ENGLISH, DOLLARS = {"shopee", "shopify"}, {"shopify"}


def _after(state: dict) -> list[str]:
    """The next two steps after the one to do now."""
    left = [row["step"].title for week in state["weeks"] for row in week["steps"] if not row["done"] and not row["now"]]
    return left[:2]


class WorkshopScreens:
    """Mixed into the hub; uses its ``ui``, ``trade``, ``_call``, ``_error``, ``_findings``, ``_count_card`` and ``_window_dialog``."""

    # ---- the course on a mall page ----------------------------------------------------------------------------

    def _path_card(self, mall: str) -> None:
        if not course.weeks(mall):
            return
        ui, opened = self.ui, {"all": False}
        with ui.card().classes(CARD):
            board = ui.column().classes("w-full gap-3")
            self._sources(mall)

        def draw():
            state = course.progress(mall, self.trade.db)
            board.clear()
            with board:
                with ui.row().classes("w-full items-center justify-between gap-3"):
                    ui.label("이 순서대로 하면 됩니다").classes("ss-card-title")
                    ui.label(f"{state['total']}단계 중 {state['done']}단계 끝냄").classes("ss-help")
                ui.linear_progress(value=state["done"] / state["total"], show_value=False).props("rounded size=8px")
                if state["now"]:
                    with ui.column().classes("w-full gap-2 bg-blue-50 rounded-xl p-5"):
                        ui.label("지금 할 일").classes("ss-help")
                        ui.label(state["now"].title).classes("text-lg font-bold")
                        ui.label(state["now"].how)
                        with ui.row().classes("gap-3 flex-wrap"):
                            self._step_button(mall, state["now"], True)
                            ui.button("했어요", on_click=lambda: tick(state["now"].key, True), icon="done").props("outline")
                    after = _after(state)
                    if after:
                        ui.label("그다음은 " + ", ".join(f"‘{title}’" for title in after) + " 순서입니다.").classes("ss-help")
                else:
                    ui.label("모두 끝냈습니다. 이제 일주일에 한 번 성적을 보고 하나씩 고치세요.").classes("text-lg font-bold")
                    ui.button("성적 진단 열기", on_click=lambda: self._tool("check", mall)).props("color=primary unelevated").classes("self-start")
                with ui.expansion("모든 단계 보기", icon="checklist", value=opened["all"], on_value_change=lambda event: opened.update(all=event.value)).classes("w-full"):
                    for week in state["weeks"]:
                        ui.label(f"{week['title']} ({week['done']}/{len(week['steps'])})").classes("font-bold pt-3")
                        for row in week["steps"]:
                            step = row["step"]
                            with ui.row().classes("w-full items-start gap-2 no-wrap border-b border-slate-200 py-1"):
                                ui.checkbox(value=row["done"], on_change=lambda event, key=step.key: tick(key, event.value)).props(f'aria-label="{step.title}"')
                                with ui.row().classes("grow min-w-0 items-start gap-x-3 gap-y-0"):  # the button drops below on a phone
                                    with ui.column().classes("gap-0 grow pt-2").style("flex-basis:220px;width:0"):
                                        ui.label(step.title).classes("font-semibold")
                                        ui.label(step.how).classes("ss-help")
                                    self._step_button(mall, step, False)

        async def tick(key, done):
            await self._call(course.mark, mall, key, done, self.trade.db)
            draw()

        draw()
        self._path_draw = draw

    def _goods_changed(self) -> None:
        super()._goods_changed()
        draw = getattr(self, "_path_draw", None)
        if draw:
            draw()

    def _step_button(self, mall: str, step, strong: bool) -> None:
        ui, look = self.ui, "color=primary unelevated" if strong else "flat dense no-wrap"
        if step.tool:
            ui.button(TOOLS[step.tool][0], on_click=lambda: self._tool(step.tool, mall), icon=TOOLS[step.tool][1]).props(look)
        elif step.fact == "mail_order":
            ui.button("신고번호 적기", on_click=lambda: self._papers_dialog(mall), icon="edit_note").props(look)
        elif step.path:
            ui.button("시작하기" if step.key == "make" else "하러 가기", on_click=lambda: ui.navigate.to(step.path), icon="arrow_forward").props(look)

    def _papers_dialog(self, mall: str) -> None:
        dialog, card = self._window_dialog("판매자 정보", 820)
        with card:
            self._seller_card(course.KIND_OF.get(mall, store.GENERAL))
            self.ui.button("닫기", on_click=dialog.close).props("flat").classes("self-end")

    def _sources(self, mall: str) -> None:
        ui, seen = self.ui, course.SEEN.get(mall)
        if not seen:
            return
        with ui.expansion("어떤 강의와 자료를 참고했나요?", icon="school").classes("w-full"):
            ui.label(f"{course.CHECKED}에 공개된 소개와 목차를 읽고 순서와 도구만 참고했습니다. 강의를 사라는 뜻이 아니며, 유료 내용은 보지 않았습니다.").classes("ss-help")
            for name, link, learned in seen:
                with ui.column().classes("w-full gap-0 border-b border-slate-200 py-2"):
                    ui.link(name, link, new_tab=True)
                    ui.label(f"참고한 것: {learned}").classes("ss-help")

    def _tools_card(self, mall: str, keys) -> None:
        """Tools at hand where the page has its own road."""
        ui = self.ui
        with ui.card().classes(CARD):
            ui.label("일할 때 쓰는 도구").classes("ss-card-title")
            with ui.row().classes("w-full gap-3 flex-wrap"):
                for key in keys:
                    ui.button(TOOLS[key][0], on_click=lambda _, key=key: self._tool(key, mall), icon=TOOLS[key][1]).props("outline")
            self._sources(mall)

    # ---- all tools on one page ----------------------------------------------------------------------------------

    def tools(self) -> None:
        ui = self.ui
        self._steady()
        self._title("작업 도구", "강의에서 단계마다 쓰는 도구를 모았습니다. 모두 무료이고 이 컴퓨터 안에서만 계산합니다.")
        malls = {mall["key"]: mall["label"] for mall in list_malls()}
        chosen = ui.toggle(malls, value="smartstore").props("unelevated no-caps toggle-color=primary").classes("flex-wrap bg-white")
        ui.label("고른 쇼핑몰에 맞춰 글자 수, 금지 표현, 말투가 바뀝니다.").classes("ss-help")
        with ui.element("div").classes("grid w-full gap-4").style("grid-template-columns:repeat(auto-fill,minmax(250px,1fr))"):
            for key, (name, icon, text) in TOOLS.items():
                with ui.card().classes("p-5 gap-2"):
                    with ui.row().classes("items-center gap-2 no-wrap"):
                        ui.icon(icon).classes("text-2xl")
                        ui.label(name).classes("text-lg font-bold")
                    ui.label(text).classes("grow")
                    ui.button("열기", on_click=lambda _, key=key: self._tool(key, chosen.value)).props("outline").classes("self-start")

    # ---- shared pieces --------------------------------------------------------------------------------------------

    def _tool(self, key: str, mall: str = "") -> None:
        name, _, text = TOOLS[key]
        before = getattr(self, "_tool_dialog", None)
        if before is not None and not before.is_deleted:
            before.close()  # one tool leads to the next; do not pile them up
        self._tool_dialog, card = self._window_dialog(name, 820)
        dialog = self._tool_dialog
        with card:
            self.ui.label(text).classes("ss-help")
            getattr(self, f"_tool_{key}")(mall)
            self.ui.button("닫기", on_click=dialog.close).props("flat").classes("self-end")

    def _kept(self, mall: str) -> dict:
        """What one tool leaves for the next: chosen words and complaints of other buyers."""
        return self.trade.settings(f"workshop:{mall}")

    def _keep(self, mall: str, **values) -> None:
        self.trade.save_settings(f"workshop:{mall}", values)

    def _goods_choice(self, mall: str):
        rows = store.list_goods(course.KIND_OF.get(mall), self.trade.db)
        return self.ui.select({0: "아직 적지 않은 상품", **{row["goods_id"]: row["name"] for row in rows}}, value=rows[0]["goods_id"] if rows else 0,
                              label="어떤 상품인가요?").classes("w-full")

    def _copy_box(self, label: str, text: str):
        ui = self.ui
        box = ui.textarea(label, value=text).classes("w-full").props("autogrow outlined")

        def copy():
            ui.clipboard.write(box.value or "")
            ui.notify("복사했습니다.", type="positive")

        ui.button("복사", on_click=copy, icon="content_copy").props("color=primary unelevated").classes("self-start")
        return box

    # ---- words ---------------------------------------------------------------------------------------------------------

    def _tool_keywords(self, mall: str) -> None:
        ui, kind = self.ui, course.KIND_OF.get(mall, store.GENERAL)
        with ui.expansion("검색 수는 어디서 보나요?", icon="help", value=not self._kept(mall).get("words")).classes("w-full"):
            ui.label("1. 네이버 검색광고에 무료로 가입하고 [도구 > 키워드 도구]를 엽니다. 광고를 사지 않아도 됩니다.")
            ui.link("네이버 검색광고 열기", "https://searchad.naver.com", new_tab=True)
            ui.label("2. 팔고 싶은 상품을 한 단어로 넣고 조회한 뒤 [다운로드]를 누릅니다.")
            ui.label("3. 받은 엑셀을 아래에 넣습니다. 표를 복사해 붙여 넣어도 됩니다.")
            ui.label("4. 네이버 쇼핑에서 같은 말을 찾았을 때 나오는 상품 수를 ‘상품수’ 칸에 적으면 더 정확합니다. 안 적어도 됩니다.")
        table = ui.textarea("표 붙여 넣기", placeholder="이유식 도마, 2300, 8000").classes("w-full").props("autogrow outlined")
        ui.label("한 줄에 검색어, 한 달 검색 수, 상품 수 순서로 적어도 됩니다.").classes("ss-help")
        leave_out = ui.input("빼고 싶은 말 (다른 회사 이름처럼)", placeholder="쉼표로 나눠 적으세요").classes("w-full")
        buttons = ui.row().classes("w-full items-center gap-3 flex-wrap")
        box = ui.column().classes("w-full gap-2")

        def show(words):
            rows = workshop.judge_words(words, kind, leave_out=leave_out.value or "")
            good = [row for row in rows if row["ok"]]
            box.clear()
            with box:
                ui.label(f"{len(rows)}개 가운데 {len(good)}개가 처음 하기에 알맞습니다." if good else "알맞은 말이 없습니다. 더 자세한 말로 다시 찾아보세요.").classes("text-lg font-bold")
                ui.label(f"한 달에 {workshop.SMALL:,}번에서 {workshop.LARGE:,}번 찾는 말을 먼저 고릅니다. 판매자 안내 글에서 쓰는 어림 기준이고 쇼핑몰의 규칙은 아닙니다.").classes("ss-help")
                grid = ui.table(columns=[{"name": name, "label": label, "field": name, "align": "left"} for name, label in (("word", "검색어"), ("volume", "한 달 검색"), ("verdict", "판단"))],
                                rows=[{**row, "volume": f"{row['volume']:,}"} for row in rows[:200]], row_key="word", selection="multiple", pagination=10).classes("w-full").props(
                    'flat wrap-cells rows-per-page-label="한 번에 보기" :selected-rows-label="count => `${count}개 골랐습니다`"')
                grid.selected = [row for row in grid.rows if row["ok"]][:5]

                def keep():
                    chosen = {item["word"] for item in grid.selected}
                    words = [row["word"] for row in rows if row["word"] in chosen]
                    if not words:
                        ui.notify("쓸 말을 골라 주세요.", type="warning")
                        return
                    self._keep(mall, words=words)
                    taker = getattr(self, "_words_taker", None)
                    if taker:  # the product being made takes them
                        taker(words)
                        self._tool_dialog.close()
                        return
                    self._tool("names", mall)

                ui.button("고른 말 쓰기", on_click=keep, icon="title").props("color=primary unelevated")

        async def paste():
            words = await self._call(workshop.words_from_text, table.value or "")
            if words:
                show(words)

        async def read(event):
            from .trade import uploaded
            words = await self._call(workshop.words_from_file, *await uploaded(event))
            if words:
                show(words)

        with buttons:
            ui.button("골라 주기", on_click=paste, icon="search").props("color=primary unelevated")
            ui.upload(label="받은 엑셀 넣기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-72")

    # ---- names ----------------------------------------------------------------------------------------------------------

    def _tool_names(self, mall: str) -> None:
        ui, place = self.ui, mall if mall in workshop.NAME_RULES else "smartstore"
        choice = self._goods_choice(mall)
        rule_choice = ui.select({key: rule["label"] for key, rule in workshop.NAME_RULES.items()}, value=place, label="올릴 쇼핑몰").classes("w-60")
        words = ui.textarea("찾는 말 (한 줄에 하나, 중요한 말부터)", value="\n".join(self._kept(mall).get("words") or []),
                            placeholder="baby cutting board" if place in ENGLISH else "이유식 도마").classes("w-full").props("autogrow outlined")
        with ui.row().classes("w-full gap-4 flex-wrap"):
            brand = ui.input("상표나 제조사").classes("w-48")
            details = ui.input("특징", placeholder="양면, 식기세척기 사용").classes("w-60")
            size = ui.input("용량이나 개수", placeholder="3종 세트").classes("w-48")
        run = ui.row()
        box = ui.column().classes("w-full gap-2")

        def make():
            box.clear()
            rule, english = rule_choice.value, rule_choice.value in ENGLISH
            lines = [line for line in (words.value or "").splitlines() if line.strip()]
            try:
                names = workshop.make_names(rule, brand=brand.value or "", words=lines, details=details.value or "", capacity=size.value or "")
            except ValueError as exc:
                self._error(exc)
                return
            goods = store.get_goods(choice.value, self.trade.db) if choice.value else None
            kind, tags = goods["kind"] if goods else course.KIND_OF.get(mall, store.GENERAL), workshop.make_tags(rule, lines)
            with box:
                ui.label(workshop.NAME_RULES[rule]["note"]).classes("ss-help")
                pick = ui.radio({name: f"{name} ({len(name)}자)" for name in names}, value=names[0])
                own = ui.input("고른 이름 고치기", value=names[0]).classes("w-full")
                found = ui.column().classes("w-full gap-1")

                def look():
                    found.clear()
                    with found:
                        self._findings(workshop.name_findings(rule, own.value or "", kind, bool(goods and goods["extra"].get("functional"))))

                pick.on_value_change(lambda event: own.set_value(event.value))
                own.on_value_change(look)
                look()
                ui.label("검색어: " + ", ".join(tags))

                def copy():
                    ui.clipboard.write(own.value or "")
                    ui.notify("복사했습니다.", type="positive")

                async def save():
                    values = {"extra": {"name_en": own.value}} if english else {"name": own.value, "extra": {"keywords": ", ".join(tags)}}
                    if await self._call(store.save_goods, values, goods["goods_id"], self.trade.db):
                        ui.notify("상품에 저장했습니다. 이미 올린 상품은 쇼핑몰에서 따로 고쳐야 합니다.", type="positive")
                        self._goods_changed()

                with ui.row().classes("gap-3"):
                    ui.button("이름 복사", on_click=copy, icon="content_copy").props("color=primary unelevated")
                    if goods:
                        ui.button("이 상품에 저장", on_click=save, icon="save").props("outline")

        with run:
            ui.button("이름 만들기", on_click=make, icon="auto_awesome").props("color=primary unelevated")

    # ---- requests for an AI chat ----------------------------------------------------------------------------------------------

    def _tool_page(self, mall: str) -> None:
        ui = self.ui
        choice = self._goods_choice(mall)
        typed = ui.input("상품 이름").classes("w-full")
        typed.bind_visibility_from(choice, "value", backward=lambda value: not value)
        what = ui.toggle(workshop.REQUESTS, value="page").props("unelevated no-caps toggle-color=primary").classes("flex-wrap")
        buyer = ui.input("누가 살까요?", placeholder="예: 이유식을 시작한 부모").classes("w-full")
        worries = ui.textarea("비슷한 상품에 달린 나쁜 후기 (있으면)", value=self._kept(mall).get("worries") or "").classes("w-full").props("autogrow outlined")
        run = ui.row()
        box = ui.column().classes("w-full gap-3")

        def make():
            box.clear()
            goods = store.get_goods(choice.value, self.trade.db) if choice.value else {
                "name": (typed.value or "").strip() or "[상품 이름]", "kind": course.KIND_OF.get(mall, store.GENERAL), "extra": {}, "description": ""}
            with box:
                ui.label("1. 아래 글을 복사해 ChatGPT, Claude, Gemini 같은 무료 AI에 붙여 넣으세요.").classes("font-semibold")
                self._copy_box("AI에게 부탁할 글", workshop.ask_ai(what.value, goods, mall, buyer=buyer.value or "", worries=worries.value or ""))
                ui.label("2. 받은 답을 여기에 붙여 넣으면 쓸 수 없는 말을 찾아 줍니다.").classes("font-semibold")
                answer = ui.textarea("AI가 준 답").classes("w-full").props("autogrow outlined debounce=500")
                found = ui.column().classes("w-full gap-1")

                def look():
                    problems = workshop.answer_findings(answer.value or "", goods["kind"], bool(goods["extra"].get("functional")))
                    found.clear()
                    if answer.value:
                        with found:
                            self._findings(problems)
                            if not problems:
                                ui.label("걸리는 말을 찾지 못했습니다. 사실과 맞는지 직접 한 번 읽어 보세요.")
                    return problems

                async def save():
                    if not (answer.value or "").strip():
                        ui.notify("AI가 준 답을 먼저 붙여 넣어 주세요.", type="warning")
                    elif any(row.level == STOP for row in look()):
                        ui.notify("쓸 수 없는 말을 먼저 고쳐 주세요.", type="warning")
                    elif await self._call(store.save_goods, {"description": answer.value}, goods["goods_id"], self.trade.db):
                        ui.notify("상품 설명에 저장했습니다.", type="positive")
                        self._goods_changed()

                answer.on_value_change(look)
                if goods.get("goods_id") and what.value == "page":
                    ui.button("검사하고 상품 설명에 저장", on_click=save, icon="save").props("outline").classes("self-start")

        with run:
            ui.button("부탁할 글 만들기", on_click=make, icon="auto_awesome").props("color=primary unelevated")

    def _tool_words(self, mall: str) -> None:
        ui = self.ui
        kind = ui.select(store.KINDS, value=course.KIND_OF.get(mall, store.GENERAL), label="상품 종류").classes("w-48")
        functional = ui.checkbox("기능성화장품으로 심사받거나 보고한 상품")
        functional.bind_visibility_from(kind, "value", backward=lambda value: value == store.BEAUTY)
        text = ui.textarea("검사할 글").classes("w-full").props("autogrow outlined debounce=500")
        box = ui.column().classes("w-full gap-1")

        def look():
            box.clear()
            if not (text.value or "").strip():
                return
            found = workshop.answer_findings(text.value, kind.value, functional.value)
            with box:
                self._findings(found)
                if not found:
                    ui.label("걸리는 말을 찾지 못했습니다.")

        for field in (kind, functional, text):
            field.on_value_change(look)
        ui.label("흔한 실수만 찾아 줍니다. 통과했다고 법에 맞는다는 뜻은 아닙니다. 건강기능식품 광고는 자율심의를 따로 받아야 합니다.").classes("ss-help")

    # ---- sums --------------------------------------------------------------------------------------------------------------------

    def _tool_sums(self, mall: str) -> None:
        self._count_card(mall, True)

    def _tool_rivals(self, mall: str) -> None:
        ui, unit = self.ui, "달러" if mall in DOLLARS else "원"
        ui.label("쇼핑몰에서 내 상품과 비슷한 것을 찾아 먼저 나오는 다섯 개를 적으세요. 별점 낮은 후기에서 가장 많이 나오는 불만을 한 줄로 적습니다.")
        mine = ui.number(f"내 판매가 ({unit}, 배송비 포함)", min=0).classes("w-60")
        fields = []
        for number in range(1, 6):
            with ui.row().classes("w-full gap-3 items-center border-b border-slate-200 pb-2"):
                fields.append({"price": ui.number(f"{number}번 상품 값 ({unit})", min=0).classes("w-40"), "reviews": ui.number("후기 수", min=0).classes("w-24"),
                               "worry": ui.input("많이 나오는 불만").classes("grow")})
        run = ui.row()
        box = ui.column().classes("w-full gap-2")

        def show():
            try:
                result = workshop.compare(mine.value or 0, [{name: field.value for name, field in row.items()} for row in fields])
            except ValueError as exc:
                self._error(exc)
                return
            self._keep(mall, worries=result["worries"])
            box.clear()
            with box, ui.column().classes(PANEL):
                ui.label(f"가장 싼 값 {result['low']:,.0f}{unit}, 가운데 값 {result['middle']:,.0f}{unit}, 가장 비싼 값 {result['high']:,.0f}{unit}").classes("font-bold")
                for line in result["lines"]:
                    ui.label(line)
                if result["worries"]:
                    ui.button("이 불만에 답하는 상세페이지 글 만들기", on_click=lambda: self._tool("page", mall), icon="auto_awesome").props("outline")

        with run:
            ui.button("견주어 보기", on_click=show, icon="compare_arrows").props("color=primary unelevated")

    def _tool_ads(self, mall: str) -> None:
        ui, dollars = self.ui, mall in DOLLARS
        money = (lambda value: f"-${-value:,.2f}" if value < 0 else f"${value:,.2f}") if dollars else (lambda value: f"{value:,.0f}원")
        unit, start = ("달러", (30, 12, 0.8, 2, 100)) if dollars else ("원", (20_000, 5_000, 200, 3, 30_000))
        labels = (f"판매가 ({unit})", f"광고 전 한 개에 남는 돈 ({unit})", f"한 번 누를 때 내는 돈 ({unit})", "100번 누르면 몇 명이 사나요?", f"써도 되는 광고비 ({unit})")
        ui.label("숫자는 예시입니다. 광고 화면에 나온 값과 내 상품의 값으로 바꾸세요. 광고비는 부가세까지 넣은 값입니다. 남는 돈은 [남는 돈 계산]에서 볼 수 있습니다.").classes("ss-help")
        with ui.row().classes("w-full gap-4 flex-wrap"):
            fields = [ui.number(label, value=value, min=0).props("debounce=400").classes("w-60") for label, value in zip(labels, start)]
        box = ui.column().classes(PANEL)

        def show():
            box.clear()
            with box:
                try:
                    plan = workshop.ad_plan(*(float(field.value or 0) for field in fields))
                except ValueError as exc:
                    ui.label(str(exc)).classes("text-red-800")
                    return
                good = plan["left_after"] > 0
                ui.label(f"한 개 파는 데 광고비가 {money(plan['per_sale'])} 듭니다. " + (f"광고비를 내고 {money(plan['left_after'])} 남습니다." if good else f"한 개 팔 때마다 {money(-plan['left_after'])} 손해입니다.")).classes(
                    "text-lg font-bold" + ("" if good else " text-red-800"))
                ui.label(f"한 번 누를 때 {money(plan['most_click'])}까지만 내야 손해가 안 납니다.")
                ui.label(f"광고 화면의 광고 수익률(ROAS)이 {plan['needed_return']:,.0f}%를 넘어야 본전입니다.")
                ui.label(f"적은 광고비로 약 {plan['clicks']:,.0f}번 누르고 {plan['sold']:,.1f}개 팔립니다. 광고비를 빼면 {money(plan['result'])}입니다.")
                ui.label(f"100번 누를 때까지 {money(plan['test_budget'])}쯤 듭니다. 그 전에는 잘되는지 알기 어렵습니다.").classes("ss-help")

        for field in fields:
            field.on_value_change(show)
        show()

    def _tool_check(self, mall: str) -> None:
        ui = self.ui
        ui.label("판매자 화면의 통계에서 지난 7일 숫자를 옮겨 적으세요.")
        with ui.row().classes("w-full gap-4 flex-wrap"):
            fields = [ui.number(label, min=0, format="%d").classes("w-44") for label in ("본 횟수 (노출)", "누른 횟수 (클릭)", "산 횟수 (주문)", "반품")]
        run = ui.row()
        box = ui.column().classes("w-full gap-2")

        def show():
            try:
                result = workshop.diagnose(*(float(field.value or 0) for field in fields))
            except ValueError as exc:
                self._error(exc)
                return
            box.clear()
            with box, ui.column().classes(PANEL):
                ui.label(result["place"]).classes("text-lg font-bold")
                ui.label(f"100번 보일 때 {result['click']:.1f}번 누르고, 100번 누를 때 {result['buy']:.1f}번 샀습니다.")
                ui.label("이번 주에는 아래에서 하나만 고치세요. 여러 개를 함께 바꾸면 무엇이 효과였는지 알 수 없습니다.").classes("ss-help")
                for text, tool in result["todo"]:
                    with ui.row().classes("w-full items-center justify-between gap-2"):
                        ui.label("• " + text)
                        if tool:
                            ui.button(TOOLS[tool][0], on_click=lambda _, tool=tool: self._tool(tool, mall)).props("flat dense no-wrap")

        with run:
            ui.button("어디가 막혔는지 보기", on_click=show, icon="insights").props("color=primary unelevated")
        ui.label(f"본 횟수 {workshop.ENOUGH_SEEN:,}번, 누른 횟수 {workshop.ENOUGH_CLICKS}번, 누르거나 사는 비율 1%는 처음 볼 때 쓰는 어림 기준입니다. 상품마다 다릅니다.").classes("ss-help")

    # ---- letters and the year -------------------------------------------------------------------------------------------------------

    def _tool_supplier(self, mall: str) -> None:
        ui = self.ui
        with ui.row().classes("w-full gap-4"):
            kind = ui.select(workshop.ASK_KINDS, value=course.KIND_OF.get(mall, store.GENERAL), label="무엇을 파나요?").classes("w-52")
            product = ui.input("상품 이름").props("debounce=400").classes("grow")

        def letter():
            return workshop.supplier_letter(kind.value, self.trade.licences(), product.value or "")

        box = self._copy_box("보낼 글", letter())
        for field in (kind, product):
            field.on_value_change(lambda: box.set_value(letter()))
        ui.label("프로그램이 보내지 않습니다. 복사해서 메일이나 문의 게시판에 직접 보내세요. 답은 글로 받아 두세요.").classes("ss-help")

    def _tool_replies(self, mall: str) -> None:
        ui = self.ui
        for number, (title, text) in enumerate(workshop.replies(mall, course.KIND_OF.get(mall, store.GENERAL))):
            with ui.expansion(title, value=number == 0).classes("w-full border-b border-slate-200"):
                self._copy_box("보낼 답", text)
        ui.label("[ ] 안은 직접 채우세요. 반품 기간은 내 가게와 쇼핑몰의 규칙에 맞춰 적습니다." if mall in ENGLISH else
                 "[ ] 안은 직접 채우세요. 온라인으로 산 상품은 받은 날부터 7일 안에 물릴 수 있는 것이 원칙입니다. 상하기 쉬운 상품처럼 예외가 있으면 상품 글에 미리 알려 두세요.").classes("ss-help")

    def _tool_season(self, mall: str) -> None:
        ui = self.ui
        for row in workshop.season(date.today().month):
            with ui.column().classes(PANEL):
                ui.label(f"{row['month']}월 · {row['what']}").classes("font-bold")
                if mall in ENGLISH:
                    ui.label(f"해외 행사: {row['abroad'] or '큰 행사가 적은 달입니다.'}")
                else:
                    ui.label(f"제철: {row['farm']}")
                    ui.label(f"행사와 살림: {row['events']}")
        ui.label("흔히 알려진 때를 적은 것입니다. 날씨와 품종, 해마다 달라지는 명절 날짜는 산지와 달력에서 확인하세요.").classes("ss-help")
