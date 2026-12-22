"""샵 디자인: pick a field, see the finished shop, change words and send it to Shopify."""
from __future__ import annotations

from asyncio import to_thread
from urllib.parse import quote

from ..design_presets import PRESETS
from ..niche_templates import NICHES, available_angles, create_shop
from ..shop_design import cli, preview, service
from ..shop_design.content import LAYOUTS
from ..shopify_collections import get_connection
from .v2_service import change_store_profile, get_app_setting, list_stores, set_app_settings

PREVIEW = "/design/preview"
SOURCES = (("쇼피파이 공식: 테마 올리는 방법", "https://help.shopify.com/en/manual/online-store/themes/adding-themes"),
           ("쇼피파이 공식: 문 열기 전 점검표", "https://www.shopify.com/blog/shopify-store-launch-checklist"),
           ("Baymard: 쇼핑몰 화면 연구", "https://baymard.com/learn/ecommerce-ux-best-practices"),
           ("Baymard: 상품 화면 연구", "https://baymard.com/blog/current-state-ecommerce-product-page-ux"),
           ("크몽: 쇼피파이 샵 제작 상품 구성", "https://kmong.com/gig/867995"))


def register_preview(app) -> None:
    """The picture frame of the design screen; served only on this computer."""
    from fastapi.responses import HTMLResponse

    @app.get(PREVIEW + "/{store_id}/{screen}")
    def draw(store_id: str, screen: str):
        try:
            return HTMLResponse(service.show(store_id, screen), headers={"Cache-Control": "no-store"})
        except (KeyError, ValueError, LookupError):
            return HTMLResponse("<p>이 샵을 찾지 못했습니다.</p>", status_code=404)


