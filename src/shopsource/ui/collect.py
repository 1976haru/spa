"""상품 모으기, 상세페이지 그림, 큐텐 화면, 쇼피 끌어올리기, 쇼피파이 브랜드와 Printful."""
from __future__ import annotations

import base64

from ..shop_design import service as design_service
from ..trade import abroad, collect, picture, printful, promo, shopee, store
from ..trade.rules import STOP
from .trade import uploaded, won

CARD = "w-full p-6 gap-4"


def _inline(data: bytes, kind: str = "png") -> str:
    return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"


class CollectScreens:
    # ---- finding goods -----------------------------------------------------------------------------------------

    def collect(self) -> None:
        ui = self.ui
        self._steady()
        self._title("상품 모으기", "팔 상품을 공급처에서 찾아 내 상품으로 가져옵니다. 처음이라면 도매꾹이 쉽습니다.")
        chosen = ui.toggle({"dome": "도매꾹·도매매", "abroad": "1688·알리익스프레스"}, value="dome", on_change=lambda event: draw(event.value)).props("unelevated no-caps toggle-color=primary").classes("flex-wrap bg-white")
        board = ui.column().classes("w-full gap-5")

        def draw(part):
            board.clear()
            with board:
                self._collect_dome() if part == "dome" else self._collect_abroad()

        draw(chosen.value)

    def _collect_dome(self) -> None:
        ui, ready = self.ui, collect.has_key()
        with ui.expansion("도매꾹 연결됨" if ready else "먼저 도매꾹의 무료 키를 넣어 주세요", icon="key", value=not ready).classes("w-full bg-white rounded-xl"):
            with ui.column().classes("w-full gap-2 p-3"):
                for line in ("1. 도매꾹에 가입하고 로그인합니다. 가입은 무료입니다.", "2. 아래 안내에서 Open API 키를 발급받습니다. 상품을 찾는 키는 무료입니다.", "3. 받은 키를 여기에 붙여 넣습니다."):
                    ui.label(line)
                ui.link("키 발급 안내 열기", collect.KEY_PAGE, new_tab=True)
                key = ui.input("Open API 키").props("type=password autocomplete=new-password").classes("w-full")
                ui.label("키는 이 컴퓨터의 Windows 자격 증명 관리자에만 저장합니다.").classes("ss-help")

                async def save():
                    if not (key.value or "").strip():
                        ui.notify("키를 붙여 넣어 주세요.", type="warning")
                        return
                    if await self._call(lambda: (collect.save_key(key.value.strip()), True)[1]):
                        ui.navigate.to("/collect")

                ui.button("저장", on_click=save, icon="save").props("color=primary unelevated").classes("self-start")
        with ui.card().classes(CARD):
            ui.label("상품 찾기").classes("ss-card-title")
            with ui.row().classes("w-full gap-3 items-end flex-wrap"):
                words = ui.input("무엇을 찾을까요?", placeholder="예: 접이식 바구니").classes("w-64")
                low = ui.number("공급가 (원부터)", min=0, step=1000, format="%d").classes("w-36")
                high = ui.number("공급가 (원까지)", min=0, step=1000, format="%d").classes("w-36")
                sort = ui.select(collect.SORTS, value="rd", label="순서").classes("w-44")
                good = ui.checkbox("우수 공급처만", value=True)
            box, state = ui.column().classes("w-full gap-3"), {"page": 1}

            async def find(page: int = 1):
                found = await self._call(lambda: collect.search(words.value or "", low=low.value, high=high.value, sort=sort.value, page=page, good_only=good.value))
                if not found:
                    return
                state["page"] = page
                box.clear()
                with box:
                    ui.label(f"{found['total']:,}개 가운데 {len(found['rows'])}개를 보여 드립니다. 넣을 것을 고르세요.").classes("font-semibold")
                    columns = [{"name": key, "label": label, "field": key, "align": "left", "sortable": True} for key, label in (("name", "상품"), ("price", "공급가"), ("ship", "배송비"))]
                    rows = [{"id": str(row["no"]), "name": row["name"], "price": won(row.get("price")), "ship": won(row.get("ship")) if row.get("ship") is not None else ""} for row in found["rows"]]
                    table = ui.table(columns=columns, rows=rows, row_key="id", selection="multiple", pagination=10).classes("w-full").props('flat wrap-cells no-data-label="찾은 상품이 없습니다" rows-per-page-label="한 번에 보기"')

                    async def take():
                        if not table.selected:
                            ui.notify("상품을 먼저 골라 주세요.", type="warning")
                            return
                        result = await self._call(collect.bring, [row["id"] for row in table.selected])
                        if result:
                            self._report(f"새 상품 {result['added']}개를 넣고 {result['updated']}개를 고쳤습니다.", result["problems"])

                    with ui.row().classes("gap-3"):
                        ui.button("고른 상품을 내 상품에 넣기", on_click=take, icon="add").props("color=primary unelevated")
                        ui.button("다음 상품 보기", on_click=lambda: find(state["page"] + 1)).props("outline")
                        ui.button("내 상품 보기", on_click=lambda: ui.navigate.to("/goods")).props("flat")

            ui.button("찾기", on_click=lambda: find(1), icon="search").props("color=primary unelevated").classes("self-start")

        async def again():
            result = await self._call(collect.refresh)
            if result:
                self._report(f"상품 {result['checked']}개를 다시 확인했습니다.", result["changes"])

        if any(goods["supplier"] == collect.SUPPLIER for goods in store.list_goods()):
            with ui.card().classes(CARD):
                ui.label("가져온 상품 다시 확인하기").classes("ss-card-title")
                ui.label("공급가가 오르거나 품절된 상품을 찾습니다. 하루에 한 번 누르세요.")
                ui.button("지금 확인", on_click=again, icon="refresh").props("outline").classes("self-start")

    def _collect_abroad(self) -> None:
        ui, state = self.ui, {"rows": []}
        with ui.card().classes(CARD):
            with ui.column().classes("w-full gap-1 bg-amber-50 rounded-xl p-4"):
                ui.label("사기 전에 꼭 볼 것").classes("font-bold")
                for line in collect.FOREIGN_CARE:
                    ui.label("• " + line)
            ui.label("1. 상품을 붙여 넣기").classes("ss-card-title")
            ui.label("1688과 알리익스프레스는 개인이 쓸 수 있는 공식 연결을 확인하지 못했습니다. 본 상품의 이름, 값, 주소를 한 줄에 하나씩 붙여 넣으세요.")
            currency = ui.select(collect.FOREIGN, value="CNY", label="어디 상품인가요?").classes("w-60")
            text = ui.textarea("이름 | 값 | 주소", placeholder="折叠收纳篮 | 12.5 | https://detail.1688.com/...").classes("w-full").props("autogrow outlined")

            async def read(event):
                data, name = await uploaded(event)
                show(await self._call(collect.read_foreign, data, name))

            async def paste():
                show(await self._call(collect.read_pasted, text.value or ""))

            with ui.row().classes("gap-3 items-center flex-wrap"):
                ui.button("읽기", on_click=paste, icon="playlist_add").props("color=primary unelevated")
                ui.upload(label="또는 엑셀 고르기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-64")
        box = ui.column().classes("w-full gap-5")

        def show(rows) -> None:
            if not rows:
                return
            state["rows"] = rows
            box.clear()
            with box:
                with ui.card().classes(CARD):
                    ui.label(f"2. 상품 {len(rows)}개를 한국어로 옮기기").classes("ss-card-title")
                    ui.label("아래 글을 ChatGPT, Claude, Gemini 같은 무료 AI에 붙여 넣고 답을 가져오세요.")
                    self._copy_box("AI에게 부탁할 글", collect.translate_request(rows))
                    answer = ui.textarea("AI가 준 답").classes("w-full").props("autogrow outlined")

                    def translate():
                        try:
                            state["rows"], count = collect.apply_translation(state["rows"], answer.value or "")
                        except ValueError as exc:
                            self._error(exc)
                            return
                        ui.notify(f"{count}개를 옮겼습니다.", type="positive")
                        table()

                    ui.button("한국어 이름 넣기", on_click=translate, icon="translate").props("color=primary unelevated").classes("self-start")
                with ui.card().classes(CARD):
                    ui.label("3. 한국까지 오는 값을 더해 저장하기").classes("ss-card-title")
                    fields = {}
                    with ui.row().classes("w-full gap-3 flex-wrap items-end"):
                        for key, label, value in (("rate", "환율 (1단위당 원)", None), ("local_ship", "현지 배송비 (한 개, 현지 돈)", 0), ("abroad_ship", "한국까지 배송비 (한 개, 원)", 3000), ("agent", "구매대행 수수료 %", 5), ("duty", "관세 %", 8), ("vat", "수입 부가세 %", 10)):
                            fields[key] = ui.number(label, value=value, min=0, on_change=lambda _: table()).classes("w-52")

                        async def rate():
                            value = await self._call(collect.exchange, currency.value)
                            if value:
                                fields["rate"].value = value
                                ui.notify(f"오늘 환율 {value:,.2f}원을 넣었습니다.", type="positive")

                        ui.button("오늘 환율", on_click=rate, icon="currency_exchange").props("outline")
                    place = ui.column().classes("w-full")

                    def sums():
                        return {key: float(item.value or 0) for key, item in fields.items()}

                    def table():
                        place.clear()
                        with place:
                            lines = []
                            for row in state["rows"]:
                                try:
                                    total = won(collect.landed(row["price"], **sums())["total"])
                                except (ValueError, TypeError):
                                    total = "환율을 넣어 주세요" if row["price"] else "값이 없습니다"
                                lines.append((row["ko"] or row["name"], f"{row['price'] or '?'}", total))
                            self._plain_table(("상품", "현지 값", "한국에 도착한 값"), lines)

                    async def keep():
                        result = await self._call(collect.keep_foreign, state["rows"], currency.value, sums())
                        if result:
                            self._report(f"새 상품 {result['added']}개를 넣고 {result['updated']}개를 고쳤습니다." + (f" {result['left_out']}개는 이름이나 값이 없어 뺐습니다." if result["left_out"] else ""), result["problems"])

                    table()
                    ui.button("내 상품에 저장", on_click=keep, icon="save").props("color=primary unelevated").classes("self-start")

    # ---- the long picture ----------------------------------------------------------------------------------------------

    def _picture_dialog(self, goods_id: int) -> None:
        ui, goods, photos = self.ui, store.get_goods(goods_id), []
        _dialog, card = self._window_dialog("상세페이지 그림 만들기", 900)
        with card:
            ui.label("글과 사진을 쇼핑몰에 바로 올릴 수 있는 세로 그림으로 만듭니다. ‘■ 제목’으로 시작하는 줄이 큰 제목이 됩니다.").classes("ss-help")
            text = ui.textarea("상세페이지 글", value=goods["description"]).classes("w-full").props("autogrow outlined input-style=max-height:260px")
            color = ui.select(picture.COLORS, value=next(iter(picture.COLORS)), label="색").classes("w-48")
            listed = ui.label("사진을 넣지 않아도 만들 수 있습니다. 직접 찍었거나 써도 된다고 허락받은 사진만 넣으세요.").classes("ss-help")

            async def add(event):
                data, _name = await uploaded(event)
                if len(photos) < 8:
                    photos.append(data)
                listed.set_text(f"사진 {len(photos)}장을 넣었습니다. (8장까지)")

            ui.upload(label="사진 고르기", on_upload=add, auto_upload=True, multiple=True).props('accept=".png,.jpg,.jpeg,.webp" flat bordered').classes("w-72")
            box = ui.column().classes("w-full gap-3")

            async def make():
                if any(row.level == STOP for row in promo.text_findings(text.value or "", goods)):
                    ui.notify("쓸 수 없는 말이 있습니다. 작업 도구의 [문구 검사]에서 확인해 주세요.", type="warning")
                    return
                if "[" in (text.value or ""):
                    ui.notify("[ ] 안을 먼저 채워 주세요. 빈칸이 그림에 그대로 나옵니다.", type="warning")
                    return
                data = await self._call(lambda: picture.page(goods, color=color.value, photos=photos, text=text.value or "", phone=self.trade.licences().get("phone", "")))
                folder = await self._call(picture.save_page, goods, data) if data else None
                if folder:
                    box.clear()
                    with box:
                        ui.label(f"그림 {len(list(folder.glob('*.jpg'))) - 1}장으로 나누어 저장했습니다.").classes("font-bold")
                        ui.button("그림 폴더 열기", on_click=lambda: self._open_folder(str(folder)), icon="folder_open").props("outline").classes("self-start")
                        with ui.element("div").classes("w-full overflow-auto border rounded-xl").style("max-height:520px"):
                            ui.element("img").props(f'src="{_inline(data, "jpeg")}" alt="만든 상세페이지"').style("width:100%;max-width:430px;display:block;margin:auto")

            ui.button("그림 만들기", on_click=make, icon="image").props("color=primary unelevated").classes("self-start")

    # ---- Qoo10 and Shopee ---------------------------------------------------------------------------------------------------

    def _japan_card(self) -> None:
        ui, settings, fields = self.ui, abroad.japan_settings(), {}
        with ui.card().classes(CARD):
            ui.label("큐텐은 엑셀로 올립니다").classes("ss-card-title")
            ui.label("QSM에서 대량등록 양식을 받아 아래 상품표의 내용을 옮겨 붙이세요. 주문은 QSM에서 받은 주문 파일을 넣으면 됩니다.")
            with ui.row().classes("w-full gap-3 items-end flex-wrap"):
                for key, label in (("rate", "환율 (1엔당 원)"), ("shipping", "일본 배송비 (원)"), ("commission", "판매 수수료 %"), ("payment", "결제 수수료 %"), ("other", "그 밖의 비용 %")):
                    fields[key] = ui.number(label, value=settings[key] or None, min=0).classes("w-44")

            async def rate():
                value = await self._call(abroad.fetch_yen)
                if value:
                    fields["rate"].value = value
                    ui.notify(f"1엔에 {value:,.2f}원을 넣었습니다. [저장]을 누르면 가격에 쓰입니다.", type="positive")

            async def save():
                if await self._call(abroad.save_japan, {key: item.value for key, item in fields.items()}):
                    ui.notify("저장했습니다.", type="positive")
                    self._goods_changed()

            with ui.row().classes("gap-3 items-center flex-wrap"):
                ui.button("저장", on_click=save, icon="save").props("color=primary unelevated")
                ui.button("오늘 환율 가져오기", on_click=rate, icon="currency_exchange").props("outline")
                ui.link("큐텐 공식 수수료 표", abroad.FEE_PAGE, new_tab=True)
            ui.label("수수료 10%는 패션과 화장품에 많이 쓰이는 시작 값입니다. 상품 분류의 요율을 확인해 고치세요.").classes("ss-help")
            ui.label(abroad.EVENTS).classes("bg-blue-50 rounded-xl p-4 w-full")

    def _japan_buttons(self, table) -> None:
        ui = self.ui

        async def export():
            rows = self._chosen(table)
            if not rows:
                return
            result = await self._call(abroad.japan_table, [row["id"] for row in rows])
            if result:
                if result["file"]:
                    ui.download(result["file"])
                self._report(f"상품 {result['count']}개의 표를 만들었습니다.", result["skipped"])

        def japanese():
            rows = self._chosen(table)
            if not rows:
                return
            _dialog, card = self._window_dialog("일본어 이름과 설명 만들기", 760)
            with card:
                ui.label("무료 AI에 붙여 넣고, 받은 이름을 아래에 적으세요. 번역이 맞는지 다른 AI나 일본어를 아는 분에게 한 번 더 물어보세요.")
                goods = store.get_goods(rows[0]["id"])
                self._copy_box("AI에게 부탁할 글", abroad.japanese_request(goods))
                name = ui.input("일본어 상품 이름", value=goods["extra"].get("name_ja") or "").classes("w-full")

                async def save():
                    if await self._call(store.save_goods, {"extra": {"name_ja": name.value or ""}}, goods["goods_id"]):
                        _dialog.close()
                        self._goods_changed()

                ui.button("이름 저장", on_click=save, icon="save").props("color=primary unelevated").classes("self-start")

        ui.button("큐텐 상품표 받기", on_click=export, icon="download").props("color=primary unelevated")
        ui.button("일본어 이름 만들기", on_click=japanese, icon="translate").props("outline")

    def _boost_card(self) -> None:
        ui = self.ui
        with ui.card().classes(CARD):
            ui.label("상품 끌어올리기 순서표").classes("ss-card-title")
            ui.label("쇼피는 상품을 네 시간마다 다섯 개까지 무료로 위로 올릴 수 있다고 안내합니다. 어떤 상품 차례인지 알려 드리니 셀러센터에서 누르세요.")
            place = ui.select({code: row[0] for code, row in shopee.COUNTRIES.items()}, value="SG", label="나라", on_change=lambda _: draw()).classes("w-48")
            box = ui.column().classes("w-full gap-2")

            def draw():
                plan = abroad.boost_plan(place.value)
                box.clear()
                with box:
                    if not plan["goods"]:
                        ui.label("재고가 있고 영어 이름을 적은 상품이 생기면 순서를 정해 드립니다.").classes("font-semibold")
                        return
                    ui.label("지금 올릴 상품" if plan["ready"] else f"{plan['ready_at']:%H시 %M분}에 다음 차례입니다").classes("text-lg font-bold")
                    for number, goods in enumerate(plan["goods"], 1):
                        ui.label(f"{number}. {goods['extra'].get('name_en') or goods['name']}")

                    async def done():
                        if await self._call(abroad.boosted, place.value, [goods["goods_id"] for goods in plan["goods"]]):
                            ui.notify("적었습니다. 네 시간 뒤에 다음 상품을 알려 드립니다.", type="positive")
                            draw()

                    if plan["ready"]:
                        ui.button("셀러센터에서 눌렀어요", on_click=done, icon="done").props("color=primary unelevated").classes("self-start")

            draw()
            with ui.row().classes("items-center gap-2"):
                ui.link("네 시간에 다섯 개라는 안내", abroad.BOOST_SOURCE, new_tab=True).classes("ss-help")

    # ---- brand and Printful ----------------------------------------------------------------------------------------------------

    def identity(self) -> None:
        ui = self.ui
        self._steady()
        chosen = ui.toggle({"logo": "이름과 로고", "print": "내 디자인 상품 (Printful)"}, value="logo", on_change=lambda event: draw(event.value)).props("unelevated no-caps toggle-color=primary").classes("flex-wrap bg-white")
        board = ui.column().classes("w-full gap-5")

        def draw(part):
            board.clear()
            with board:
                self._identity_logo() if part == "logo" else self._identity_print()

        draw(chosen.value)

    def _identity_shops(self) -> dict:
        from .easy import is_reference
        from .v2_service import list_stores
        return {row["store_id"]: self._shop_label(row) for row in list_stores() if not is_reference(row)}

    def _identity_logo(self) -> None:
        ui, kept, shops = self.ui, self.trade.settings("brand"), self._identity_shops()
        with ui.card().classes(CARD):
            ui.label("이름, 한 줄 소개, 로고").classes("ss-card-title")
            fields = {}
            start = kept.get("name") or (design_service.load(next(iter(shops)))["design"]["name"] if shops else "")
            with ui.element("div").classes("w-full grid grid-cols-1 sm:grid-cols-2 gap-3"):
                for key, label, sample in (("name", "샵 이름 (영어)", "Tidy Nest"), ("things", "파는 것 (영어)", "small kitchen storage"), ("buyer", "살 사람 (영어)", "people in small apartments"), ("promise", "꼭 지킬 약속 (영어)", "every item is measured before we list it")):
                    fields[key] = ui.input(label, value=start if key == "name" else kept.get(key, ""), placeholder=sample)
            with ui.row().classes("gap-4 items-end flex-wrap"):
                style = ui.select(picture.LOGO_STYLES, value=kept.get("style") or "badge", label="로고 모양").classes("w-56")
                color = ui.color_input("색", value=kept.get("color") or "#1f4e79").classes("w-40")
            box = ui.column().classes("w-full gap-4")

            def values():
                return {key: (item.value or "").strip() for key, item in fields.items()}

            async def make():
                given = values()
                logo = await self._call(picture.logo_png, given["name"], style.value, color.value)
                icon = await self._call(picture.icon_png, given["name"], color.value) if logo else None
                if not icon:
                    return
                self.trade.save_settings("brand", {**given, "style": style.value, "color": color.value})
                box.clear()
                with box:
                    with ui.row().classes("w-full gap-6 items-center bg-white border rounded-xl p-6 flex-wrap"):
                        ui.element("img").props(f'src="{_inline(logo)}" alt="만든 로고"').style("height:84px;max-width:100%;object-fit:contain")
                        ui.element("img").props(f'src="{_inline(icon)}" alt="만든 아이콘"').style("height:72px")
                    with ui.row().classes("gap-3 flex-wrap items-end"):
                        ui.button("로고 받기", on_click=lambda: ui.download(logo, "logo.png"), icon="download").props("outline")
                        ui.button("아이콘 받기", on_click=lambda: ui.download(icon, "icon.png"), icon="download").props("outline")
                        ui.button("인쇄용 파일 받기 (SVG)", on_click=lambda: ui.download(picture.logo_svg(given["name"], style.value, color.value).encode(), "logo.svg"), icon="download").props("outline")
                    if shops:
                        with ui.row().classes("gap-3 items-end flex-wrap"):
                            target = ui.select(shops, value=next(iter(shops)), label="넣을 샵").classes("w-72")

                            async def put():
                                if await self._call(design_service.save_picture, target.value, "logo", logo, "logo.png"):
                                    ui.notify("샵 디자인에 로고를 넣었습니다.", type="positive")

                            ui.button("샵 디자인에 넣기", on_click=put, icon="palette").props("color=primary unelevated")
                    if given["things"]:
                        self._copy_box("한 줄 소개 (하나만 고르세요)", "\n".join(promo.brand_lines(given["name"], given["things"], given["buyer"], given["promise"])))

            ui.button("로고와 소개 만들기", on_click=make, icon="auto_awesome").props("color=primary unelevated").classes("self-start")
        with ui.card().classes(CARD):
            ui.label("이름을 정하기 전에 상표 확인하기").classes("ss-card-title")
            ui.label("같은 분야에 이미 등록된 이름이면 나중에 샵 이름을 모두 바꿔야 할 수 있습니다.")
            for name, address in promo.NAME_CHECKS:
                ui.link(name, address, new_tab=True)
            with ui.expansion("무료 AI에게 이름과 로고 그림 부탁하기", icon="auto_awesome").classes("w-full"):
                place = ui.column().classes("w-full")

                def ask():
                    place.clear()
                    with place:
                        self._copy_box("AI에게 부탁할 글", promo.brand_request(**values()))

                ui.button("부탁할 글 만들기", on_click=ask).props("outline")

    def _identity_print(self) -> None:
        ui, kept = self.ui, self.trade.settings("brand")
        with ui.card().classes(CARD):
            ui.label("무엇을 만들면 얼마가 남을까요?").classes("ss-card-title")
            ui.label("Printful은 주문이 오면 내 디자인을 인쇄해 손님에게 보내 줍니다. 상품을 미리 사 두지 않습니다. 공개된 상품 목록에서 원가를 읽어 계산합니다.")
            with ui.row().classes("w-full gap-3 items-end flex-wrap"):
                group = ui.select(printful.GROUPS, value="Mug", label="종류").classes("w-44")
                words = ui.input("더 찾을 말 (영어)", placeholder="black").classes("w-44")
            box = ui.column().classes("w-full gap-3")

            async def find():
                rows = await self._call(printful.catalog)
                if rows is None:
                    return
                rows = printful.choose(rows, group.value, words.value or "")
                box.clear()
                with box:
                    if not rows:
                        ui.label("찾지 못했습니다. 말을 지우고 다시 찾아보세요.")
                        return
                    item = ui.select({row["id"]: row["name"] for row in rows}, value=rows[0]["id"], label=f"상품 {len(rows)}개", with_input=True).classes("w-full")
                    fields = {}
                    with ui.row().classes("w-full gap-3 flex-wrap"):
                        for key, label, value in (("price", "판매가 ($)", printful.START["price"]), ("ship", "내가 내는 배송비 ($)", printful.START["ship"]), ("ads", "한 개 팔 때 광고비 ($)", 0), ("ship_income", "손님이 내는 배송비 ($)", 0)):
                            fields[key] = ui.number(label, value=value, min=0, step=0.5).classes("w-48")
                    result = ui.column().classes("w-full gap-3")

                    async def count():
                        data = await self._call(printful.product, item.value)
                        if not data:
                            return
                        try:
                            left = printful.left(data, *(float(fields[key].value or 0) for key in ("price", "ship")), ads=float(fields["ads"].value or 0), ship_income=float(fields["ship_income"].value or 0))
                        except ValueError as exc:
                            self._error(exc)
                            return
                        show = lambda value: f"-${-value:,.2f}" if value < 0 else f"${value:,.2f}"
                        result.clear()
                        with result:
                            self._figures((("상품 원가", f"${data['low']:.2f}", f"큰 크기는 ${data['high']:.2f}"), ("한 개 남는 돈", show(left["best"]), "가장 싼 크기"), ("비싼 크기는", show(left["worst"]), "이 값도 0보다 커야 합니다"),
                                           ("추천 판매가", f"${left['need']:.2f}" if left["need"] else "없음", "비싼 크기도 25% 남음")))
                            ui.label(f"색 {data['colors']}가지, 크기 {len(data['sizes'])}가지" + (f". 지금 {data['short']}가지는 품절입니다." if data["short"] else "") + " 배송비는 나라와 수량에 따라 다르니 Printful 화면에서 확인하세요.").classes("ss-help")

                    ui.button("남는 돈 보기", on_click=count, icon="calculate").props("color=primary unelevated").classes("self-start")

            ui.button("상품 찾기", on_click=find, icon="search").props("color=primary unelevated").classes("self-start")
        with ui.card().classes(CARD):
            ui.label("디자인 아이디어 만들기").classes("ss-card-title")
            with ui.row().classes("w-full gap-3 flex-wrap"):
                niche = ui.input("분야", placeholder="예: 캠핑하는 강아지 가족").classes("w-72")
                buyer = ui.input("살 사람", placeholder="예: 강아지를 키우는 30대").classes("w-72")
            place = ui.column().classes("w-full")

            def ask():
                try:
                    text = printful.design_request(niche.value or "", buyer.value or "", printful.GROUPS[group.value], kept.get("name", ""))
                except ValueError as exc:
                    self._error(exc)
                    return
                place.clear()
                with place:
                    self._copy_box("AI에게 부탁할 글", text)

            ui.button("부탁할 글 만들기", on_click=ask, icon="auto_awesome").props("outline").classes("self-start")
        with ui.card().classes(CARD):
            ui.label("쇼피파이 샵에 올리는 순서").classes("ss-card-title")
            for number, line in enumerate(printful.STEPS, 1):
                ui.label(f"{number}. {line}")
            ui.link("Printful의 쇼피파이 연결 안내", printful.APP_PAGE, new_tab=True)
            ui.label("이 상품은 스파크센터를 거치지 않습니다. Printful이 직접 샵에 올립니다.").classes("ss-help")
