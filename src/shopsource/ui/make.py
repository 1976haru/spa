"""첫 상품 만들기: one page that carries a product from an idea to a saved, checked listing text."""
from __future__ import annotations

from html import escape

from ..channels import API, CONSIGN, list_malls
from ..trade import maker, store, workshop
from ..trade.rules import STOP
from .plan import won

GUIDE = {"pick": "팔 물건을 하나 고릅니다. 연습이니 가볍게 골라도 됩니다. 언제든 바꿀 수 있습니다.",
         "market": "다른 사람은 얼마에 파는지, 산 사람은 무엇을 불평하는지 봅니다. 여기서 본 값이 다음 단계의 판매가로 이어집니다.",
         "money": "사 오는 값과 배송비를 빼고 얼마가 남는지 봅니다. 남지 않으면 여기서 멈추는 것이 돈을 아끼는 길입니다.",
         "name": "사람들이 찾는 말을 앞에 넣어 이름을 만듭니다. 고른 상품의 찾는 말이 이미 들어 있습니다.",
         "page": "앞에서 적은 것으로 상세페이지 글을 미리 써 두었습니다. [ ] 안만 사실대로 채우면 됩니다.",
         "finish": "손님이 볼 모습입니다. 괜찮으면 저장하고 쇼핑몰에 올릴 준비로 넘어갑니다."}
ORDER = [key for key, _label in maker.STEPS]