class DesignScreens:
    def design(self) -> None:
        ui = self.ui
        self._steady()
        from .easy import is_reference
        stores = [store for store in list_stores() if not is_reference(store)]
        if not stores:
            self._title("샵 디자인", "무엇을 팔지만 고르면 샵 모양, 소개 글, 필요한 페이지까지 한 번에 만들어 드립니다.")
            self._new_shop_card(True)
            return
        labels = {store["store_id"]: self._shop_label(store) for store in stores}
        chosen = get_app_setting("design_store", "")
        chosen = chosen if chosen in labels else stores[-1]["store_id"]
        with ui.row().classes("w-full items-center gap-3 flex-wrap"):
            def pick(event):
                set_app_settings({"design_store": event.value})
                ui.navigate.to("/design")

            ui.select(labels, value=chosen, label="꾸밀 샵", on_change=pick).classes("w-80 max-w-full bg-white").props("outlined")
            ui.button("새 샵 만들기", on_click=self._new_shop_dialog, icon="add_business").props("outline").classes("bg-white")
        self._studio(chosen)
        self._send_card(chosen)

    # ---- a new shop ----------------------------------------------------------------------------------

    def _new_shop_dialog(self) -> None:
        dialog, card = self._window_dialog("새 샵 만들기", 760)
        with card:
            self._new_shop_card(False)
            self.ui.button("닫기", on_click=dialog.close).props("flat").classes("self-end")

    def _new_shop_card(self, first: bool) -> None:
        ui = self.ui
        free: dict[str, list[int]] = {}
        for niche, angle in available_angles():
            free.setdefault(niche, []).append(angle)
        if not free:
            ui.label("준비된 분야로 모두 만들었습니다.")
            return
        start = "kitchen" if "kitchen" in free else next(iter(free))
        with ui.card().classes("w-full p-6 gap-4"):
            ui.label("무엇을 팔까요?").classes("ss-card-title")
            niche = ui.select({key: NICHES[key][0] for key in free}, value=start, label="분야").classes("w-full")
            angle = ui.radio({}, value=None).props("inline").classes("w-full")
            words = ui.label("").classes("ss-help")
            name = ui.input("샵 이름 (영어)").classes("w-full")

            def show_angles():
                rows = {number: NICHES[niche.value][4][number][1] for number in free[niche.value]}
                angle.set_options(rows, value=next(iter(rows)))
                show_words()

            def show_words():
                if angle.value is None:
                    return
                title, _label, keywords = NICHES[niche.value][4][angle.value]
                words.set_text("이런 상품을 모읍니다: " + ", ".join(keywords.split("|")))
                name.set_value(title)

            niche.on_value_change(show_angles)
            angle.on_value_change(show_words)
            show_angles()
            ui.label("이름은 예시입니다. 쓰기 전에 같은 이름의 상표나 가게가 있는지 검색해 보세요.").classes("ss-help")

            async def create():
                made = await self._call(create_shop, niche.value, angle.value, name=name.value or "")
                if made:
                    set_app_settings({"design_store": made["store_id"]})
                    ui.navigate.to("/design")

            ui.button("내 샵 디자인 만들기", on_click=create, icon="auto_awesome").props("color=primary unelevated size=lg")
            if first:
                ui.label("쇼피파이에 가입하지 않아도 됩니다. 먼저 만들어 보고 마음에 들면 그때 연결하세요.").classes("ss-help")

    # ---- looking and changing -----------------------------------------------------------------------------

    def _studio(self, store_id: str) -> None:
        ui, state = self.ui, service.load(store_id)
        design, view = state["design"], {"screen": "index", "phone": False}
        with ui.element("div").classes("design-studio"):
            panel = ui.column().classes("design-panel gap-4")
            with ui.column().classes("gap-3 min-w-0"):
                with ui.row().classes("w-full items-center justify-between gap-2"):
                    ui.toggle(preview.SCREENS, value="index", on_change=lambda event: look(screen=event.value)).props(
                        "unelevated no-caps toggle-color=primary").classes("flex-wrap bg-white")
                    ui.toggle({False: "PC", True: "휴대폰"}, value=False, on_change=lambda event: look(phone=event.value)).props(
                        "unelevated no-caps toggle-color=primary").classes("bg-white")
                holder = ui.element("div").classes("design-window")
                with holder:
                    frame = ui.element("iframe").props('title="내 샵 미리보기"')
                note = "모은 상품이 들어간 모습입니다." if service.goods(store_id, 1) else "상품은 아직 예시입니다. 아마존 상품을 모으면 그 상품으로 바뀝니다."
                ui.label("쇼피파이에 올릴 진짜 디자인 파일을 그대로 그린 화면입니다. 눌러 볼 수 있습니다. " + note).classes("ss-help")

        def look(**change):
            view.update(change)
            view["turn"] = view.get("turn", 0) + 1
            frame.props(f'src="{PREVIEW}/{quote(store_id)}/{view["screen"]}?{view["turn"]}"')
            holder.classes(add="phone") if view["phone"] else holder.classes(remove="phone")

        async def keep(values: dict, said: str = "") -> bool:
            saved = await self._call(service.save, store_id, values)
            if saved is None:
                return False
            look()
            if said:
                ui.notify(said, type="positive")
            return True

        look()
        with panel:
            self._look_part(store_id, design, keep)
            self._words_part(store_id, design, keep)
            self._category_part(design, keep)
            self._promise_part(design, keep)
            self._picture_part(store_id, state, look)

            async def again():
                async def go():
                    await self._call(service.reset, store_id)
                    ui.navigate.to("/design")
                self._ask("처음 디자인으로 되돌릴까요?", ["바꾼 글, 색, 배송 약속이 처음 값으로 돌아갑니다.", "넣은 사진과 쇼피파이에 이미 보낸 디자인은 그대로입니다."], "되돌리기", go)

            ui.button("처음 디자인으로", on_click=again, icon="restart_alt").props("flat")

    def _part(self, title: str, icon: str, opened: bool = False):
        return self.ui.expansion(title, icon=icon, value=opened).props("group=design").classes("w-full bg-white rounded-xl")

    def _look_part(self, store_id: str, design: dict, keep) -> None:
        ui = self.ui
        with self._part("1. 분위기 고르기", "palette", True):
            cards = {}

            async def choose(key):
                if await keep({"preset": key, "colors": PRESETS[key]["colors"], "layout": service.content.LOOKS[key][3]}):
                    await self._call(change_store_profile, store_id, design_preset=key)
                    mark(key)
                    layout.set_value(service.content.LOOKS[key][3])

            def mark(key):
                for name, card in cards.items():
                    card.props(f'aria-pressed={"true" if name == key else "false"}')

            with ui.element("div").classes("grid grid-cols-2 gap-2 w-full"):
                for key, row in PRESETS.items():
                    colors = row["colors"]
                    with ui.element("button").classes("design-look").props("type=button").on("click", lambda _, key=key: choose(key)) as card:
                        with ui.element("span").classes("design-swatch").style(f"background:{colors['secondary']}"):
                            ui.element("i").style(f"background:{colors['primary']}")
                            ui.element("i").style(f"background:{colors['accent']}")
                        ui.label(row["label"]).classes("font-semibold")
                    cards[key] = card
            mark(design["preset"])
            layout = ui.select(LAYOUTS, value=design["layout"], label="첫 화면 모양", on_change=lambda event: keep({"layout": event.value})).classes("w-full pt-3")
            with ui.column().classes("w-full gap-0 pt-2"):
                for key, label in (("accent", "단추 색"), ("primary", "글자 색"), ("secondary", "바탕 색")):
                    ui.color_input(label, value=design["colors"][key], on_change=lambda event, key=key: self._color(store_id, key, event.value, keep)).props("dense").classes("w-full")
            ui.label("글자가 잘 안 보이는 색을 고르면 읽기 쉬운 색으로 자동으로 바꿉니다.").classes("ss-help")

    async def _color(self, store_id: str, key: str, value: str, keep) -> None:
        if value and len(value) == 7:
            now = service.load(store_id)["design"]["colors"]
            if now[key] != value.upper():
                await keep({"colors": {**now, key: value}})

    def _words_part(self, store_id: str, design: dict, keep) -> None:
        ui = self.ui
        with self._part("2. 이름과 글", "edit_note"):
            ui.label("손님이 미국 사람이라 영어로 적습니다. 그대로 두어도 됩니다.").classes("ss-help")
            fields = {key: (ui.textarea if key in {"hero_text", "story"} else ui.input)(label, value=design[key]).props("autogrow" if key in {"hero_text", "story"} else "").classes("w-full")
                      for key, label in (("name", "샵 이름"), ("hero_title", "첫 화면 큰 글"), ("hero_text", "첫 화면 설명"), ("hero_button", "단추 글"),
                                         ("story_title", "소개 제목"), ("story", "소개 글"))}

            async def save():
                values = {key: field.value for key, field in fields.items()}
                if await keep(values, "저장했습니다."):
                    if values["name"] and values["name"] != design["name"]:
                        await self._call(change_store_profile, store_id, store_name=values["name"])

            ui.button("저장하고 보기", on_click=save, icon="save").props("color=primary unelevated")

    def _category_part(self, design: dict, keep) -> None:
        ui = self.ui
        with self._part("3. 상품 분류", "category"):
            ui.label("상품 이름에 ‘찾을 말’이 들어 있으면 그 분류에 자동으로 들어갑니다.").classes("ss-help")
            rows = []
            for row in [*design["categories"], {"title": "", "phrase": ""}][:8]:
                with ui.row().classes("w-full gap-2 no-wrap"):
                    rows.append((ui.input("메뉴 이름", value=row["title"]).classes("w-1/2"), ui.input("찾을 말", value=row["phrase"]).classes("w-1/2")))

            async def save():
                await keep({"categories": [{"title": title.value, "phrase": phrase.value} for title, phrase in rows if (title.value or "").strip()]}, "저장했습니다.")

            ui.button("저장하고 보기", on_click=save, icon="save").props("color=primary unelevated")

    def _promise_part(self, design: dict, keep) -> None:
        ui = self.ui
        with self._part("4. 배송과 반품 약속", "local_shipping"):
            ui.label("여기 적은 숫자가 상품 화면, 자주 묻는 질문, 배송 안내에 똑같이 들어갑니다. 지킬 수 있는 숫자만 적으세요.").classes("ss-help")
            fields = {
                "free_over": ui.number("무료배송 기준 ($, 0이면 모두 무료)", value=design["free_over"], min=0, format="%d"),
                "handling": ui.input("보내는 데 걸리는 날 (영업일)", value=design["handling"]),
                "delivery": ui.input("그 뒤 도착까지 걸리는 날 (영업일)", value=design["delivery"]),
                "returns": ui.number("반품 받는 날 수 (0이면 파손만)", value=design["returns"], min=0, format="%d"),
                "return_payer": ui.select({"customer": "손님이 냅니다", "shop": "내가 냅니다"}, value=design["return_payer"], label="반품 배송비"),
                "email": ui.input("손님이 볼 문의 이메일", value=design["email"]),
                "business": ui.input("사업자 이름 (영어, 있으면)", value=design["business"]),
                "address": ui.input("사업자 주소 (영어, 있으면)", value=design["address"])}
            for field in fields.values():
                field.classes("w-full")

            async def save():
                await keep({key: field.value for key, field in fields.items()}, "저장했습니다.")

            ui.button("저장하고 보기", on_click=save, icon="save").props("color=primary unelevated")
            ui.label("미국에서는 약속한 날까지 보내지 못하면 손님에게 알리고 환불을 고를 수 있게 해야 합니다. 도착일은 넉넉하게 적으세요.").classes("ss-help")

    def _picture_part(self, store_id: str, state: dict, look) -> None:
        ui = self.ui
        with self._part("5. 로고와 큰 사진 (없어도 됩니다)", "image"):
            for kind, label, text in (("logo", "로고", "바탕이 투명한 PNG가 좋습니다. 없으면 샵 이름을 글자로 보여 줍니다."),
                                      ("hero", "첫 화면 큰 사진", "가로로 긴 사진이 좋습니다. 내가 찍었거나 써도 되는 사진만 넣으세요.")):
                with ui.column().classes("w-full gap-1 pb-3"):
                    ui.label(label).classes("font-semibold")
                    ui.label(text).classes("ss-help")

                    async def read(event, kind=kind):
                        from .trade import uploaded
                        data, name = await uploaded(event)
                        if await self._call(service.save_picture, store_id, kind, data, name):
                            ui.notify("넣었습니다.", type="positive")
                            look()

                    async def drop(_=None, kind=kind):
                        await self._call(service.drop_picture, store_id, kind)
                        look()

                    ui.upload(label="사진 고르기", on_upload=read, auto_upload=True, max_file_size=service.MAX_PICTURE).props('accept=".png,.jpg,.jpeg,.webp" flat bordered').classes("w-full")
                    ui.button("빼기", on_click=drop).props("flat dense").classes("self-start")

    # ---- to the real shop -----------------------------------------------------------------------------------

    def _send_card(self, store_id: str) -> None:
        ui = self.ui
        with ui.card().classes("w-full p-6 gap-4"):
            ui.label("이 디자인을 진짜 쇼피파이 샵에 넣기").classes("ss-card-title")
            ways = ui.toggle({"login": "로그인해서 보내기 (쉬움)", "zip": "파일로 직접 올리기"}, value="login" if cli.installed() else "zip").props(
                "unelevated no-caps toggle-color=primary").classes("flex-wrap")
            with ui.column().classes("w-full gap-3").bind_visibility_from(ways, "value", value="login"):
                self._login_way(store_id)
            with ui.column().classes("w-full gap-2").bind_visibility_from(ways, "value", value="zip"):
                self._zip_way(store_id)
            with ui.expansion("쇼피파이에서 직접 해야 하는 것", icon="checklist").classes("w-full"):
                for line in ("요금제 고르기: 디자인을 넣고 손님에게 보이려면 Basic 이상이 필요합니다. 금액은 쇼피파이 화면에서 확인하세요.",
                             "돈 받기: [설정 > 결제]에서 돈을 받을 방법을 등록합니다. 나라마다 쓸 수 있는 방법이 다릅니다.",
                             "배송비: [설정 > 배송 및 배달]에 위에서 약속한 무료배송 기준과 똑같이 넣습니다. 다르면 손님이 결제할 때 놀랍니다.",
                             "정책: [설정 > 정책]에서 개인정보, 환불, 배송, 이용약관을 자동 문서로 만들고 내 상황에 맞게 고칩니다. 만들면 디자인 아래쪽에 자동으로 나옵니다.",
                             "시험 주문: 결제 시험 모드로 직접 한 번 사 보고, 메일이 오는지와 환불이 되는지 확인합니다.",
                             "비밀번호 풀기: [온라인 스토어 > 기본 설정]에서 비밀번호를 풀어야 손님이 들어올 수 있습니다."):
                    ui.label("• " + line)
            with ui.expansion("무엇을 보고 만들었나요?", icon="school").classes("w-full"):
                ui.label("아래 자료에서 순서와 기준만 참고하고, 디자인 파일은 처음부터 새로 썼습니다.").classes("ss-help")
                for name, link in SOURCES:
                    ui.link(name, link, new_tab=True)
        with ui.element("section").classes("hub-next"):
            with ui.column().classes("gap-1 grow").style("flex-basis:320px"):
                ui.label("다음 할 일").classes("hub-next-help")
                ui.label("이 샵에 넣을 아마존 상품을 모으세요").classes("hub-next-title")
                ui.label("쇼피파이에 아직 보내지 않았어도 먼저 모을 수 있습니다.").classes("hub-next-help")
            ui.button("아마존 소싱으로", color=None, on_click=lambda: ui.navigate.to("/mall/shopify")).props("unelevated no-caps")

    def _login_way(self, store_id: str) -> None:
        ui, saved = self.ui, get_connection(store_id) or {}
        ui.label("1. 샵 주소").classes("font-bold")
        ui.label("쇼피파이 관리자 화면을 열고 인터넷 주소를 그대로 붙여 넣으세요. 아직 샵이 없으면 먼저 만드세요.").classes("ss-help")
        with ui.row().classes("w-full items-end gap-3"):
            address = ui.input("샵 주소", placeholder="https://admin.shopify.com/store/내-샵", value=saved.get("shop_domain") or "").classes("grow")
            ui.link("쇼피파이 무료 체험으로 샵 만들기", "https://www.shopify.com/free-trial", new_tab=True)
        known = ui.row().classes("gap-2 items-center")

        async def suggest():
            found = await to_thread(self._quiet_sessions)
            if found and not known.is_deleted:
                with known:
                    ui.label("이 컴퓨터에서 연결했던 샵:").classes("ss-help")
                    for domain in found[:4]:
                        ui.button(domain, on_click=lambda _, domain=domain: address.set_value(domain)).props("flat dense no-caps")

        ui.timer(0.2, suggest, once=True)
        ui.label("2. 로그인").classes("font-bold")
        ui.label("창이 하나 열리고 쇼피파이가 직접 로그인을 물어봅니다. 비밀번호는 이 프로그램이 볼 수 없습니다. 하루쯤 지나면 다시 물어볼 수 있습니다.").classes("ss-help")
        state = ui.label("").classes("font-semibold")

        async def login():
            try:
                domain = cli.shop_domain(address.value)
                await to_thread(cli.open_login, domain)
            except (ValueError, RuntimeError, OSError) as exc:
                self._error(exc)
                return
            address.set_value(domain)
            state.set_text("열린 창의 안내대로 끝낸 뒤 [연결 확인]을 눌러 주세요.")

        async def check() -> bool:
            state.set_text("확인하는 중입니다.")
            alive = await self._call(service.connect_shop, store_id, address.value or "")
            state.set_text("연결됐습니다. 이제 보낼 수 있습니다." if alive else "아직 로그인이 끝나지 않았습니다. [쇼피파이 로그인]부터 해 주세요.")
            return bool(alive)

        with ui.row().classes("gap-3"):
            ui.button("쇼피파이 로그인", on_click=login, icon="login").props("outline")
            ui.button("연결 확인", on_click=check, icon="link").props("outline")
        ui.label("3. 보내기").classes("font-bold")
        ui.label("손님에게 안 보이는 새 디자인으로 올리고, 소개, 문의, 자주 묻는 질문, 배송, 반품 페이지와 상품 분류를 만듭니다. 지금 쓰는 디자인과 이미 있는 페이지는 건드리지 않습니다.").classes("ss-help")
        box = ui.column().classes("w-full gap-2")

        def result():
            made = service.load(store_id)["theme"]
            box.clear()
            if not made.get("id"):
                return
            with box, ui.column().classes("w-full gap-2 bg-green-50 rounded-xl p-4"):
                ui.label("디자인이 샵에 있습니다" + (" (손님에게 보이는 중)" if made.get("live_at") else " (아직 손님에게는 안 보입니다)")).classes("font-bold")
                with ui.row().classes("gap-4 items-center"):
                    ui.link("샵에서 미리 보기", made["preview"], new_tab=True)
                    ui.link("쇼피파이에서 더 고치기", made["editor"], new_tab=True)
                    if not made.get("live_at"):
                        ui.button("손님에게 보이게 하기", on_click=open_doors, icon="storefront").props("color=primary unelevated")

        def open_doors():
            async def go():
                note = ui.notification("바꾸는 중입니다.", spinner=True, timeout=None)
                await self._call(service.publish, store_id)
                note.dismiss()
                result()
            self._ask("이 디자인을 손님에게 보이게 할까요?", ["지금 샵에 걸린 디자인이 이 디자인으로 바뀝니다. 예전 디자인은 쇼피파이의 테마 목록에 남아 있어 되돌릴 수 있습니다."], "보이게 하기", go)

        async def send():
            if not await check():
                return

            async def go():
                said = {"text": "보내는 중입니다."}
                note = ui.notification(said["text"], spinner=True, timeout=None)
                watch = ui.timer(0.5, lambda: setattr(note, "message", said["text"]))
                done = await self._call(service.send, store_id, lambda text: said.update(text=text))
                watch.cancel()
                note.dismiss()
                result()
                if done:
                    self._report(f"디자인을 올리고 페이지 {done['pages']}개, 상품 분류 {done['categories']}개를 만들었습니다. 이미 있던 것은 그대로 두었습니다.", done["notes"])

            self._ask("이 디자인을 샵에 보낼까요?", [f"보낼 곳: {address.value}", "새 디자인은 숨김 상태로 올라갑니다.", "안내 페이지와 상품 분류는 바로 만들어집니다."], "보내기", go)

        ui.button("내 샵에 디자인 보내기", on_click=send, icon="rocket_launch").props("color=primary unelevated size=lg").classes("self-start")
        result()

    @staticmethod
    def _quiet_sessions() -> list[str]:
        try:
            return list(cli.sessions())
        except (RuntimeError, OSError, ValueError):
            return []

    def _zip_way(self, store_id: str) -> None:
        ui = self.ui

        async def give():
            path = await self._call(service.make_zip, store_id)
            if path:
                ui.download(path)
                ui.notify("받은 파일의 압축을 풀지 말고 그대로 올리세요.", type="positive")

        ui.button("디자인 파일 받기", on_click=give, icon="download").props("color=primary unelevated size=lg").classes("self-start")
        for line in ("1. 쇼피파이 관리자에서 [온라인 스토어 > 테마]로 갑니다. 영어 화면이면 [Online Store > Themes]입니다.",
                     "2. [테마 가져오기(Import theme)]에서 [ZIP 파일 업로드(Upload zip file)]를 누르고 받은 파일을 고릅니다.",
                     "3. 올라간 디자인 옆의 점 세 개에서 [미리보기]를 눌러 확인합니다.",
                     "4. 마음에 들면 [게시(Publish)]를 누릅니다. 그때부터 손님에게 보입니다.",
                     "5. 파일로 올리면 안내 페이지는 따로 만들어야 합니다. 아래 글을 [온라인 스토어 > 페이지]에 붙여 넣으세요."):
            ui.label(line)
        with ui.expansion("붙여 넣을 페이지 글 보기", icon="article").classes("w-full"):
            for page in service.content.pages(service.load(store_id)["design"]):
                ui.label(page["title"] + f" (주소 끝: {page['handle']})").classes("font-bold pt-2")
                ui.html(page["body"], sanitize=False).classes("bg-slate-50 rounded p-3 w-full")
