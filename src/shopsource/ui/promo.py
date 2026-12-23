"""홍보와 손님: what to post, videos, links, mail; and buyers, honest reviews and questions."""
from __future__ import annotations

from datetime import date

from ..channels import list_malls
from ..trade import customers, promo, store
from ..trade.rules import STOP

CARD = "w-full p-6 gap-4"
PARTS = {"plan": "홍보 달력", "video": "짧은 영상", "tags": "글과 검색", "mail": "메일", "ask": "손님 질문", "review": "후기 부탁", "people": "단골"}
_HELP = {"plan": "날마다 하나씩, 무엇을 찍고 어떤 글을 붙일지 정해 드립니다.", "video": "15초 영상의 장면과 자막입니다. 자막 파일은 캡컷에 넣을 수 있습니다.",
         "tags": "해시태그, 검색에 나오는 제목, 어디서 왔는지 세는 주소를 만듭니다.", "mail": "때마다 보낼 메일입니다.", "ask": "손님 말을 붙여 넣으면 답을 만들어 드립니다. 주문을 고르면 송장번호까지 채웁니다.",
         "review": "받은 지 닷새가 지난 손님에게 보낼 글입니다.", "people": "주문을 보고 자주 사는 손님과 오래 안 온 손님을 나눕니다."}