class MakeScreens:
    """Mixed into the hub; uses its ``ui``, ``trade``, ``_steady``, ``_call``, ``_ask``, ``_findings`` and ``_goods_dialog``."""

    def make(self, key: str) -> None:
        ui = self.ui
        mall = next((item for item in list_malls() if item["key"] == key), None)
        if mall is None or mall["desk"] == "" or key == "ai_group":
            ui.label("이 쇼핑몰에는 상품 만들기가 없습니다.").classes("ss-card-title")
            ui.link("상점가로 가기", "/")
            return
        self.mall_header(mall, f"/make/{key}")
        self._steady()
        with ui.row().classes("w-full items-center justify-between gap-3"):
            with ui.column().classes("gap-0"):
                ui.label("첫 상품 만들기").classes("ss-page-title")
                ui.label("가입이나 신고를 하지 않아도 끝까지 해 볼 수 있습니다. 적은 것은 이 컴퓨터에 저장됩니다.").classes("ss-help")
            ui.button("쇼핑몰 화면으로", on_click=lambda: ui.navigate.to(f"/mall/{key}"), icon="arrow_back").props("flat")
        board = ui.column().classes("w-full gap-4")

        def draw(step: str = "") -> None:
            state = maker.load(key, self.trade.db)
            now, problem = step or state["step"], ""
            if now == "finish":
                try:
                    state = maker.follow(key, self.trade.db)
                except ValueError as exc:
                    problem = str(exc)
            reached = max(ORDER.index(state["step"]), ORDER.index(now))
            board.clear()
            with board:
                with ui.element("div").classes("make-steps").props("role=tablist"):
                    for number, (name, label) in enumerate(maker.STEPS):
                        done = number < reached and name != now
                        with ui.element("button").props(f'aria-label="{label}"').classes("make-step" + (" now" if name == now else " done" if done else "")).props(
                                f'type=button{"" if number <= reached else " disabled"}').on("click", lambda _, name=name: draw(name)):
                            ui.label("✓" if done else str(number + 1)).classes("make-number")
                            ui.label(label).classes("make-label")
                with ui.element("div").classes("make-body"):
                    with ui.card().classes("w-full p-6 gap-4 min-w-0"):
                        ui.label(f"{ORDER.index(now) + 1}. {dict(maker.STEPS)[now]}").classes("ss-card-title")
                        ui.label(GUIDE[now])
                        if problem:
                            ui.label(problem).classes("text-red-800 font-bold")
                        getattr(self, f"_make_{now}")(key, mall, state, draw)
                    self._make_so_far(key, state)

        draw()
        self._goods_views = [lambda: draw("finish") if maker.load(key, self.trade.db)["step"] == "finish" else None]

    def _make_so_far(self, key: str, state: dict) -> None:
        ui = self.ui
        with ui.card().classes("w-full p-5 gap-2 min-w-0"):
            ui.label("지금까지 정한 것").classes("font-bold text-lg")
            rows = (("상품", state["idea"]), ("찾는 말", ", ".join(state["words"][:3])), ("본 상품", f"{len(state['rivals'])}개" if state["rivals"] else ""),
                    ("사 오는 값", won(state["cost"]) if state["cost"] else ""), ("팔 값", won(state["price"]) if state["price"] else ""), ("이름", state["name"]),
                    ("상세페이지", f"{len(state['page'])}자" if state["page"] else ""))
            for label, value in rows:
                with ui.row().classes("w-full no-wrap gap-3 border-b border-slate-100 pb-1"):
                    ui.label(label).classes("ss-help").style("min-width:76px")
                    ui.label(value or "아직").classes("min-w-0 break-words" + ("" if value else " text-slate-400"))
            if state["practice"]:
                ui.label("예시 숫자로 연습하는 중입니다.").classes("text-amber-900")
            if state["idea"]:
                def restart():
                    async def go():
                        maker.again(key, self.trade.db)
                        ui.navigate.to(f"/make/{key}")
                    self._ask("새 상품을 만들까요?", ["지금 적던 것을 비우고 처음부터 시작합니다.", "[내 상품]에 저장한 상품은 그대로 남습니다."], "새로 시작", go)
                ui.button("다른 상품으로 새로 시작", on_click=restart, icon="restart_alt").props("flat dense").classes("self-start")

    def _make_buttons(self, draw, back: str, label: str, action, icon: str = "arrow_forward") -> None:
        ui = self.ui
        with ui.row().classes("w-full justify-between gap-3 pt-2"):
            if back:
                ui.button("이전", on_click=lambda: draw(back), icon="arrow_back").props("flat")
            else:
                ui.element("span")
            ui.button(label, on_click=action, icon=icon).props("color=primary unelevated size=lg")

    # ---- the six steps --------------------------------------------------------------------------------------------

    def _make_pick(self, key, mall, state, draw) -> None:
        ui = self.ui

        async def choose(name, words):
            if await self._call(maker.pick, key, name, words, self.trade.db):
                draw("market")

        with ui.element("div").classes("w-full grid grid-cols-1 sm:grid-cols-2 gap-3"):
            for row in maker.ideas(key):
                with ui.column().classes("border border-slate-200 rounded-xl p-4 gap-1" + (" bg-blue-50" if row["name"] == state["idea"] else "")):
                    ui.label(row["name"]).classes("text-lg font-bold")
                    ui.label(row["why"]).classes("grow")
                    ui.label("공급처에 확인할 것: " + row["ask"]).classes("ss-help")
                    ui.button("이걸로 해 보기", on_click=lambda _, row=row: choose(row["name"], row["words"])).props("outline").classes("self-start")
        ui.label("위 목록은 처음 연습하기 좋은 예시입니다. 잘 팔린다는 보장은 아니니 다음 단계에서 직접 확인하세요.").classes("ss-help")
        with ui.expansion("직접 정하기", icon="edit", value=bool(state["idea"]) and state["idea"] not in {row["name"] for row in maker.ideas(key)}).classes("w-full"):
            def take(found):
                words.set_value("\n".join(found))

            self._words_taker = take
            name = ui.input("팔 상품", value=state["idea"]).classes("w-full")
            words = ui.textarea("사람들이 찾을 말 (한 줄에 하나" + (", 영어로)" if key in maker.ENGLISH else ")"), value="\n".join(state["words"])).props("autogrow").classes("w-full")
            with ui.row().classes("gap-3"):
                ui.button("이 상품으로 다음", on_click=lambda: choose(name.value, (words.value or "").splitlines()), icon="arrow_forward").props("color=primary unelevated")
                if key not in maker.ENGLISH:
                    ui.button("검색 수를 보고 고르기", on_click=lambda: self._tool("keywords", key), icon="search").props("outline")

    def _make_market(self, key, mall, state, draw) -> None:
        ui = self.ui
        unit = "원" if key not in maker.ABROAD else "원으로 바꾼 값"
        with ui.row().classes("gap-4 flex-wrap items-center"):
            ui.label(f"① ‘{state['words'][0] if state['words'] else state['idea']}’을 찾아봅니다.").classes("font-semibold")
            for name, link in maker.look_links(key, state["words"][0] if state["words"] else state["idea"]):
                ui.link(name, link, new_tab=True)
        ui.label("② 먼저 나오는 비슷한 상품을 세 개 이상 옮겨 적습니다. 불만은 별점이 낮은 후기에서 찾으세요.").classes("font-semibold")
        fields = []
        for number in range(5):
            old = state["rivals"][number] if number < len(state["rivals"]) else {}
            with ui.row().classes("w-full gap-3 items-center"):
                fields.append({"price": ui.number(f"{number + 1}번 값 ({unit}, 배송비 포함)", value=old.get("price"), min=0, format="%d").classes("w-56"),
                               "reviews": ui.number("후기 수", value=old.get("reviews"), min=0, format="%d").classes("w-24"),
                               "worry": ui.input("많이 나오는 불만", value=old.get("worry") or "").classes("grow")})

        async def go():
            rows = [{name: field.value for name, field in row.items()} for row in fields]
            done = await self._call(maker.market, key, rows, self.trade.db)
            if done:
                draw("money")
                if done["result"]:
                    self._report("시장에서 본 것", [f"가장 싼 값 {won(done['result']['low'])}, 가운데 값 {won(done['result']['middle'])}, 가장 비싼 값 {won(done['result']['high'])}", *done["result"]["lines"]])

        async def skip():
            await self._call(maker.market, key, [], self.trade.db)
            draw("money")

        self._make_buttons(draw, "pick", "적은 값으로 다음", go)
        ui.button("지금은 건너뛰기", on_click=skip).props("flat").classes("self-end")

    def _make_money(self, key, mall, state, draw) -> None:
        ui, practice = self.ui, {"on": state["practice"]}
        abroad = key in maker.ABROAD
        with ui.row().classes("w-full gap-4 flex-wrap"):
            cost = ui.number("사 오는 값 (원)", value=state["cost"], min=0, step=500, format="%d").classes("w-44")
            ship = ui.number("해외 배송비 (원)" if abroad else "내가 내는 배송비 (원)", value=state["ship"], min=0, step=500, format="%d").classes("w-44")
            price = ui.number("팔 값 (원)", value=state["price"], min=0, step=500, format="%d").classes("w-44")
            fee = ui.number("쇼핑몰 수수료 (%)", value=state["fee"], min=0, max=50).classes("w-40")
        vat = ui.checkbox("부가세를 내는 상품이고 나는 일반과세 사업자", value=state["vat"])
        ui.label("수수료는 임시값입니다. 상품 분류마다 다르니 판매자 화면에서 확인하세요.").classes("ss-help")
        with ui.expansion("사 오는 값은 어디서 알 수 있나요?", icon="help", value=not state["cost"]).classes("w-full"):
            for name, link, text in maker.SUPPLIERS:
                with ui.row().classes("gap-2 items-center"):
                    ui.link(name, link, new_tab=True)
                    ui.label(text)
            with ui.row().classes("gap-3 pt-2"):
                ui.button("공급처에 물어볼 글", on_click=lambda: self._tool("supplier", key), icon="forum").props("outline")

                def example():
                    practice["on"] = True
                    cost.set_value(maker.EXAMPLE["cost"]); ship.set_value(maker.EXAMPLE["ship"]); price.set_value(price.value or maker.EXAMPLE["price"])
                    practice["on"] = True

                ui.button("예시 숫자로 연습하기", on_click=example, icon="school").props("outline")
        box = ui.column().classes("w-full gap-2 bg-slate-100 rounded-xl p-4")

        def values():
            return {"cost": cost.value, "ship": ship.value, "price": price.value, "fee": fee.value, "vat": vat.value}

        def show():
            box.clear()
            with box:
                try:
                    result = maker.count(values())
                except ValueError as exc:
                    ui.label(str(exc))
                    return
                look = {"good": "text-green-800", "thin": "text-amber-900", "loss": "text-red-800"}[result["verdict"]]
                ui.label(f"한 개 팔면 {won(result['left'])} 남습니다." if result["left"] > 0 else f"한 개 팔 때마다 {won(-result['left'])} 손해입니다.").classes(f"text-xl font-bold {look}")
                colors = {"상품값": "#64748b", "배송비": "#94a3b8", "쇼핑몰 수수료": "#c98a3d", "반품으로 잃는 돈": "#d9c26b", "내야 할 부가세": "#b4a7d6"}
                parts = [(name, value, colors.get(name, "#cbd5e1")) for name, value in result["parts"].items() if value > 0]
                parts += [("남는 돈", result["left"], "#15803d")] if result["left"] > 0 else []
                with ui.element("div").classes("money-bar"):
                    for _name, value, color in parts:
                        ui.element("div").style(f"flex:{value:.2f};background:{color}")
                with ui.row().classes("gap-x-5 gap-y-1 flex-wrap"):
                    for name, value, color in parts:
                        with ui.row().classes("items-center gap-2 no-wrap"):
                            ui.element("span").classes("money-key").style(f"background:{color}")
                            ui.label(f"{name} {won(value)}")
                if result["verdict"] != "good" and result["need"]:
                    with ui.row().classes("items-center gap-3"):
                        ui.label(f"{won(result['need'])}부터 팔면 판매가의 {maker.GOOD_SHARE}%가 남습니다.")
                        ui.button("이 값으로 바꾸기", on_click=lambda: price.set_value(result["need"])).props("outline dense")
                if result["count"]:
                    ui.label(f"한 달에 30만 원을 남기려면 {result['count']:,}개를 팔아야 합니다. 100개 중 3개가 반품된다고 보았고, 광고비는 빼지 않았습니다.").classes("ss-help")

        def typed():
            practice["on"] = False
            show()

        for field in (cost, ship):
            field.on_value_change(typed)
        for field in (price, fee, vat):
            field.on_value_change(show)
        show()

        async def go():
            if await self._call(maker.money, key, *values().values(), practice["on"], self.trade.db):
                draw("name")

        self._make_buttons(draw, "market", "이 값으로 다음", go)

    def _make_name(self, key, mall, state, draw) -> None:
        ui, english = self.ui, key in maker.ENGLISH
        words = ui.textarea("찾는 말 (중요한 것부터)", value="\n".join(state["words"])).props("autogrow debounce=400").classes("w-full")
        with ui.row().classes("w-full gap-4 flex-wrap"):
            details = ui.input("특징 (쉼표로 나눠 두세 가지)", value=state["details"], placeholder="foldable, soft grip" if english else "접이식, 물 빠짐 구멍").props("debounce=400").classes("w-72")
            capacity = ui.input("크기나 개수", value=state["capacity"], placeholder="3 pcs" if english else "3개 세트").props("debounce=400").classes("w-44")
            brand = ui.input("상표나 제조사 (있으면)", value=state["brand"]).props("debounce=400").classes("w-52")
        ui.label("이름 고르기").classes("font-semibold")
        choices = ui.column().classes("w-full gap-1")
        own = ui.input("고른 이름 (고쳐도 됩니다)", value=state["name"]).props("debounce=400").classes("w-full")
        found = ui.column().classes("w-full gap-1")

        def now():
            return {**state, "words": [line.strip() for line in (words.value or "").splitlines() if line.strip()], "details": details.value or "", "capacity": capacity.value or "", "brand": brand.value or ""}

        def look():
            found.clear()
            place = key if key in workshop.NAME_RULES else "smartstore"
            with found:
                ui.label(f"{len(own.value or '')}자 · {workshop.NAME_RULES[place]['note']}").classes("ss-help")
                self._findings(workshop.name_findings(place, own.value or "", maker.KIND_OF.get(key, store.GENERAL)))

        def suggest(first=False):
            choices.clear()
            try:
                rows = maker.names(key, now())
            except ValueError:
                return
            if not first or not own.value:
                own.set_value(rows[0])
            with choices:
                for text in rows:
                    ui.button(text, on_click=lambda _, text=text: own.set_value(text)).props("outline no-caps align=left").classes("w-full")
            look()

        for field in (words, details, capacity, brand):
            field.on_value_change(lambda: suggest())
        own.on_value_change(look)
        suggest(True)

        async def go():
            text = " ".join((own.value or "").split())
            if not text:
                ui.notify("이름을 정해 주세요.", type="warning")
                return
            if any(row.level == STOP for row in workshop.name_findings(key, text, maker.KIND_OF.get(key, store.GENERAL))):
                ui.notify("쓸 수 없는 말을 먼저 고쳐 주세요.", type="warning")
                return
            fresh = now()
            await self._call(maker.keep, key, self.trade.db, name=text, step="page", **{name: fresh[name] for name in ("words", "details", "capacity", "brand")})
            draw("page")

        self._make_buttons(draw, "money", "이 이름으로 다음", go)

    def _make_page(self, key, mall, state, draw) -> None:
        ui = self.ui
        buyer = ui.input("누가 쓸까요?", value=state["buyer"], placeholder="people with long hair" if key in maker.ENGLISH else "좁은 주방에서 요리하는 분").classes("w-full")
        text = ui.textarea("상세페이지 글", value=state["page"] or maker.draft_page(key, state)).props("autogrow outlined debounce=500").classes("w-full")
        found = ui.column().classes("w-full gap-1")

        def look():
            found.clear()
            with found:
                self._findings(maker.page_findings(key, text.value or ""))

        def rewrite():
            text.set_value(maker.draft_page(key, {**state, "buyer": buyer.value or ""}))

        text.on_value_change(look)
        look()
        with ui.row().classes("gap-3 flex-wrap"):
            ui.button("적은 것으로 글 다시 만들기", on_click=rewrite, icon="refresh").props("outline")
        with ui.expansion("무료 AI로 더 좋은 글 만들기", icon="auto_awesome").classes("w-full"):
            ui.label("아래 글을 복사해 ChatGPT, Claude, Gemini 같은 AI에 붙여 넣고, 받은 답을 위의 칸에 붙여 넣으세요.")
            self._copy_box("AI에게 부탁할 글", workshop.ask_ai("page", {"name": state["name"], "kind": maker.KIND_OF.get(key, store.GENERAL), "description": text.value,
                                                                "extra": {"capacity": state["capacity"], "maker": state["brand"]}}, key, buyer=state["buyer"], worries=state["worries"]))
        with ui.expansion("찍을 사진 다섯 장", icon="photo_camera").classes("w-full"):
            for number, line in enumerate(maker.PHOTOS, 1):
                ui.label(f"{number}. {line}")
            ui.label("다른 가게의 사진을 가져다 쓰면 안 됩니다. 공급처가 써도 된다고 한 사진이나 직접 찍은 사진만 쓰세요.").classes("ss-help")

        async def go():
            if any(row.level == STOP for row in maker.page_findings(key, text.value or "")):
                ui.notify("쓸 수 없는 말을 먼저 고쳐 주세요.", type="warning")
                return
            await self._call(maker.keep, key, self.trade.db, buyer=buyer.value or "", page=(text.value or "").strip(), step="finish")
            draw("finish")

        self._make_buttons(draw, "name", "손님이 볼 모습 보기", go)

    def _make_finish(self, key, mall, state, draw) -> None:
        ui = self.ui
        with ui.element("div").classes("make-shop"):
            with ui.element("div").classes("make-photo"):
                ui.icon("add_a_photo").classes("text-4xl")
                ui.label("대표 사진 자리")
            ui.label(state["name"]).classes("text-lg font-bold pt-3")
            ui.label(won(state["price"] or 0)).classes("text-2xl font-bold")
            ui.html("<br>".join(f"<b>{escape(line)}</b>" if line.startswith("■") or line.isupper() else escape(line) for line in state["page"].splitlines()), sanitize=False).classes("pt-3").style("line-height:1.7")
        if state["practice"]:
            ui.label("예시 숫자로 끝까지 해 봤습니다. 이 순서를 진짜 상품으로 한 번 더 하면 됩니다.").classes("text-lg font-bold")
            ui.button("진짜 값 넣으러 가기", on_click=lambda: draw("money"), icon="arrow_back").props("color=primary unelevated size=lg").classes("self-start")
            return
        if not state["goods_id"]:
            async def save():
                if await self._call(maker.finish, key, self.trade.db):
                    ui.notify("내 상품에 저장했습니다.", type="positive")
                    draw("finish")

            self._make_buttons(draw, "page", "내 상품에 저장하기", save, "save")
            return
        ui.separator()
        ui.label("저장했습니다. 이제 올릴 준비를 합니다.").classes("text-lg font-bold")
        left = maker.missing(key, state, self.trade.licences(), self.trade.db)
        if left:
            with ui.column().classes("w-full gap-1 bg-amber-50 rounded-xl p-4"):
                ui.label(f"쇼핑몰에 올리려면 {len(left)}가지가 더 필요합니다").classes("font-bold")
                for line in left:
                    ui.label("• " + line)
        else:
            ui.label("필요한 정보를 모두 채웠습니다.").classes("text-green-800")
        with ui.row().classes("gap-3 flex-wrap"):
            ui.button("빠진 정보 채우기", on_click=lambda: self._goods_dialog(state["goods_id"], maker.KIND_OF.get(key), key if key in {"smartstore", "shopee", "qoo10"} else None), icon="edit").props("outline" if not left else "color=primary unelevated")
            ui.button("글 고치기", on_click=lambda: draw("page"), icon="article").props("outline")
        words = {API: f"다음: {mall['label']} 계정 연결하고 올리기", CONSIGN: "다음: 올릴 쇼핑몰 고르기"}.get(mall["desk"], "다음: 상품표 받아 올리기")
        with ui.element("section").classes("hub-next"):
            with ui.column().classes("gap-1 grow").style("flex-basis:300px"):
                ui.label("다음 할 일").classes("hub-next-help")
                ui.label(words.removeprefix("다음: ")).classes("hub-next-title")
            ui.button("쇼핑몰 화면으로", color=None, on_click=lambda: ui.navigate.to(f"/mall/{key}")).props("unelevated no-caps")
