"""How the money is made: goals counted backwards, the operator's own results, and answers to copy.

Only drawing happens here; the sums and texts live in ``shopsource.trade.growth``.
"""
from __future__ import annotations

from datetime import date

from ..trade import broker, growth, starter
from ..trade.guides import COURSE_CARE, COURSE_SOURCE, FEE_GUESS

CARD = "w-full p-6 gap-3"
PANEL = "w-full gap-1 bg-slate-100 rounded-xl p-4"


def won(value) -> str:
    return f"{value:,.0f}원"


class PlanScreens:
    """Mixed into the brokerage page; also gives every other mall its "how many must I sell" card."""

    # ---- brokerage: the goal and the record ------------------------------------------------------------------

    def _money_place(self) -> None:
        numbers = growth.record(my_tax=self._my_tax())
        self._goal_card(numbers)
        self._record_card(numbers)
        self._course_card()

    def _per_item(self) -> int:
        """What one sale leaves on average over the products written down."""
        left = [broker.money(offer, 100, 100 * offer["price"], 100, my_tax=self._my_tax())["profit"] / 100 for offer in broker.list_offers()]
        left = [value for value in left if value > 0]
        return round(sum(left) / len(left)) if left else 0

    def _goal_card(self, numbers: dict) -> None:
        ui, saved, per_item = self.ui, self.trade.settings("broker_plan"), self._per_item()
        name = "보통으로 보면"
        sold, answer, agree = growth.CASES[name]
        with ui.card().classes(CARD):
            ui.label("한 달에 얼마를 남기고 싶으세요?").classes("ss-card-title")
            ui.label("목표에서 거꾸로 계산해, 공동구매를 몇 번 열고 제안을 하루에 몇 번 보내야 하는지 보여 드립니다.").classes("ss-help")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                goal = ui.number("한 달에 남길 돈 (원)", value=saved.get("goal") or 300_000, min=0, step=100_000, format="%d").classes("w-48")
                item = ui.number("한 개 팔 때 남는 돈 (원)", value=per_item or 1_500, min=0, format="%d").classes("w-52")
                costs = ui.number("한 달 샘플값과 그 밖의 돈 (원)", value=saved.get("costs") or 0, min=0, format="%d").classes("w-60")
            ui.label("적어 둔 상품의 평균입니다." if per_item else "아직 적은 상품이 없어 임시로 1,500원(3만 원짜리의 5%)을 넣었습니다.").classes("ss-help")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                each = ui.number("공동구매 한 번에 팔리는 수", value=numbers["sold_each"] or sold, min=1, format="%d").classes("w-52")
                answers = ui.number("제안 100번에 답 오는 수", value=numbers["answer_percent"] or answer, min=0, max=100).classes("w-52")
                agrees = ui.number("답 100번에 합의하는 수", value=numbers["agree_percent"] or agree, min=0, max=100).classes("w-52")
            own = [text for key, text in (("sold_each", "팔리는 수"), ("answer_percent", "답 오는 수"), ("agree_percent", "합의하는 수")) if numbers[key]]
            ui.label(f"{', '.join(own)}는 내 기록으로 계산했습니다. 나머지는 짐작한 숫자입니다." if own else
                     "이 세 숫자는 짐작한 값이고 통계가 아닙니다. 제안을 20번 보내고 세 번 정산하면 내 기록으로 바뀝니다.").classes("text-amber-900")
            box = ui.column().classes("w-full gap-4")

            def show():
                box.clear()
                with box:
                    try:
                        values = (int(goal.value or 0), int(item.value or 0), int(each.value or 0), answers.value or 0, agrees.value or 0)
                        spent = int(costs.value or 0)
                        result = growth.plan(*values, costs=spent)
                        cases, levers = growth.cases(values[0], values[1], costs=spent), growth.levers(*values, costs=spent)
                    except ValueError as exc:
                        ui.label(str(exc)).classes("text-red-800")
                        return
                    self._goal_result(values, spent, result, cases, levers)

            def changed():
                self.trade.save_settings("broker_plan", {"goal": int(goal.value or 0), "costs": int(costs.value or 0)})
                show()

            for field in (goal, item, costs, each, answers, agrees):
                field.props("debounce=400")
                field.on_value_change(changed)
            show()

    def _goal_result(self, values: tuple, spent: int, result: dict, cases: list[dict], levers: list[dict]) -> None:
        ui = self.ui
        with ui.column().classes(PANEL):
            ui.label(f"한 달에 {won(values[0])}을 남기려면 {result['items']:,}개를 팔아야 합니다").classes("text-lg font-bold")
            ui.label(f"공동구매 {result['buys']:,}번, 새 제안 {result['proposals']:,}번이 필요합니다. 한 달에 20일 일하면 하루 {result['per_day']:,}번입니다.")
            if result["possible"]:
                ui.label("이 숫자대로라면 혼자서도 해 볼 만한 양입니다. 조심스럽게 본 줄도 함께 보세요.").classes("text-green-800 font-semibold")
            else:
                ui.label("혼자 하기에는 많습니다. 목표를 낮추거나, 아래에서 가장 많이 줄어드는 방법부터 바꿔 보세요.").classes("text-red-800 font-semibold")
            if spent:
                ui.label(f"먼저 쓴 {won(spent)}을 되찾는 데만 {growth.break_even(spent, values[1]):,}개를 팔아야 합니다.").classes("ss-help")
        self._plan_table("경우에 따라 이렇게 달라집니다", [
            (case["name"], f"한 번에 {case['sold']}개, 제안 100번에 답 {case['answer']}번, 답 100번에 합의 {case['agree']}번", case) for case in cases])
        ui.label("한 개도 안 팔리는 공동구매도 흔합니다. 다섯 번 연 분이 공개한 기록에서도 한 번은 한 개도 팔리지 않았습니다.").classes("ss-help")
        self._plan_table("무엇을 바꾸면 쉬워질까요?", [(lever["text"], lever["how"], lever) for lever in levers])

    def _plan_table(self, title: str, rows: list[tuple[str, str, dict]]) -> None:
        ui = self.ui
        ui.label(title).classes("font-bold")
        for name, text, plan in rows:
            with ui.row().classes("w-full items-center justify-between gap-3 border-b border-slate-200 pb-2"):
                with ui.column().classes("gap-0 grow").style("flex-basis:300px"):
                    ui.label(name).classes("font-semibold")
                    ui.label(text).classes("ss-help")
                ui.label(f"공동구매 {plan['buys']:,}번 · 제안 하루 {plan['per_day']:,}번").classes("font-semibold" + ("" if plan["possible"] else " text-red-800"))

    def _record_card(self, numbers: dict) -> None:
        ui = self.ui
        with ui.card().classes(CARD):
            ui.label("내 성적표").classes("ss-card-title")
            with ui.row().classes("w-full gap-3 flex-wrap"):
                for label, value in (("물어본 업체", f"{numbers['asked']}곳"), ("보낸 제안", f"{numbers['sent']}건"), ("받은 답", f"{numbers['answered']}건"),
                                     ("합의", f"{numbers['agreed']}건"), ("판 수량", f"{numbers['sold']:,}개"), ("남은 돈", won(numbers["earned"]))):
                    with ui.column().classes("gap-0 bg-slate-100 rounded-xl px-4 py-3 grow").style("min-width:120px"):
                        ui.label(label).classes("ss-help")
                        ui.label(value).classes("text-xl font-bold")
            ui.label(growth.advice(numbers)).classes("font-semibold")
            ui.label("판 수량과 남은 돈은 정산을 시작한 공동구매만 셉니다. 남은 돈은 소득세를 빼기 전입니다.").classes("ss-help")

    def _course_card(self) -> None:
        ui = self.ui
        with ui.card().classes(CARD):
            ui.label("강의나 전자책을 사기 전에").classes("ss-card-title")
            for line in COURSE_CARE:
                ui.label("• " + line)
            ui.link("한국소비자원 자료 보기", COURSE_SOURCE, new_tab=True)

    # ---- where to begin, already chosen -------------------------------------------------------------------------

    def _starter_card(self) -> None:
        ui, waiting = self.ui, starter.missing()
        with ui.card().classes(CARD):
            ui.label(f"처음 시작할 분야를 골라 두었습니다: {starter.TITLE}").classes("ss-card-title")
            ui.label("상품을 잘 몰라도 됩니다. 조사해서 고른 분야와 먼저 물어볼 업체입니다.").classes("ss-help")
            for line in starter.WHY:
                with ui.row().classes("gap-2 no-wrap items-start"):
                    ui.icon("check").classes("text-green-700 mt-1")
                    ui.label(line)
            ui.label(starter.CARE).classes("text-amber-900")

            async def add():
                count = await self._call(starter.add)
                if count:
                    with self._host:
                        ui.notify(f"업체 {count}곳을 목록에 넣었습니다. 위에서부터 [물어보는 글]을 눌러 보세요.", type="positive")
                        self._go("companies")

            with ui.row().classes("gap-3 flex-wrap items-center"):
                if waiting:
                    ui.button(f"업체 {len(waiting)}곳 내 목록에 넣기", on_click=add, icon="playlist_add").props("color=primary unelevated")
                    ui.label("목록에 적기만 합니다. 업체에 연락이 가지 않습니다.").classes("ss-help")
                else:
                    ui.button("업체에 물어보러 가기", on_click=lambda: self._go("companies"), icon="edit_note").props("color=primary unelevated")
            with ui.expansion(f"업체 {len(starter.MAKERS)}곳 미리 보기", icon="factory").classes("w-full"):
                ui.label(f"{starter.CHECKED}에 각 홈페이지에서 확인했습니다. 아직 어느 곳과도 이야기한 적이 없습니다. "
                         "남는 돈은 업체가 30%를 주고 인플루언서에게 20%를 줄 때의 예시입니다.").classes("ss-help")
                for number, item in enumerate(starter.MAKERS, 1):
                    with ui.column().classes("w-full gap-0 border-b border-slate-200 py-2"):
                        with ui.row().classes("gap-3 items-center"):
                            ui.link(f"{number}. {item['name']}", item["link"], new_tab=True).classes("font-semibold")
                            if item["first"]:
                                ui.label("먼저 물어볼 곳").classes("text-sm bg-green-100 text-green-900 rounded px-2")
                        ui.label(item["product"] + (f" · {won(item['price'])} · 한 개 팔면 약 {won(starter.left_per_sale(item['price'], self._my_tax()))} 남음" if item["price"] else " · 가격은 물어봐야 합니다"))
                        ui.label(item["note"]).classes("ss-help")
            with ui.expansion("다른 분야는 왜 아닌가요?", icon="compare_arrows").classes("w-full"):
                for name, when, text in starter.OTHERS:
                    with ui.column().classes("w-full gap-0 border-b border-slate-200 py-2"):
                        ui.label(f"{name} · {when}").classes("font-semibold")
                        ui.label(text)
                ui.label(starter.HONEST).classes("ss-help pt-2")
                for name, address in starter.SOURCES:
                    ui.link(name, address, new_tab=True)

    # ---- brokerage: texts and small tools in other places ----------------------------------------------------------

    def _replies(self, role: str) -> None:
        ui = self.ui

        def copy(text):
            ui.clipboard.write(text)
            blank = "[" in text
            ui.notify("복사했습니다. [ ] 안은 직접 채워 주세요." if blank else "복사했습니다.", type="warning" if blank else "positive")

        with ui.expansion("이런 답이 오면 이렇게 말하세요", icon="forum").classes("w-full"):
            for question, answer in growth.REPLIES[role]:
                with ui.row().classes("w-full items-start justify-between gap-3 no-wrap border-b border-slate-200 py-2"):
                    with ui.column().classes("gap-0 grow"):
                        ui.label(question).classes("font-semibold")
                        ui.label(answer)
                    ui.button("복사", on_click=lambda _, text=answer: copy(text), icon="content_copy").props("outline no-wrap").classes("shrink-0")

    def _materials(self, item: dict) -> None:
        async def sent(text):
            await self._call(broker.add_log, item["partner_id"], broker.NOTE, "자료를 요청함\n" + text)
            self._broker_draw()

        self._text_dialog(f"{item['name']}에 자료를 부탁하는 글", growth.materials_message(item["partner_id"], self.trade.licences()),
                          "열 번 나눠 묻지 않도록 필요한 것을 한 번에 부탁합니다.", sent=sent)

    def _counter_box(self, deal: dict) -> None:
        ui = self.ui
        with ui.expansion("수수료를 더 달라고 하면", icon="calculate").classes("w-full"):
            most = growth.most_for_influencer(deal, tax=deal["influencer_tax"], my_tax=self._my_tax())
            ui.label(f"내게 판매액의 5%를 남기려면 {most:g}%까지 줄 수 있습니다." if most else "지금 조건으로는 내게 판매액의 5%를 남길 수 없습니다. 업체 수수료부터 다시 정하세요.").classes("font-semibold")
            asked = ui.number("상대가 말한 수수료 (%)", min=1, max=90).props("debounce=400").classes("w-52")
            box = ui.column().classes("w-full gap-2")

            def show():
                box.clear()
                if not asked.value:
                    return
                with box:
                    try:
                        result = growth.counter(deal, float(asked.value), my_tax=self._my_tax())
                    except ValueError as exc:
                        ui.label(str(exc)).classes("text-red-800")
                        return
                    ui.label(f"{asked.value:g}%를 주면 " + (f"내게 판매액의 {result['left']:g}%가 남습니다." if result["left"] > 0 else "내게 남는 돈이 없습니다.")).classes("text-green-800" if result["ok"] else "text-red-800")
                    for title, text in (("인플루언서에게 할 답", result["text"]), ("업체에 물어볼 글", result["company"])):
                        if text:
                            ui.button(title, on_click=lambda _, title=title, text=text: self._text_dialog(title, text), icon="edit_note").props("outline")

            asked.on_value_change(show)

    def _timeline(self, deal: dict) -> None:
        ui, today = self.ui, date.today()
        steps = growth.timeline(deal)
        coming = next((day for day, _ in steps if day >= today), None)
        with ui.expansion("날짜별로 할 일", icon="event_note", value=True).classes("w-full"):
            for day, text in steps:
                with ui.row().classes("w-full gap-3 no-wrap py-1" + (" text-slate-500" if day < today else "")):
                    ui.label(f"{day.month}월 {day.day}일").classes("font-bold").style("min-width:84px")
                    ui.label(text + (" (다음 할 일)" if day == coming else "")).classes("font-semibold" if day == coming else "")

    def _again(self, deal: dict) -> None:
        """After the sale: tell the result, and open the same pair again."""
        ui, deal_id = self.ui, deal["deal_id"]
        with ui.column().classes("w-full gap-2 border border-slate-200 rounded-xl p-4"):
            ui.label("결과를 알리고 다시 열기").classes("font-bold")
            ui.label("새 사람을 찾는 것보다 함께해 본 분과 다시 여는 편이 빠릅니다. 결과를 먼저 알려 주면 다음 이야기를 꺼내기 쉽습니다.").classes("ss-help")

            def tell(side, name):
                async def show():
                    text = await self._call(growth.result_message, deal_id, side, self.trade.licences())
                    if text:
                        self._text_dialog(f"{name}에게 보낼 결과", text, "숫자는 정산을 확정한 값입니다. [ ] 안은 직접 채우세요.")
                return show

            async def start():
                new = await self._call(broker.start_deal, deal["offer_id"], deal["influencer_id"])
                if new:
                    self._deal_close()
                    with self._host:
                        ui.notify("새 공동구매를 만들었습니다. 날짜와 조건을 다시 정해 주세요.", type="positive")
                        self._broker_draw()
                        self._deal_dialog(new)

            with ui.row().classes("gap-3 flex-wrap"):
                ui.button("업체에 보낼 결과", on_click=tell(broker.COMPANY, deal["company"]), icon="description").props("outline")
                ui.button("인플루언서에게 보낼 결과", on_click=tell(broker.INFLUENCER, deal["influencer"]), icon="description").props("outline")
                if deal["stage"] == broker.DONE:
                    ui.button("같은 조합으로 다시 열기", on_click=start, icon="replay").props("color=primary unelevated")

    # ---- every other mall ---------------------------------------------------------------------------------------------

    def _count_card(self, key: str, is_open: bool = False) -> None:
        """Price, costs and a goal in; what one sale leaves and how many are needed out."""
        ui, dollars = self.ui, key == "shopify"
        money = (lambda value: f"${value:,.2f}") if dollars else won
        unit, start = ("달러", {"goal": 300, "price": 30, "cost": 12, "ship": 0, "ad": 25, "back": 5, "lost": 10}) if dollars else (
            "원", {"goal": 300_000, "price": 20_000, "cost": 11_000, "ship": 3_000, "ad": 5, "back": 3, "lost": 6_000})
        labels = {"goal": f"한 달에 남길 돈 ({unit})", "price": f"판매가 ({unit})", "cost": f"상품값 ({unit})", "ship": f"내가 내는 배송비 ({unit})", "fee": "쇼핑몰과 결제 수수료 (%)",
                  "ad": "광고비 (판매가의 %)", "back": "반품 (100개 중 몇 개)", "lost": f"반품 한 건에 잃는 돈 ({unit})"}
        with ui.expansion("몇 개 팔아야 돈이 되나요?", icon="calculate", value=is_open).classes("w-full bg-white rounded-xl"):
            ui.label("숫자는 모두 예시입니다. 내 상품의 값으로 바꾸세요. 수수료는 상품 분류마다 달라 판매자 화면에서 확인해야 합니다.").classes("ss-help")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                fields = {name: ui.number(label, value={**start, "fee": FEE_GUESS.get(key, 10)}[name], min=0).props("debounce=400").classes("w-52") for name, label in labels.items()}
            vat = ui.checkbox("부가세가 있는 상품이고 나는 일반과세 사업자", value=key not in {"shopify", "shopee", "qoo10", "farm"})
            box = ui.column().classes(PANEL)

            def show():
                box.clear()
                number = {name: float(field.value or 0) for name, field in fields.items()}
                with box:
                    try:
                        result = growth.shop_plan(number["goal"], number["price"], number["cost"], number["ship"], number["fee"], number["ad"], number["back"], number["lost"], vat=vat.value)
                    except ValueError as exc:
                        ui.label(str(exc)).classes("ss-help")
                        return
                    if result["count"]:
                        ui.label(f"한 개에 {money(result['left'])} 남습니다. 한 달에 {result['count']:,}개, 하루에 {result['per_day']:,}개쯤 팔아야 합니다.").classes("text-lg font-bold")
                    else:
                        ui.label(f"한 개 팔 때마다 {money(-result['left'])} 손해입니다." if result["left"] < 0 else "팔아도 남는 돈이 없습니다.").classes("text-lg font-bold text-red-800")
                    for label, value in (("판매가", number["price"]), *((name, -part) for name, part in result["parts"].items() if part), (f"남는 돈 ({result['share']:.1f}%)", result["left"])):
                        with ui.row().classes("w-full max-w-md justify-between"):
                            ui.label(label)
                            ui.label(money(value).replace("$-", "-$")).classes("font-semibold")
                    if 0 < result["share"] < 10:
                        ui.label("남는 돈이 10%보다 적습니다. 광고비나 반품이 조금만 늘어도 손해가 납니다.").classes("text-red-800")

            for field in (*fields.values(), vat):
                field.on_value_change(show)
            show()