class PromoScreens:
    """Mixed into the hub; uses its ``ui``, ``trade`` and the shared pieces of the other screens."""

    def promo(self) -> None:
        ui = self.ui
        self._steady()
        self._title("홍보와 손님", "손님을 부르고, 답하고, 다시 오게 하는 일입니다. 글은 만들어 드리고 올리고 보내는 일은 직접 합니다.")
        self._places = {mall["key"]: mall["label"] for mall in list_malls()}
        query = ui.context.client.request.query_params
        self._asked_order = int(query["order"]) if query.get("order", "").isdigit() else None
        start = query.get("part") if query.get("part") in PARTS else "plan"
        chosen = ui.toggle(PARTS, value=start, on_change=lambda event: draw(event.value)).props("unelevated no-caps toggle-color=primary").classes("flex-wrap bg-white")
        board = ui.column().classes("w-full gap-5")

        def draw(part: str) -> None:
            board.clear()
            with board, ui.card().classes(CARD):
                ui.label(_HELP[part])
                getattr(self, f"_promo_{part}")()

        self._promo_open = lambda part: chosen.set_value(part)
        draw(start)

    def _promo_pick(self, draw, *, many: bool = False):
        """Mall and product, remembered between the parts.  Without a product it says what to do first."""
        ui, goods = self.ui, {row["goods_id"]: row["name"] for row in store.list_goods()}
        if not goods:
            ui.label("홍보할 상품이 아직 없습니다.").classes("text-lg font-bold")
            ui.label("상품을 하나 만들면 그 이름과 장점으로 글을 채워 드립니다.")
            ui.button("팔 상품 만들러 가기", on_click=lambda: ui.navigate.to("/goods"), icon="add_box").props("color=primary unelevated").classes("self-start")
            return None
        kept = self.trade.settings("promo")
        malls = {key: label for key, label in self._places.items() if key not in ("ai_group", "health", "beauty", "farm")}

        def changed():
            self.trade.save_settings("promo", {"mall": place.value, "goods": item.value if not many else (item.value or [None])[0]})
            draw()

        with ui.row().classes("w-full gap-4 flex-wrap items-end"):
            place = ui.select(malls, value=kept.get("mall") if kept.get("mall") in malls else "smartstore" if "smartstore" in malls else next(iter(malls)), label="어디에서 파나요?", on_change=lambda _: changed()).classes("w-48")
            first = kept.get("goods") if kept.get("goods") in goods else next(iter(goods))
            item = ui.select(goods, value=list(goods)[:3] if many else first, multiple=many, label="상품", on_change=lambda _: changed()).classes("w-80 max-w-full").props("use-chips" if many else "")
        return place, item

    # ---- plan ----------------------------------------------------------------------------------------------------

    def _promo_plan(self) -> None:
        ui = self.ui
        picked = self._promo_pick(lambda: draw(), many=True)
        if not picked:
            return
        place, items = picked
        with ui.row().classes("gap-3 items-end flex-wrap"):
            days = ui.select({7: "일주일", 14: "2주", 30: "한 달"}, value=14, label="기간", on_change=lambda _: draw()).classes("w-32")

            async def save():
                path = await self._call(promo.calendar_table, rows()) if items.value else None
                if path:
                    ui.download(path)

            ui.button("엑셀로 받기", on_click=save, icon="download").props("outline")
        box = ui.column().classes("w-full gap-2")

        def rows():
            return promo.calendar([store.get_goods(number) for number in items.value or []], place.value, date.today(), days.value)

        def draw():
            box.clear()
            with box:
                try:
                    plan = rows()
                except ValueError as exc:
                    ui.label(str(exc))
                    return
                for number, row in enumerate(plan):
                    when = "오늘" if number == 0 else f"{row['day']:%m월 %d일} ({'월화수목금토일'[row['day'].weekday()]})"
                    with ui.expansion(f"{when} · {promo.PLACES[row['place']]} · {row['title']}", caption=row["goods"], value=number == 0).classes("w-full border-b border-slate-200"):
                        ui.label("찍을 것: " + row["film"]).classes("font-semibold")
                        self._copy_box("붙일 글", row["caption"])

        draw()
        with ui.expansion("올리기 전에 볼 것", icon="fact_check").classes("w-full"):
            for line in promo.VIRAL:
                ui.checkbox(line)
        with ui.expansion("인스타그램에서 바로 사게 하기", icon="shopping_bag").classes("w-full"):
            for number, line in enumerate(promo.INSTAGRAM_SHOP, 1):
                ui.label(f"{number}. {line}")

    # ---- a short video -------------------------------------------------------------------------------------------

    def _promo_video(self) -> None:
        ui = self.ui
        picked = self._promo_pick(lambda: draw())
        if not picked:
            return
        place, item = picked
        angle = ui.select({number: row[0] for number, row in enumerate(promo.ANGLES)}, value=0, label="어떤 이야기로 할까요?", on_change=lambda _: draw()).classes("w-60")
        box = ui.column().classes("w-full gap-3")

        def draw():
            goods = store.get_goods(item.value)
            rows, fields = promo.script(goods, place.value, angle.value), []
            box.clear()
            with box:
                for row in rows:
                    with ui.row().classes("w-full items-center gap-4 border-b border-slate-200 pb-2 flex-wrap"):
                        ui.label(f"{row['start']:g}~{row['end']:g}초").classes("font-bold w-20")
                        ui.label(row["shot"]).classes("grow").style("flex-basis:240px")
                        fields.append(ui.input("화면 글자", value=row["words"]).classes("w-72 max-w-full"))
                ui.label("[ ] 안에는 사실인 말만 직접 적으세요.").classes("ss-help")

                async def save():
                    done = [{**row, "words": (field.value or "").strip()} for row, field in zip(rows, fields)]
                    if any(found.level == STOP for found in promo.text_findings("\n".join(row["words"] for row in done), goods)):
                        ui.notify("쓸 수 없는 말이 있습니다. 글자를 고쳐 주세요.", type="warning")
                        return
                    path = await self._call(promo.save_srt, goods, done)
                    if path:
                        ui.download(path)
                        ui.notify("자막 파일을 받았습니다.", type="positive")

                ui.button("캡컷에 넣을 자막 파일 받기", on_click=save, icon="subtitles").props("color=primary unelevated").classes("self-start")
                self._copy_box("함께 올릴 글", promo.caption(goods, place.value, "tiktok" if place.value in promo.ENGLISH_MALLS else "reels", angle.value))

        draw()
        with ui.expansion("캡컷에서 만드는 순서", icon="movie").classes("w-full"):
            for number, line in enumerate(("휴대폰을 세로로 들고 위의 다섯 장면을 찍습니다.", "컴퓨터용 캡컷에서 새 프로젝트를 열고 영상을 순서대로 놓습니다.", "자막 메뉴의 [파일 가져오기]로 받은 자막 파일을 넣습니다. 메뉴 이름은 판에 따라 다를 수 있습니다.",
                                           "음악은 상업용으로 써도 되는 것만 고릅니다.", "세로 9:16으로 내보냅니다."), 1):
                ui.label(f"{number}. {line}")
            ui.link("캡컷 열기", "https://www.capcut.com/", new_tab=True)
            ui.label("캡컷과 AdCreative.ai는 다른 프로그램이 연결하는 공식 방법을 찾지 못해 직접 옮겨야 합니다. AdCreative.ai는 무료 체험이 끝나면 자동으로 결제된다는 안내가 있으니 카드 등록 전에 확인하세요.").classes("ss-help")

    # ---- tags, search text, links ----------------------------------------------------------------------------------------

    def _promo_tags(self) -> None:
        ui = self.ui
        picked = self._promo_pick(lambda: draw())
        if not picked:
            return
        place, item = picked
        box = ui.column().classes("w-full gap-4")

        def draw():
            goods = store.get_goods(item.value)
            found = promo.seo(goods, place.value, self.trade.licences().get("name", ""))
            box.clear()
            with box:
                self._copy_box("해시태그 (다섯 개까지)", " ".join(promo.hashtags(goods, place.value)))
                for line in promo.TAG_RULES:
                    ui.label("• " + line).classes("ss-help")
                ui.separator()
                self._copy_box(f"검색 결과 제목 ({len(found['title'])}자)", found["title"])
                self._copy_box(f"검색 결과 설명 ({len(found['text'])}자)", found["text"])
                if found["address"]:
                    self._copy_box("상품 주소 끝부분", found["address"])
                ui.label("쇼피파이는 상품 화면 맨 아래의 검색 엔진 목록에 붙여 넣습니다. 사진 설명에는 상품 이름을 그대로 적으세요.").classes("ss-help")

        draw()
        ui.separator()
        ui.label("어디서 온 손님인지 세는 주소").classes("text-lg font-bold")
        ui.label("올리는 곳마다 다른 주소를 쓰면 어느 글에서 팔렸는지 볼 수 있습니다.")
        with ui.row().classes("w-full gap-3 items-end flex-wrap"):
            address = ui.input("상품이나 쇼핑몰 주소", placeholder="https://").classes("w-96 max-w-full")
            where = ui.select(promo.PLACES, value="reels", label="올릴 곳").classes("w-48")
            name = ui.input("글 이름", value=f"{date.today():%m%d}").classes("w-32")
        made = ui.column().classes("w-full")

        def make():
            try:
                text = promo.link(address.value or "", where.value, name.value or "")
            except ValueError as exc:
                self._error(exc)
                return
            made.clear()
            with made:
                self._copy_box("이 주소를 쓰세요", text)

        ui.button("주소 만들기", on_click=make, icon="link").props("color=primary unelevated").classes("self-start")

    # ---- mail ------------------------------------------------------------------------------------------------------------

    def _promo_mail(self) -> None:
        ui = self.ui
        picked = self._promo_pick(lambda: draw())
        if not picked:
            return
        place, item = picked
        box = ui.column().classes("w-full gap-2")

        def draw():
            goods, shop = store.get_goods(item.value), self.trade.licences().get("name", "")
            box.clear()
            with box:
                with ui.column().classes("w-full gap-1 bg-amber-50 rounded-xl p-4"):
                    ui.label("보내기 전에 꼭 지킬 것").classes("font-bold")
                    for line in promo.MAIL_RULES["en" if place.value in promo.ENGLISH_MALLS else "ko"]:
                        ui.label("• " + line)
                for number, kind in enumerate(promo.MAILS):
                    row = promo.mail(kind, place.value, shop, goods)
                    with ui.expansion(row["title"], caption=row["when"], value=number == 0).classes("w-full border-b border-slate-200"):
                        self._copy_box("제목", row["subject"])
                        self._copy_box("본문", row["text"])

        draw()

    # ---- questions ----------------------------------------------------------------------------------------------------------

    def _promo_ask(self) -> None:
        ui = self.ui
        orders = {row["order_id"]: f"{self._places.get(row['channel'], row['channel'])} · {row['receiver']} · {row['goods_name'] or row['product_name']}" for row in store.list_orders(tuple(store.STATUS_KO))[:500]}
        text = ui.textarea("손님이 한 말", placeholder="예: 주문한 지 나흘이 지났는데 언제 오나요?").classes("w-full").props("autogrow outlined")
        with ui.row().classes("w-full gap-4 items-end flex-wrap"):
            order = ui.select({0: "주문을 모름", **orders}, value=self._asked_order if self._asked_order in orders else 0, label="어느 주문인가요?", with_input=True).classes("w-96 max-w-full")
            place = ui.select(self._places, value="smartstore" if "smartstore" in self._places else next(iter(self._places)), label="쇼핑몰").classes("w-48")
            place.bind_visibility_from(order, "value", backward=lambda value: not value)

        async def add():
            if await self._call(customers.add_question, text.value or "", order.value or None, place.value if not order.value else ""):
                text.value = ""
                draw()

        ui.button("답 만들기", on_click=add, icon="support_agent").props("color=primary unelevated").classes("self-start")
        box = ui.column().classes("w-full gap-3")

        def draw():
            box.clear()
            with box:
                rows = customers.questions()
                ui.label(f"답할 질문 {len(rows)}개").classes("text-lg font-bold")
                for row in rows:
                    with ui.column().classes("w-full gap-2 bg-slate-50 rounded-xl p-4"):
                        ui.label(f"{customers.TOPICS[row['topic']]}" + (f" · {orders.get(row['order_id'], '')}" if row["order_id"] else "")).classes("ss-help")
                        ui.label(row["text"]).classes("font-semibold").style("white-space:pre-wrap")
                        answer = self._copy_box("보낼 답 (고쳐서 쓰세요)", row["draft"])

                        async def done(_=None, number=row["question_id"], answer=answer):
                            if "[" in (answer.value or ""):
                                ui.notify("[ ] 안을 먼저 채워 주세요.", type="warning")
                                return
                            await self._call(customers.close_question, number, answer.value or "")
                            draw()

                        ui.button("보냈어요", on_click=done, icon="done").props("outline").classes("self-start")
                often = customers.often()
                if often:
                    with ui.column().classes("w-full gap-1 bg-blue-50 rounded-xl p-4"):
                        ui.label("자주 오는 질문").classes("font-bold")
                        ui.label(", ".join(f"{name} {count}번" for name, count in often) + ". 상세페이지에 답을 미리 적으면 질문이 줄어듭니다.")

        draw()
        ui.label("답은 쇼핑몰의 손님 문의 화면에 붙여 넣으세요. 먹거나 바르고 아프다는 말에는 먼저 그만 쓰도록 안내하고 공급처에 바로 알리세요.").classes("ss-help")

    # ---- honest reviews --------------------------------------------------------------------------------------------------------

    def _promo_review(self) -> None:
        ui = self.ui
        with ui.column().classes("w-full gap-1 bg-amber-50 rounded-xl p-4"):
            for line in customers.REVIEW_RULES:
                ui.label("• " + line)
        box = ui.column().classes("w-full gap-3")

        def draw():
            rows = customers.review_list()
            box.clear()
            with box:
                ui.label(f"부탁할 손님 {len(rows)}명").classes("text-lg font-bold")
                if not rows:
                    ui.label(f"상품을 보낸 지 {customers.REVIEW_AFTER}일이 지난 손님이 여기에 나옵니다.")
                for row in rows[:30]:
                    with ui.expansion(f"{row['receiver']} · {row['goods_name'] or row['product_name']}", caption=self._places.get(row["channel"], row["channel"])).classes("w-full border-b border-slate-200"):
                        self._copy_box("보낼 글", row["message"])

                        async def done(_=None, number=row["order_id"]):
                            await self._call(customers.asked, number)
                            draw()

                        ui.button("부탁했어요", on_click=done, icon="done").props("outline")

        draw()

    # ---- buyers ---------------------------------------------------------------------------------------------------------------------

    def _promo_people(self) -> None:
        ui, rows = self.ui, customers.people()
        if not rows:
            ui.label("아직 손님이 없습니다. 주문이 들어오면 자동으로 채워집니다.").classes("font-bold")
            ui.button("홍보 달력 보기", on_click=lambda: self._promo_open("plan"), icon="calendar_month").props("color=primary unelevated").classes("self-start")
            return
        again = sum(1 for row in rows if row["count"] > 1)
        self._figures((("손님", f"{len(rows)}명", "주문한 사람"), ("다시 산 손님", f"{again}명", f"{again / len(rows):.0%}"), ("오래 안 온 손님", f"{sum(1 for row in rows if row['kind'] == '오래 안 온 손님')}명", f"{customers.QUIET}일 넘게"),
                       ("한 사람이 쓴 돈", f"{sum(row['total'] for row in rows) / len(rows):,.0f}원", "평균")))
        self._plain_table(("손님", "구분", "주문", "쓴 돈", "마지막", "다음에 할 일"), [(row["name"], row["kind"], f"{row['count']}번", f"{row['total']:,}원", str(row["last"]), row["next"]) for row in rows[:300]])

        async def save():
            path = await self._call(customers.people_table, rows, self._places)
            if path:
                ui.download(path)

        ui.button("엑셀로 받기", on_click=save, icon="download").props("outline").classes("self-start")
        ui.label("쇼핑몰이 이름과 전화번호를 가리면 같은 손님을 다른 사람으로 셀 수 있습니다.").classes("ss-help")
