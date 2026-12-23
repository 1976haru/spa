"""Screens for selling Korean goods: my goods, the order inbox and the page of each mall.

Only drawing happens here; the work lives in ``shopsource.trade``.
"""
from __future__ import annotations

import inspect
from asyncio import to_thread
from datetime import date, datetime, timedelta

from ..channels import API, BROKER, CONSIGN, GROUP, SHEET, list_malls
from ..paths import EXPORT_DIR
from ..pricing import channel_scope, get_policy
from ..security import redact_text
from ..trade import abroad, groupbuy, http, orderdesk, sheets, shopee, store
from ..trade.course import KIND_OF
from ..trade.guides import GUIDES, rows
from ..trade.http import NeedsInput
from ..trade.rules import FOOD_KINDS, STOP, goods_findings
from ..trade.service import CONNECTORS, Trade, key_deadline

SCOPE_KO = {"coupang": "쿠팡", "smartstore": "스마트스토어"}
ACCOUNT_STEPS = {
    "coupang": ("쿠팡 WING(wing.coupang.com)에 사업자로 가입하고 사업자 인증을 마칩니다.",
                "WING에서 출고지와 반품지를 등록합니다.",
                "WING의 판매자 정보 > 추가판매정보 > API Key 발급에서 [OPEN API], [자체개발]을 고릅니다.",
                "아래 [내 인터넷 주소 보기]로 나온 주소를 IP 칸에 넣고 키를 받습니다. 처음에는 하루쯤 걸릴 수 있습니다.",
                "받은 값과 업체코드를 아래에 넣습니다."),
    "smartstore": ("스마트스토어센터에서 스토어를 만들고 판매자 심사를 마칩니다.",
                   "커머스API센터(apicenter.commerce.naver.com)에 스토어의 대표 계정으로 들어갑니다.",
                   "[내 스토어 애플리케이션]을 만들고 상품과 주문 권한을 모두 고릅니다.",
                   "아래 [내 인터넷 주소 보기]로 나온 주소를 API 호출 IP에 넣습니다.",
                   "애플리케이션 ID와 시크릿을 아래에 넣습니다.")}
KEY_LABELS = {"coupang": ("Access Key", "Secret Key"), "smartstore": ("애플리케이션 ID", "애플리케이션 시크릿")}


def won(value) -> str:
    return "—" if value is None else f"{value:,.0f}원"


async def uploaded(event) -> tuple[bytes, str]:
    """NiceGUI 2 and 3 hand over uploads differently."""
    file = getattr(event, "file", None)
    data = (file or event.content).read()
    return (await data if inspect.isawaitable(data) else data), (file.name if file else event.name)


def register_print(app) -> None:
    """Pages made for printing; only files this program wrote into the orders folder, only on this computer."""
    from fastapi.responses import HTMLResponse

    @app.get("/print/{name}")
    def page(name: str):
        path = EXPORT_DIR / "orders" / name
        if path.name != name or path.suffix != ".html" or not path.is_file():
            return HTMLResponse("<p>이 종이를 찾지 못했습니다. 주문함에서 다시 만들어 주세요.</p>", status_code=404)
        return HTMLResponse(path.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


class TradeScreens:
    """Mixed into the hub; uses its ``ui``, ``_call``, ``_live``, ``_title``, ``_price_card`` and ``_open_folder``."""

    @property
    def trade(self) -> Trade:
        if not hasattr(self, "_trade"):
            self._trade = Trade()
        return self._trade

    # ---- small shared pieces ------------------------------------------------------------------------

    def _steady(self) -> None:
        """A place that stays when lists are redrawn or a dialog is gone; results are shown from here."""
        self._host = self.ui.element("div").classes("hidden")

    def _ask(self, title: str, lines: list[str], button: str, action, *, warn: str = "") -> None:
        ui = self.ui
        with self._host, ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label(title).classes("ss-card-title")
            for line in lines:
                ui.label(line)
            if warn:
                ui.label(warn).classes("text-amber-900")

            async def go():
                run.disable()
                dialog.close()
                with self._host:
                    await action()

            with ui.row().classes("w-full justify-end"):
                ui.button("취소", on_click=dialog.close).props("flat")
                run = ui.button(button, on_click=go).props("color=primary unelevated")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _report(self, title: str, problems: list[str]) -> None:
        ui = self.ui
        if not problems:
            with self._host:
                ui.notify(title, type="positive")
            return
        with self._host, ui.dialog() as dialog, ui.card().classes("w-[620px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label(title).classes("ss-card-title")
            ui.label(f"확인할 것이 {len(problems)}개 있습니다.").classes("font-semibold")
            with ui.column().classes("w-full gap-1 max-h-96 overflow-auto"):
                for line in problems[:100]:
                    ui.label("• " + line)
            ui.button("닫기", on_click=dialog.close).props("flat").classes("self-end")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _findings(self, findings) -> None:
        ui = self.ui
        for item in findings:
            with ui.row().classes("items-start gap-2 no-wrap"):
                ui.icon("block" if item.level == STOP else "info").classes("text-red-700 mt-1" if item.level == STOP else "text-amber-800 mt-1")
                ui.label(item.text)

    # ---- goods -----------------------------------------------------------------------------------------

    def goods(self) -> None:
        self._steady()
        self._title("내 상품", "공급처 상품을 한 번만 적어 두면 여러 쇼핑몰에 함께 쓸 수 있습니다. 재고도 한곳에서 셉니다.")
        self._goods_tools(None)
        self._goods_table(None, None)

    def _goods_tools(self, kind: str | None) -> None:
        ui = self.ui
        with ui.card().classes("w-full p-6 gap-4"):
            ui.label("상품 넣기").classes("ss-card-title")
            ui.label("처음이라면 순서대로 하나 만들어 보세요. 고르기부터 상세페이지까지 이어집니다.")
            if kind is None:
                ui.button("도매꾹·1688에서 찾아 가져오기", on_click=lambda: ui.navigate.to("/collect"), icon="travel_explore").props("color=primary unelevated").classes("self-start")
            with ui.row().classes("gap-2 flex-wrap"):
                for mall in list_malls():
                    if mall["desk"] and mall["desk"] != BROKER and (kind is None or KIND_OF.get(mall["key"]) == kind):
                        ui.button("순서대로 하나 만들기" if kind else mall["label"], icon="add_box",
                                  on_click=lambda _, key=mall["key"]: ui.navigate.to(f"/make/{key}")).props("color=primary unelevated no-caps" if kind else "outline no-caps")
            ui.separator()
            ui.label("엑셀로 한꺼번에 넣기").classes("font-semibold")
            ui.label("공급처에서 받은 엑셀을 그대로 넣어 보세요. 상품명과 공급가 칸만 있으면 됩니다. "
                     "나중에 새 파일을 넣으면 공급가, 배송비, 재고만 새로 바뀝니다.").classes("ss-help")
            kind_choice = ui.select(store.KINDS, value=kind or store.GENERAL, label="파일에 든 상품 종류").classes("w-56")
            kind_choice.set_visibility(kind is None)

            async def read(event):
                data, name = await uploaded(event)
                rows = await self._call(sheets.read_goods, data, name)
                if rows is None:
                    return
                result = await self._call(store.import_goods, rows, kind_choice.value)
                if result:
                    self._report(f"새 상품 {result['added']}개를 넣고 {result['updated']}개를 고쳤습니다.", result["problems"])
                    self._goods_changed()

            async def template():
                path = await self._call(sheets.goods_template, EXPORT_DIR / "templates" / "상품목록_양식.xlsx")
                if path:
                    ui.download(path)
                    ui.notify("양식을 받았습니다. 상품을 적어 옆의 [엑셀 파일 고르기]에 넣으세요.", type="positive")

            with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                ui.upload(label="엑셀 파일 고르기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-72")
                ui.button("빈 양식 받기", on_click=template, icon="download").props("outline")
                ui.button("하나씩 적기", on_click=lambda: self._goods_dialog(None, kind), icon="edit").props("outline")

    def _goods_changed(self) -> None:
        for draw in getattr(self, "_goods_views", []):
            draw()

    def _goods_table(self, channel: str | None, kind: str | None) -> None:
        """Products with their price, stock and state; ``channel`` adds the buttons of that mall."""
        ui = self.ui
        connector = channel in CONNECTORS
        columns = [{"name": key, "label": label, "field": key, "align": "left", "sortable": key != "edit"} for key, label in (
            ("name", "상품"), ("edit", ""), ("cost", "공급가"), ("price", "판매가"), ("stock", "재고"), ("state", "상태"), ("todo", "할 일"))
            if channel or key != "price"]
        with ui.card().classes("w-full p-6 gap-3"):
            with ui.row().classes("w-full items-center justify-between"):
                heading = ui.label("").classes("ss-card-title")
                search = ui.input(placeholder="상품 찾기").props("outlined dense clearable")
            bar = ui.row().classes("w-full gap-3 flex-wrap items-center")
            table = ui.table(columns=columns, rows=[], row_key="id", pagination=15, selection="multiple" if channel else None).classes("w-full").props(
                'flat wrap-cells no-data-label="아직 없습니다" no-results-label="찾는 것이 없습니다" rows-per-page-label="한 번에 보기"')
            table.bind_filter_from(search, "value")
            table.add_slot("body-cell-edit", '<q-td :props="props"><q-btn outline no-wrap label="고치기" @click="() => $parent.$emit(\'edit\', props.row.id)" /> <q-btn flat no-wrap label="그림" @click="() => $parent.$emit(\'picture\', props.row.id)" /></q-td>')
            table.on("picture", lambda event: self._picture_dialog(event.args))
            table.on("edit", lambda event: self._goods_dialog(event.args, kind, channel))

            def draw():
                licences, listings = self.trade.licences(), store.list_listings()
                rows = []
                for goods in store.list_goods(kind):
                    mine = {key: row for (goods_id, key), row in listings.items() if goods_id == goods["goods_id"]}
                    price = store.sale_price(goods, channel) if channel else None
                    stops = [item.text for item in goods_findings(goods, channel or "", licences) if item.level == STOP]
                    if channel:
                        listing = mine.get(channel)
                        state = store.LISTING_KO[listing["status"]] if listing else ("" if connector or not channel else "엑셀")
                        todo = (listing["message"] if listing and listing["message"] else "") or (stops[0] if stops else "" if listing else "올릴 수 있습니다")
                    else:
                        state = ", ".join(SCOPE_KO.get(key, key) for key, row in mine.items() if row["remote_id"]) or "아직 안 올림"
                        todo = stops[0] if stops else "준비됨"
                    rows.append({"id": goods["goods_id"], "name": goods["name"], "cost": won(goods["cost"] + goods["ship_cost"]), "price": self._shopee_prices(goods) if channel == "shopee" else self._yen_price(goods) if channel == abroad.QOO10 else won(price),
                                 "stock": f"{goods['stock']}개" + (" (모자람)" if goods["stock"] < 0 else ""), "state": state, "todo": todo})
                table.rows = rows
                table.update()
                heading.set_text(f"상품 {len(rows)}개")

            if not hasattr(self, "_goods_views"):
                self._goods_views = []
            self._goods_views.append(draw)
            draw()
            if connector:
                with bar:
                    self._mall_buttons(channel, table)
            elif channel == "shopee":
                with bar:
                    self._shopee_buttons(table)
            elif channel == abroad.QOO10:
                with bar:
                    self._japan_buttons(table)
            elif channel:
                with bar:
                    self._sheet_buttons(channel, table)

    @staticmethod
    def _yen_price(goods: dict) -> str:
        price = abroad.yen(goods) if abroad.japan_settings()["shipping"] else None
        return f"{price:,}엔" if price else "환율, 배송비, 가격 규칙 필요"

    @staticmethod
    def _shopee_prices(goods: dict) -> str:
        countries, local = shopee.country_settings(), shopee.prices(goods)
        return ", ".join(f"{row['label']} {local[code]:,g} {row['currency']}" for code, row in countries.items()
                         if local[code] and row["shipping"]) or "환율과 배송비 필요"

    def _goods_dialog(self, goods_id: int | None, kind: str | None = None, channel: str | None = None) -> None:
        ui = self.ui
        goods = store.get_goods(goods_id) if goods_id else {"kind": kind or store.GENERAL, "extra": {"fresh": kind == store.FARM}, "images": [], "price": None}
        extra, fields, more = goods["extra"], {}, {}
        with ui.dialog() as dialog, ui.card().classes("w-[760px] max-w-[96vw] gap-4 rounded-2xl p-6"):
            ui.label("상품 고치기" if goods_id else "새 상품").classes("ss-card-title")
            fields["name"] = ui.input("상품 이름", value=goods.get("name", "")).classes("w-full")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                fields["kind"] = ui.select(store.KINDS, value=goods["kind"], label="종류").classes("w-40")
                for key, label in (("cost", "공급가 (원)"), ("ship_cost", "공급처 배송비 (원)"), ("stock", "재고"), ("safety_stock", "남겨 둘 재고")):
                    fields[key] = ui.number(label, value=goods.get(key, 0), min=0, format="%d").classes("w-40")
                fields["price"] = ui.number("내가 정한 판매가 (비우면 자동)", value=goods["price"], min=0, format="%d").classes("w-60")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                fields["supplier"] = ui.input("공급처", value=goods.get("supplier", "")).classes("w-56")
                fields["supplier_code"] = ui.input("공급처 상품코드", value=goods.get("supplier_code", "")).classes("w-56")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                for key, label in (("origin", "원산지 (예: 국내산 제주)"), ("maker", "생산자·제조사"), ("capacity", "용량·무게 (예: 5kg)")):
                    more[key] = ui.input(label, value=extra.get(key) or "").classes("w-56")
            pictures = ui.textarea("사진 주소 (한 줄에 하나, 첫 줄이 대표 사진)", value="\n".join(goods["images"])).classes("w-full").props("autogrow")
            fields["description"] = ui.textarea("상품 설명", value=goods.get("description", "")).classes("w-full").props("autogrow")
            more["keywords"] = ui.input("검색어 (쉼표로 구분)", value=extra.get("keywords") or "").classes("w-full")

            food = ui.column().classes("w-full gap-3 bg-slate-50 rounded-xl p-4")
            food.bind_visibility_from(fields["kind"], "value", backward=lambda value: value in (store.HEALTH, store.FARM))
            with food:
                ui.label("식품 정보").classes("font-semibold")
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    for key, label in (("expiry", "소비기한"), ("storage", "보관 방법"), ("ingredients", "원재료")):
                        more[key] = ui.input(label, value=extra.get(key) or "").classes("w-56")
                with ui.row().classes("gap-4 flex-wrap"):
                    for key, label in (("fresh", "신선·냉장 식품"), ("tax_free", "면세 상품"), ("imported", "수입 식품"), ("gmo", "유전자변형식품 표시 대상")):
                        more[key] = ui.checkbox(label, value=bool(extra.get(key)))
                health = ui.row().classes("w-full gap-4 flex-wrap")
                health.bind_visibility_from(fields["kind"], "value", backward=lambda value: value == store.HEALTH)
                with health:
                    more["food_kind"] = ui.select({None: "골라 주세요", **FOOD_KINDS}, value=extra.get("food_kind"), label="어떤 식품인가요?").classes("w-80")
                    more["report_no"] = ui.input("품목제조신고번호", value=extra.get("report_no") or "").classes("w-56")
                    more["review_no"] = ui.input("광고 자율심의번호", value=extra.get("review_no") or "").classes("w-56")

            beauty = ui.column().classes("w-full gap-3 bg-slate-50 rounded-xl p-4")
            beauty.bind_visibility_from(fields["kind"], "value", backward=lambda value: value == store.BEAUTY)
            with beauty:
                ui.label("화장품 정보").classes("font-semibold")
                ui.label("포장에 적힌 그대로 옮겨 적으세요.").classes("ss-help")
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    more["cosmetic_seller"] = ui.input("화장품책임판매업자", value=extra.get("cosmetic_seller") or "").classes("w-56")
                    skin = {"expiry": ui.input("사용기한", value=extra.get("expiry") or "").classes("w-56")}
                skin["ingredients"] = ui.textarea("전성분", value=extra.get("ingredients") or "").classes("w-full").props("autogrow")
                more["functional"] = ui.checkbox("기능성화장품으로 심사받거나 보고한 상품", value=bool(extra.get("functional")))

            with ui.expansion("스마트스토어 분류", icon="category", value=channel == "smartstore").classes("w-full"):
                ui.label("네이버와 연결한 뒤 쓸 수 있습니다.").classes("ss-help")
                more["unit_price"] = ui.checkbox("단위가격을 표시해야 하는 상품 (100g당 얼마)", value=bool(extra.get("unit_price")))
                category = ui.select({extra["smartstore_category"]: extra.get("smartstore_category_name") or "고른 분류"} if extra.get("smartstore_category") else {},
                                     value=extra.get("smartstore_category"), label="네이버 상품 분류").classes("w-full")
                with ui.row().classes("w-full items-end gap-3"):
                    words = ui.input("분류 찾기", placeholder="예: 감귤").classes("w-56")

                    async def find():
                        found = await self._call(self.trade.categories, words.value or "")
                        if found is None:
                            return
                        if not found:
                            ui.notify("찾지 못했습니다. 더 짧은 말로 찾아보세요.", type="warning")
                            return
                        category.set_options(dict(list(found.items())[:200]), value=next(iter(found)))

                    ui.button("찾기", on_click=find, icon="search").props("outline")
            with ui.expansion("해외 판매 정보 (쇼피, 큐텐)", icon="public", value=channel in ("shopee", abroad.QOO10)).classes("w-full"):
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    more["name_en"] = ui.input("영어 상품 이름 (쇼피)", value=extra.get("name_en") or "").classes("w-80")
                    more["name_ja"] = ui.input("일본어 상품 이름 (큐텐)", value=extra.get("name_ja") or "").classes("w-80")
                    more["weight_kg"] = ui.number("포장한 무게 (kg)", value=extra.get("weight_kg"), min=0, step=0.1).classes("w-40")
            checks = ui.column().classes("w-full gap-1")

            def values():
                numbers = {key: item.value for key, item in fields.items()}
                if goods_id and numbers["stock"] == goods["stock"]:
                    del numbers["stock"]  # untouched: orders may have changed the real count meanwhile
                chosen = {key: item.value for key, item in more.items()}
                if fields["kind"].value == store.BEAUTY:  # the food block holds the same two details under other names
                    chosen |= {key: item.value for key, item in skin.items()}
                if category.value:
                    chosen |= {"smartstore_category": category.value, "smartstore_category_name": (category.options or {}).get(category.value, "")}
                return {**numbers, "images": (pictures.value or "").splitlines(), "extra": chosen}

            async def save():
                saved = await self._call(store.save_goods, values(), goods_id)
                if saved:
                    ui.notify("저장했습니다.", type="positive")
                    dialog.close()
                    self._goods_changed()

            def check():
                draft = {**goods, **values(), "goods_id": goods_id or 0}
                try:
                    for key in ("cost", "ship_cost", "safety_stock", "price"):
                        draft[key] = store.won(draft.get(key))
                    draft["stock"] = int(draft.get("stock") or 0)
                    draft["images"] = [item for item in draft["images"] if item.strip()]
                    draft["extra"] = {**extra, **draft["extra"]}
                    found = self.trade.findings(draft, channel or "")
                except ValueError as exc:
                    self._error(exc)
                    return
                checks.clear()
                with checks:
                    ui.label("점검 결과").classes("font-semibold")
                    if found:
                        self._findings(found)
                    else:
                        ui.label("빠진 것을 찾지 못했습니다. 문구가 법에 맞는지는 직접 한 번 더 확인하세요.")

            def hide():
                async def go():
                    await self._call(store.hide_goods, goods_id)
                    dialog.close()
                    self._goods_changed()
                self._ask("목록에서 뺄까요?", ["지난 주문 기록은 남습니다.", "쇼핑몰에 이미 올린 상품은 그 쇼핑몰에서 따로 내려야 합니다."], "빼기", go)

            with ui.row().classes("w-full items-center gap-3"):
                ui.button("저장", on_click=save, icon="save").props("color=primary unelevated")
                ui.button("빠진 것 점검", on_click=check, icon="fact_check").props("outline")
                if goods_id:
                    ui.button("목록에서 빼기", on_click=hide).props("flat color=negative")
                ui.space()
                ui.button("닫기", on_click=dialog.close).props("flat")
        dialog.on("hide", dialog.delete)
        dialog.open()

    # ---- buttons that act on chosen goods ----------------------------------------------------------------

    def _chosen(self, table) -> list[dict]:
        if not table.selected and len(table.rows) == 1:
            return list(table.rows)  # nothing to choose between
        if not table.selected:
            self.ui.notify("표 왼쪽 칸에서 상품을 골라 주세요.", type="warning")
        return list(table.selected)

    def _mall_buttons(self, channel: str, table) -> None:
        ui, name = self.ui, SCOPE_KO[channel]

        async def each(function, rows, done_text):
            done, problems = 0, []
            note = ui.notification(f"{len(rows)}개를 처리하는 중입니다.", spinner=True, timeout=None)
            for row in rows:
                try:
                    await to_thread(function, row["id"], channel)
                    done += 1
                except NeedsInput as exc:
                    note.dismiss()
                    self._goods_changed()
                    self._extra_details(row["id"], channel, exc)
                    return
                except Exception as exc:  # noqa: BLE001 - shown to the operator
                    problems.append(f"{row['name']}: {redact_text(exc, limit=300)}")
            note.dismiss()
            table.selected.clear()
            self._goods_changed()
            self._report(done_text.format(done), problems)

        def send():
            rows = self._chosen(table)
            if rows:
                self._ask(f"{name}에 상품 {len(rows)}개를 올릴까요?",
                          ["손님에게 보이지 않는 상태로 올립니다. 확인한 뒤 직접 판매를 시작하면 됩니다."
                           if channel == "smartstore" else "쿠팡에 임시저장합니다. 판매 승인을 요청하기 전에는 팔리지 않습니다.",
                           "내용이 빠진 상품은 올리지 않고 이유를 알려 드립니다."], "올리기",
                          lambda: each(self.trade.send, rows, "상품 {}개를 올렸습니다."))

        ui.button("숨김 상태로 올리기", on_click=send, icon="upload").props("color=primary unelevated")
        if channel == "coupang":
            def publish():
                rows = self._chosen(table)
                if rows:
                    self._ask(f"상품 {len(rows)}개의 판매 승인을 요청할까요?", ["쿠팡 심사가 끝나면 손님에게 보이고 실제로 팔리기 시작합니다.",
                              "가격, 사진 사용 권리, 상품정보를 WING에서 먼저 확인하세요."], "승인 요청",
                              lambda: each(self.trade.publish, rows, "상품 {}개의 승인을 요청했습니다."))

            ui.button("판매 승인 요청", on_click=publish, icon="verified").props("outline")

        async def look():
            rows = self._chosen(table)
            if rows:
                await each(self.trade.look, rows, "상품 {}개의 상태를 확인했습니다.")

        def forget():
            rows = [row for row in self._chosen(table) if row["state"] == store.LISTING_KO[store.SENDING]]
            if not rows:
                ui.notify("‘올라갔는지 확인 필요’인 상품만 고를 수 있습니다.", type="warning")
                return

            async def go():
                for row in rows:
                    await self._call(store.forget_listing, row["id"], channel)
                self._goods_changed()

            self._ask(f"{name}에 이 상품이 정말 없나요?", [f"{name} 판매자 화면에서 먼저 찾아보세요.", "이미 있는데 다시 올리면 같은 상품이 두 개가 됩니다."],
                      "없어요, 다시 올릴래요", go)

        def prices():
            rows = self.trade.price_changes(channel)
            if not rows:
                ui.notify("바꿀 가격이 없습니다.", type="info")
                return

            async def go():
                done = await self._call(self.trade.push_prices, channel, [row["goods_id"] for row in rows])
                if done is not None:
                    ui.notify(f"가격 {done}개를 바꿨습니다.", type="positive")
                    self._goods_changed()

            self._ask(f"{name} 가격 {len(rows)}개를 바꿀까요?", [f"{row['name'][:30]}: {won(row['old'])} → {won(row['new'])}" for row in rows[:12]]
                      + ([f"그 밖에 {len(rows) - 12}개"] if len(rows) > 12 else []), "가격 바꾸기", go)

        ui.button("상태 확인", on_click=look, icon="refresh").props("outline")
        ui.button("바뀐 가격 보내기", on_click=prices, icon="price_change").props("outline")
        ui.button("다시 올리기", on_click=forget).props("flat")

    def _extra_details(self, goods_id: int, channel: str, needs: NeedsInput) -> None:
        ui, goods, inputs = self.ui, store.get_goods(goods_id), {}
        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label("쿠팡이 더 물어보는 것").classes("ss-card-title")
            ui.label(goods["name"]).classes("ss-help")
            for item in needs.fields:
                label = item["name"] + (f" (단위: {', '.join(item['units'][:8])})" if item["units"] else "")
                inputs[item["name"]] = (ui.select(item["choices"], label=label, with_input=True) if item["choices"] else ui.input(label)).classes("w-full")

            async def save():
                if not all(field.value for field in inputs.values()):
                    ui.notify("모두 채워 주세요.", type="warning")
                    return
                answers = {**(goods["extra"].get("coupang_attributes") or {}), **{key: field.value for key, field in inputs.items()}}
                if await self._call(store.save_goods, {"extra": {"coupang_attributes": answers}}, goods_id):
                    dialog.close()
                    ui.notify("저장했습니다. 상품을 다시 골라 올려 주세요.", type="positive")

            with ui.row().classes("w-full justify-end"):
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("저장", on_click=save).props("color=primary unelevated")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _sheet_buttons(self, channel: str, table) -> None:
        ui = self.ui

        async def export():
            rows = self._chosen(table)
            if not rows:
                return
            chosen = [store.get_goods(row["id"]) for row in rows]
            path = EXPORT_DIR / "malls" / f"상품표_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx"
            headings = ["내 상품번호", "상품명", "판매가", "재고", "원산지", "제조사", "용량", "소비기한", "보관방법", "설명", "사진 주소"]
            table_rows = [[store.goods_code(goods), goods["name"], store.sale_price(goods, channel), store.sellable(goods),
                           *(goods["extra"].get(key) or "" for key in ("origin", "maker", "capacity", "expiry", "storage")), goods["description"],
                           "\n".join(goods["images"])] for goods in chosen]
            if await self._call(sheets.write_xlsx, path, headings, table_rows, title="상품표"):
                ui.download(path)
                ui.notify("상품표를 받았습니다. 쇼핑몰의 등록 양식에 옮겨 붙이세요.", type="positive")

        ui.button("고른 상품을 엑셀로 받기", on_click=export, icon="download").props("color=primary unelevated")

    def _shopee_buttons(self, table) -> None:
        ui = self.ui
        codes = ui.select({code: row[0] for code, row in shopee.COUNTRIES.items()}, value=["SG"], multiple=True, label="나라").classes("w-64").props("use-chips")

        async def export():
            rows = self._chosen(table)
            if not rows:
                return
            result = await self._call(shopee.upload_table, [row["id"] for row in rows], list(codes.value or []))
            if result:
                if result["file"]:
                    ui.download(result["file"])
                self._report(f"상품 {result['count']}개의 표를 만들었습니다.", result["skipped"])

        ui.button("쇼피 상품표 받기", on_click=export, icon="download").props("color=primary unelevated")

    # ---- one mall ------------------------------------------------------------------------------------------

    def desk(self, mall: dict) -> None:
        self._steady()
        key, kind = mall["key"], mall["desk"]
        if kind == BROKER:
            self._broker_desk(mall)
            return
        numbers = store.summary()
        fresh = numbers["orders"].get(key, {}).get(store.NEW, 0)
        orders = (f"새 주문 {fresh}건" if fresh else "새 주문이 없습니다", True, "/orders")
        ruled = "정했습니다" if get_policy(channel_scope(key), currency="KRW", channel=key) else "이익을 정해 주세요"
        goods_count = numbers["kinds"].get(KIND_OF[key], 0) if key in KIND_OF else sum(numbers["kinds"].values())
        first = (f"내 상품 {goods_count}개", True, "/goods" if goods_count else f"/make/{key}")
        third = {API: (f"올린 상품 {numbers['listed'].get(key, 0)}개", True, ""), SHEET: ("엑셀로 올립니다", True, ""),
                 GROUP: (f"모집 중 {numbers['groups'].get(key, 0)}개", True, ""), CONSIGN: ("아래에서 쇼핑몰을 고르세요", True, "")}[kind]
        price = (ruled, True, "") if kind != CONSIGN else ("올릴 쇼핑몰의 규칙을 씁니다", True, "")
        if kind == GROUP:
            price = ("공동구매마다 정합니다", True, "")
        if kind == CONSIGN:
            waiting = sum(1 for order in store.list_orders() if order["goods_id"] and self._kind_of(order) == KIND_OF[key])
            orders = (f"처리할 주문 {waiting}건", True, "/orders")
        connected = self.trade.state(key)["connected"]
        if goods_count or connected:
            third = (third[0] if connected or kind != API else "먼저 가게를 연결하세요", True, "#desk-connect" if kind == API and not connected else "#desk-goods")
            if kind in {API, SHEET}:
                price = (ruled, True, "#desk-price")
        else:
            price, third = (("상품을 만든 다음에 합니다", False, ""),) * 2
        self._path_card(key)
        self._stage_cards(mall, list(((mall["stages"][index], *step) for index, step in enumerate((first, price, third, orders)))))
        draw = {API: self._api_desk, SHEET: self._sheet_desk, GROUP: self._group_desk, CONSIGN: self._consign_desk}[kind]
        if goods_count or connected:
            if kind in {GROUP, CONSIGN}:
                self._spot("goods")
            draw(mall)
        else:  # nothing to list yet: keep the working desk out of a beginner's way
            with self.ui.expansion("상품이 생기면 쓰는 화면 미리 보기", icon="store").props('header-class="text-weight-bold"').classes("w-full bg-white rounded-xl"):
                with self.ui.column().classes("w-full gap-4 p-3"):
                    draw(mall)
        self._guide_card(key)
        self._count_card(key)

    def _guide_card(self, key: str) -> None:
        ui, guide = self.ui, GUIDES.get(key)
        if guide:
            with ui.expansion("처음이라면 읽어 보세요", icon="menu_book").classes("w-full bg-white rounded-xl"):
                for label, text in (("하는 일", guide.what), *rows(guide)):
                    with ui.row().classes("w-full gap-3 no-wrap py-1"):
                        ui.label(label).classes("font-bold").style("min-width:120px")
                        ui.label(text)

    @staticmethod
    def _kind_of(order: dict) -> str:
        return store.get_goods(order["goods_id"])["kind"]

    def _api_desk(self, mall: dict) -> None:
        key = mall["key"]
        connected = self.trade.state(key)["connected"]
        if not connected:
            self._spot("connect")
            self._connection_card(key)
        self._spot("goods")
        self._goods_table(key, None)
        if connected:
            self._connection_card(key)
        self._spot("price")
        self._price_card("KRW", f"{mall['label']} 가격 정하기", "공급가에 배송비와 수수료, 남길 돈을 더해 판매가를 정합니다. 배송비는 무료로 올립니다. "
                         "수수료는 임시값이니 판매자 화면에서 내 상품 분류의 요율을 보고 고치세요.", scope=channel_scope(key))

    def _connection_card(self, channel: str) -> None:
        ui, state, settings = self.ui, self.trade.state(channel), self.trade.settings(channel)
        name, labels = SCOPE_KO[channel], KEY_LABELS[channel]
        with ui.card().classes("w-full p-6 gap-4"):
            with ui.row().classes("w-full items-center justify-between gap-3"):
                with ui.column().classes("gap-0"):
                    ui.label(f"{name}과 연결됨" if state["connected"] else f"{name} 연결하기").classes("ss-card-title")
                    if state["last"]:
                        ui.label(f"마지막 확인: {state['last']}").classes("ss-help")
                    if channel == "coupang" and state["key_days_left"] is not None:
                        ui.label(key_deadline(state["key_days_left"])).classes("ss-help")
                if state["connected"]:
                    async def sync():
                        text = await self._call(self.trade.sync, channel)
                        if text:
                            ui.notify(text, type="positive")
                            self._goods_changed()

                    ui.button("주문 가져오고 재고 맞추기", on_click=sync, icon="sync").props("color=primary unelevated")
            if state["stopped"]:
                ui.label(f"자동 확인을 멈췄습니다. {state['stopped']}").classes("text-red-800")
            if state["connected"]:
                switch = ui.switch("프로그램이 켜져 있는 동안 10분마다 주문을 가져오고 재고를 맞추기", value=state["auto"])
                switch.on_value_change(lambda event: self.trade.save_settings("seller", {"auto": bool(event.value)}))
            with ui.expansion("연결 정보" if state["connected"] else "준비 순서와 연결 정보", icon="key", value=not state["connected"]).classes("w-full"):
                for number, line in enumerate(ACCOUNT_STEPS[channel], 1):
                    ui.label(f"{number}. {line}")

                async def address():
                    found = await self._call(http.my_address)
                    if found:
                        place.set_text(f"내 인터넷 주소: {found} (인터넷 회사가 가끔 바꿉니다. 갑자기 연결이 안 되면 다시 확인하세요)")

                with ui.row().classes("items-center gap-3"):
                    ui.button("내 인터넷 주소 보기", on_click=address, icon="wifi").props("outline")
                    place = ui.label("")
                access = ui.input(labels[0]).classes("w-full")
                secret = ui.input(labels[1]).props("type=password autocomplete=new-password").classes("w-full")
                ui.label("이 두 값은 이 컴퓨터의 Windows 자격 증명 관리자에만 저장합니다." + (" 비워 두면 지금 값을 그대로 씁니다." if state["connected"] else "")).classes("ss-help")
                fields = {}
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    if channel == "coupang":
                        fields["vendor_id"] = ui.input("업체코드 (A로 시작)", value=settings.get("vendor_id", "")).classes("w-56")
                        fields["vendor_user_id"] = ui.input("WING 로그인 아이디", value=settings.get("vendor_user_id", "")).classes("w-56")
                        fields["ship_days"] = ui.number("보내는 데 걸리는 날", value=settings.get("ship_days", 2), min=1, max=20, format="%d").classes("w-48")
                    else:
                        fields["service_text"] = ui.input("고객 상담 안내", value=settings.get("service_text", "평일에 전화로 문의해 주세요.")).classes("w-80")
                    fields["phone"] = ui.input("고객 상담 전화번호", value=settings.get("phone", "")).classes("w-56")
                    fields["courier"] = ui.select(sheets.COURIERS, value=settings.get("courier", "CJGLS"), label="주로 쓰는 택배사").classes("w-48")
                    fields["return_fee"] = ui.number("반품 배송비 (원)", value=settings.get("return_fee", 3000), min=0, step=500, format="%d").classes("w-48")

                async def connect():
                    note = await self._call(self.trade.connect, channel, access.value or "", secret.value or "", {key: item.value for key, item in fields.items()})
                    secret.value = ""
                    if note:
                        ui.notify(note, type="positive")
                        ui.navigate.to(f"/mall/{channel}")

                with ui.row().classes("gap-3"):
                    ui.button("저장하고 연결 확인", on_click=connect, icon="link").props("color=primary unelevated")
                    if state["connected"]:
                        def cut():
                            async def go():
                                await self._call(self.trade.disconnect, channel)
                                ui.navigate.to(f"/mall/{channel}")
                            self._ask(f"{name} 연결을 끊을까요?", ["이 컴퓨터에 저장한 키를 지웁니다. 상품과 주문 기록은 남습니다."], "연결 끊기", go)
                        ui.button("연결 끊기", on_click=cut).props("flat color=negative")

    def _sheet_desk(self, mall: dict) -> None:
        ui, key = self.ui, mall["key"]
        if key == "shopee":
            with ui.card().classes("w-full p-6 gap-2"):
                ui.label("쇼피는 엑셀로 올립니다").classes("ss-card-title")
                ui.label("한국 판매자가 쇼피와 자동으로 연결할 수 있는 조건을 아직 확인하지 못했습니다. 그래서 지금은 나라별 가격까지 계산한 상품표를 만들어 드립니다.")
                ui.label("쇼피 셀러센터에서 대량등록 양식을 받아 이 표의 내용을 옮겨 붙이세요. 주문은 셀러센터에서 받은 주문 파일을 아래에 넣으면 됩니다.").classes("ss-help")
            self._country_card()
            self._boost_card()
        elif key == abroad.QOO10:
            self._japan_card()
        self._spot("goods")
        self._goods_table(key, None)
        with ui.card().classes("w-full p-6 gap-3"):
            ui.label("주문 파일 넣기").classes("ss-card-title")
            ui.label("쇼핑몰에서 받은 주문 엑셀을 넣으면 주문함에 합쳐집니다. 같은 파일을 두 번 넣어도 주문이 겹치지 않습니다.").classes("ss-help")
            self._order_upload(key)
        self._spot("price")
        self._price_card("KRW", f"{mall['label']} 가격 정하기", "공급가를 넣어 보고 얼마가 남는지 확인하세요. "
                         + ("쇼피에서는 여기의 남길 이익, 최소 이익, 환불 대비만 쓰고 수수료는 위의 나라별 값을 씁니다." if key == "shopee" else "큐텐에서는 여기의 남길 이익, 최소 이익, 환불 대비만 쓰고 수수료는 위의 값을 씁니다." if key == abroad.QOO10
                            else "수수료는 임시값이니 실제 수수료를 알면 고쳐서 저장하세요."), scope=channel_scope(key))

    def _order_upload(self, channel: str) -> None:
        ui, shop = self.ui, None
        if channel == "shopee":
            shop = ui.select({code: row[0] for code, row in shopee.COUNTRIES.items()}, value="SG", label="어느 나라 샵의 주문인가요?").classes("w-56")

        async def read(event):
            data, name = await uploaded(event)
            rows = await self._call(sheets.read_orders, data, name)
            if rows is not None and channel in ("shopee", abroad.QOO10):
                rows = await self._call(abroad.foreign_orders, rows, channel, shop.value if shop else "")
            if rows is None:
                return
            result = await self._call(store.save_orders, channel, rows)
            if result:
                ui.notify(f"새 주문 {result['new']}건을 주문함에 넣었습니다.", type="positive")

        ui.upload(label="주문 파일 고르기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-72")

    def _country_card(self) -> None:
        ui, countries, fields = self.ui, shopee.country_settings(), {}
        with ui.card().classes("w-full p-6 gap-3"):
            ui.label("나라별 환율과 수수료").classes("ss-card-title")
            ui.label("환율과 해외 배송비를 넣으면 나라별 판매가가 자동으로 나옵니다.").classes("ss-help")
            with ui.row().classes("items-center gap-1"):
                ui.label("수수료 시작 값은").classes("ss-help")
                ui.link("판매자 안내 글(2026년 7월)", "https://www.acsell.ai/blog/guides/shopee-fees", new_tab=True)
                ui.label("에서 옮겼습니다. 셀러센터의 내 요율로 꼭 고치세요.").classes("ss-help")
            with ui.element("div").classes("w-full overflow-x-auto"):
                with ui.grid(columns="90px repeat(5, minmax(110px, 1fr))").classes("w-full min-w-[720px] items-center gap-x-3 gap-y-1"):
                    for title in ("나라", "환율 (1단위당 원)", "해외 배송비 (원)", "판매 수수료 %", "결제 수수료 %", "기타 수수료 %"):
                        ui.label(title).classes("ss-help")
                    for code, row in countries.items():
                        ui.label(row["label"]).classes("font-semibold")
                        fields[code] = {key: ui.number(value=row[key] or None, min=0).props("dense outlined").props(f'aria-label="{row["label"]} {key}"')
                                        for key in ("rate", "shipping", "commission", "payment", "other")}

            async def save():
                values = {code: {key: item.value for key, item in row.items()} for code, row in fields.items()}
                try:
                    shopee.save_countries(values)
                except ValueError as exc:
                    self._error(exc)
                    return
                ui.notify("저장했습니다.", type="positive")
                self._goods_changed()

            async def rates():
                shown = await self._call(shopee.fetch_rates)
                if shown is not None:
                    for code, row in shopee.country_settings().items():
                        fields[code]["rate"].value = row["rate"]
                    ui.notify(f"환율을 넣었습니다. ({shown} 기준)", type="positive")

            with ui.row().classes("items-center gap-3"):
                ui.button("저장", on_click=save, icon="save").props("color=primary unelevated")
                ui.button("오늘 환율 가져오기", on_click=rates, icon="currency_exchange").props("outline")
                ui.link("환율 제공: ExchangeRate-API", "https://www.exchangerate-api.com", new_tab=True).classes("ss-help")

    # ---- health food, farm and sea goods ---------------------------------------------------------------------

    def _seller_card(self, kind: str) -> None:
        ui, settings, fields, health = self.ui, self.trade.licences(), {}, kind == store.HEALTH
        with ui.card().classes("w-full p-6 gap-3"):
            ui.label("팔기 전에 필요한 신고").classes("ss-card-title")
            ui.label("1. 통신판매업 신고: 정부24에서 합니다. 면제 대상인지도 여기서 확인할 수 있습니다.")
            if health:
                ui.label("2. 건강기능식품판매업 영업신고: 온라인 교육을 먼저 받고 관할 시·군·구청이나 정부24에서 합니다. 해마다 보수교육도 받아야 합니다.")
                ui.label("3. 광고 문구: 공급처에 자율심의를 받은 문구와 심의번호를 달라고 하세요. 병이 낫는다는 말은 쓸 수 없습니다.")
            elif kind == store.BEAUTY:
                ui.label("2. 화장품: 책임판매업자가 내놓은 상품을 받아 그대로 팔면 화장품 영업등록 대상이 아니라고 안내합니다. 내 상표로 만들거나 수입하면 등록해야 하니 식약처에 먼저 확인하세요.")
                ui.label("3. 광고 문구: 아토피, 재생, 독소 배출 같은 말은 쓸 수 없습니다. 미백, 주름 개선, 자외선 차단은 기능성화장품에만 씁니다.")
            else:
                ui.label("2. 원산지: 상품 화면에서 손님이 바로 볼 수 있게 적어야 합니다. 표시 책임은 파는 사람에게도 있습니다.")
                ui.label("3. 신선식품: 보내는 요일과 보관 방법을 공급처와 정하고, 상한 상품의 환불 기준을 미리 받아 두세요.")
            with ui.row().classes("w-full gap-4 flex-wrap"):
                for key, label in (("name", "상호"), ("business_no", "사업자등록번호"), ("mail_order_no", "통신판매업 신고번호"), ("phone", "고객 상담 전화"),
                                   *((("health_no", "건강기능식품판매업 신고번호"),) if health else ())):
                    fields[key] = ui.input(label, value=settings.get(key, "")).classes("w-60")

            def save():
                self.trade.save_settings("seller", {key: (item.value or "").strip() for key, item in fields.items()})
                ui.notify("저장했습니다.", type="positive")
                self._goods_changed()

            ui.button("저장", on_click=save, icon="save").props("color=primary unelevated").classes("self-start")

    def _consign_desk(self, mall: dict) -> None:
        ui, kind = self.ui, KIND_OF[mall["key"]]
        self._seller_card(kind)
        self._goods_tools(kind)
        with ui.card().classes("w-full p-6 gap-3"):
            ui.label("어디에서 팔까요?").classes("ss-card-title")
            ui.label("위탁 상품은 쇼핑몰에 올려 팔고, 주문이 오면 공급처에 주문서를 넘깁니다. 가격은 고른 쇼핑몰의 규칙으로 계산합니다.").classes("ss-help")
            places = {item["key"]: item["label"] for item in list_malls() if item["desk"] in (API, SHEET)}

            def draw(place):
                self._goods_views = []
                box.clear()
                with box:
                    self._goods_table(place, kind)

            ui.toggle(places, value=next(iter(places)), on_change=lambda event: draw(event.value)).props("unelevated no-caps toggle-color=primary").classes("flex-wrap")
            box = ui.column().classes("w-full gap-0")
            draw(next(iter(places)))

    # ---- group purchases ----------------------------------------------------------------------------------------

    def _group_desk(self, mall: dict) -> None:
        ui, key = self.ui, mall["key"]
        board = ui.column().classes("w-full gap-5")

        def draw():
            board.clear()
            goods = {item["goods_id"]: item for item in store.list_goods()}
            groups = groupbuy.list_groups(key)
            with board:
                with ui.card().classes("w-full p-6 gap-3"):
                    ui.label("새 공동구매 열기").classes("ss-card-title")
                    if not goods:
                        ui.label("먼저 공동구매할 상품을 넣어 주세요.")
                        ui.button("상품 만들러 가기", on_click=lambda: ui.navigate.to(f"/make/{key}"), icon="sell").props("color=primary unelevated")
                    else:
                        self._group_form(key, goods, draw)
                for group in groups:
                    self._group_card(group, draw)

        draw()

    def _group_form(self, channel: str, goods: dict, draw) -> None:
        ui, fields = self.ui, {}
        fields["goods_id"] = ui.select({key: f"{item['name']} (공급가 {won(item['cost'])})" for key, item in goods.items()}, value=next(iter(goods)),
                                       label="상품", with_input=True).classes("w-full")
        with ui.row().classes("w-full gap-4 flex-wrap"):
            fields["price"] = ui.number("공동구매 가격 (원, 배송비 포함)", min=0, step=100, format="%d").classes("w-60")
            fields["goal"] = ui.number("목표 수량", value=20, min=1, format="%d").classes("w-32")
            fields["deadline"] = ui.input("마감 날짜", value=(date.today() + timedelta(days=7)).isoformat()).props("type=date").classes("w-44")
        with ui.expansion("인플루언서나 모임장과 함께 하나요?", icon="handshake").classes("w-full"):
            ui.label("파트너가 사람을 모으고 몫을 받는 방식이면 적어 주세요. 정산할 때 파트너 몫을 빼고 계산합니다.").classes("ss-help")
            with ui.row().classes("gap-4 flex-wrap"):
                fields["partner"] = ui.input("파트너 이름").classes("w-48")
                fields["partner_percent"] = ui.number("파트너 몫 (판매액의 %)", value=0, min=0, max=80).classes("w-52")
                fields["fee_percent"] = ui.number("결제 수수료 (%)", value=0, min=0, max=30).classes("w-44")
        hint = ui.label("").classes("font-semibold")

        def show():
            item, price = goods[fields["goods_id"].value], fields["price"].value or 0
            share = ((fields["partner_percent"].value or 0) + (fields["fee_percent"].value or 0)) / 100
            left = price * (1 - share) - item["cost"] - item["ship_cost"]
            hint.set_text(f"한 사람이 하나씩 사면 하나에 {won(left)}이 남습니다. 세금은 빼지 않은 금액입니다." if price else "")

        for item in fields.values():
            if hasattr(item, "on_value_change"):
                item.on_value_change(show)

        async def create():
            made = await self._call(groupbuy.create, {**{key: item.value for key, item in fields.items()}, "channel": channel, "licences": self.trade.licences()})
            if made:
                ui.notify("공동구매를 열었습니다. 모집 글을 복사해 올려 보세요.", type="positive")
                draw()

        ui.button("공동구매 열기", on_click=create, icon="campaign").props("color=primary unelevated").classes("self-start")

    def _group_card(self, group: dict, draw) -> None:
        ui, group_id = self.ui, group["group_id"]
        running = group["status"] == groupbuy.RUNNING
        with ui.card().classes("w-full p-6 gap-3"):
            with ui.row().classes("w-full items-start justify-between gap-3"):
                with ui.column().classes("gap-0"):
                    ui.label(group["title"]).classes("ss-card-title")
                    left = f"{group['days_left']}일 남음" if group["days_left"] > 0 else "오늘 마감" if group["days_left"] == 0 else "마감 날짜가 지났습니다"
                    ui.label(f"{groupbuy.STATUS_KO[group['status']]} · {won(group['price'])}" + (f" · {left}" if running else "")).classes("ss-help")
                ui.label(f"{group['paid']} / {group['goal']}개").classes("hub-figure")
            ui.linear_progress(value=min(1, group["paid"] / group["goal"]), show_value=False).props("rounded size=10px")
            if group["waiting"]:
                ui.label(f"입금을 기다리는 수량 {group['waiting']}개").classes("ss-help")
            if group["stock"] < 0:
                ui.label("받은 주문이 재고보다 많습니다. 공급처에 더 보낼 수 있는지 확인하세요.").classes("text-red-800")
            with ui.row().classes("gap-3 flex-wrap"):
                ui.button("모집 글 만들기", on_click=lambda: self._notice_dialog(group), icon="article").props("outline")
                if running:
                    ui.button("신청 붙여넣기", on_click=lambda: self._people_dialog(group, draw), icon="group_add").props("color=primary unelevated")
                    if group["waiting"]:
                        ui.button("입금 확인", on_click=lambda: self._payment_dialog(group, draw), icon="payments").props("outline")
                    ui.button("마감하기", on_click=lambda: self._close_dialog(group, draw), icon="event_available").props("outline")
                else:
                    ui.button("주문함에서 보내기", on_click=lambda: ui.navigate.to("/orders"), icon="local_shipping").props("outline")
            if group["refunds"]:
                ui.label(f"환불해야 할 사람 {group['refunds']}명").classes("font-semibold text-red-800")
                for order in store.list_orders((store.REFUND,), group_id=group_id):
                    with ui.row().classes("items-center gap-3"):
                        ui.label(f"{order['buyer']} · {won(order['amount'])} · {order['phone']}")

                        async def done(_=None, order_id=order["order_id"]):
                            await self._call(groupbuy.refunded, order_id)
                            draw()

                        ui.button("환불했어요", on_click=done).props("outline dense")
            if group["paid"]:
                money = groupbuy.settlement(group_id)
                with ui.expansion(f"정산: {won(money['profit'])} 남음", icon="calculate").classes("w-full"):
                    for label, value in (("받은 돈", money["sales"]), ("상품값", -money["goods"]), ("배송비", -money["shipping"]), ("결제 수수료", -money["fee"]),
                                         (f"파트너 몫{' (' + group['partner'] + ')' if group['partner'] else ''}", -money["partner"]), ("남는 돈", money["profit"])):
                        with ui.row().classes("w-full max-w-sm justify-between"):
                            ui.label(label)
                            ui.label(won(value)).classes("font-semibold")
                    ui.label("세금은 빼지 않은 금액입니다. 배송비는 한 사람에 한 번으로 계산했습니다.").classes("ss-help")

    def _notice_dialog(self, group: dict) -> None:
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[680px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label("모집 글").classes("ss-card-title")
            text = ui.textarea(value=groupbuy.notice(group["group_id"], seller=self.trade.licences())).classes("w-full").props("autogrow outlined")
            checks = ui.column().classes("w-full gap-1")

            def check():
                checks.clear()
                with checks:
                    self._findings(groupbuy.notice_findings(text.value or "", group["kind"]))

            text.on("blur", check)
            check()

            def copy():
                ui.clipboard.write(text.value or "")
                ui.notify("복사했습니다. 밴드나 카페, 카톡방에 붙여넣으세요.", type="positive")

            with ui.row().classes("w-full justify-end"):
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("복사", on_click=copy, icon="content_copy").props("color=primary unelevated")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _people_dialog(self, group: dict, draw) -> None:
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[860px] max-w-[96vw] gap-3 rounded-2xl p-6"):
            ui.label("신청 붙여넣기").classes("ss-card-title")
            ui.label("카톡이나 댓글로 받은 신청을 그대로 붙여넣으세요. 이름, 전화, 주소, 수량을 찾아 나눕니다.").classes("ss-help")
            text = ui.textarea(placeholder="홍길동 010-1234-5678 서울시 중구 세종대로 1, 101호 2개").classes("w-full").props("autogrow outlined")
            people = ui.column().classes("w-full gap-2 max-h-[50vh] overflow-auto")
            rows: list[dict] = []

            def read():
                rows[:] = groupbuy.parse_people(text.value or "")
                people.clear()
                with people:
                    for row in rows:
                        with ui.row().classes("w-full items-end gap-2 bg-slate-50 rounded-lg p-3"):
                            for key, label, width in (("receiver", "이름", "w-24"), ("phone", "전화", "w-36"), ("zipcode", "우편번호", "w-24"),
                                                      ("address", "주소", "grow min-w-[220px]"), ("buyer", "입금자", "w-24")):
                                ui.input(label, value=row[key]).bind_value_to(row, key).props("dense").classes(width)
                            ui.number("수량", value=row["quantity"], min=1, format="%d").bind_value_to(row, "quantity").props("dense").classes("w-16")
                            if row["problem"]:
                                ui.label(row["problem"]).classes("text-red-800 w-full")
                add.set_visibility(bool(rows))
                add.set_text(f"{len(rows)}명 넣기")

            async def save():
                result = await self._call(groupbuy.add_people, group["group_id"], rows)
                if result:
                    dialog.close()
                    ui.notify(f"{result['added']}명을 넣었습니다." + (f" 이미 있던 {result['repeated']}명은 뺐습니다." if result["repeated"] else ""), type="positive")
                    draw()

            with ui.row().classes("w-full justify-end"):
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("나눠 보기", on_click=read, icon="splitscreen").props("outline")
                add = ui.button("넣기", on_click=save, icon="check").props("color=primary unelevated")
                add.set_visibility(False)
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _payment_dialog(self, group: dict, draw) -> None:
        ui, group_id = self.ui, group["group_id"]
        with ui.dialog() as dialog, ui.card().classes("w-[760px] max-w-[96vw] gap-3 rounded-2xl p-6"):
            ui.label("입금 확인").classes("ss-card-title")
            ui.label("은행 앱이나 엑셀의 입금 내역을 붙여넣으면 이름과 금액이 똑같은 사람을 찾아 표시합니다. 직접 골라도 됩니다.").classes("ss-help")
            text = ui.textarea(placeholder="12/22 홍길동 29,800").classes("w-full").props("autogrow outlined")
            unclear = ui.column().classes("w-full gap-1")
            boxes = {}
            with ui.column().classes("w-full gap-0 max-h-[40vh] overflow-auto"):
                for order in store.list_orders((store.WAIT_PAY,), group_id=group_id):
                    boxes[order["order_id"]] = ui.checkbox(f"{order['buyer']} · {order['quantity']}개 · {won(order['amount'])}")

            def match():
                result = groupbuy.match_payments(group_id, text.value or "")
                for row in result["matched"]:
                    boxes[row["order_id"]].value = True
                unclear.clear()
                with unclear:
                    ui.label(f"{len(result['matched'])}명을 찾았습니다. 표시가 맞는지 보고 저장하세요.").classes("font-semibold")
                    for row in result["unclear"]:
                        ui.label(f"• {row['line']} — {row['why']}").classes("text-amber-900")

            async def save():
                done = await self._call(groupbuy.mark_paid, [key for key, box in boxes.items() if box.value])
                if done is not None:
                    dialog.close()
                    ui.notify(f"{done}명의 입금을 확인했습니다.", type="positive")
                    draw()

            with ui.row().classes("w-full justify-end"):
                ui.button("닫기", on_click=dialog.close).props("flat")
                ui.button("맞춰 보기", on_click=match, icon="join_inner").props("outline")
                ui.button("표시한 사람 입금 확인", on_click=save, icon="check").props("color=primary unelevated")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _close_dialog(self, group: dict, draw) -> None:
        enough = group["paid"] >= group["goal"]

        def action(accept):
            async def go():
                result = await self._call(groupbuy.close, group["group_id"], accept_short=accept)
                if result:
                    self.ui.notify(f"마감했습니다. {result['paid']}개를 주문함에서 보내세요." if result["success"]
                                   else f"마감했습니다. {result['refunds']}명에게 환불해 주세요.", type="positive" if result["success"] else "warning")
                    draw()
            return go

        lines = ["입금하지 않은 신청은 취소로 정리합니다."]
        if enough:
            self._ask("공동구매를 마감할까요?", [f"목표 {group['goal']}개 중 {group['paid']}개가 모였습니다."] + lines, "마감하기", action(False))
            return
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label("목표가 아직 안 모였습니다").classes("ss-card-title")
            ui.label(f"목표 {group['goal']}개 중 {group['paid']}개가 모였습니다. 어떻게 할까요?")
            ui.label(lines[0]).classes("ss-help")

            async def choose(accept):
                dialog.close()
                with self._host:
                    await action(accept)()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("더 기다리기", on_click=dialog.close).props("flat")
                ui.button("모두 환불하기로 하고 마감", on_click=lambda: choose(False)).props("outline color=negative")
                if group["paid"]:
                    ui.button("모인 만큼 진행", on_click=lambda: choose(True)).props("color=primary unelevated")
        dialog.on("hide", dialog.delete)
        dialog.open()

    # ---- order inbox ----------------------------------------------------------------------------------------------

    def orders(self) -> None:
        ui = self.ui
        self._steady()
        self._title("주문함", "모든 쇼핑몰의 주문이 여기로 모입니다. 왼쪽부터 차례로 누르면 끝납니다.")
        names = {mall["key"]: mall["label"] for mall in list_malls()}
        board = ui.column().classes("w-full gap-5")
        connected = [channel for channel in CONNECTORS if self.trade.state(channel)["connected"]]

        def draw():
            everything = store.list_orders()
            count = lambda *statuses: [order for order in everything if order["status"] in statuses]
            new, working = count(store.NEW), count(store.CONFIRMED, store.REQUESTED)
            confirmed, ready = count(store.CONFIRMED), [order for order in working if order["invoice"]]
            waiting = [order for order in working if not order["invoice"]]
            board.clear()
            with board:
                if not everything and not store.list_orders(tuple(store.STATUS_KO)):
                    self._no_orders(names, bool(connected))
                with ui.element("div").classes("hub-stages").style("--mall:#1b2430"):
                    self._step("1. 주문 가져오기", f"{', '.join(SCOPE_KO[key] for key in connected)} 연결됨" if connected else "연결한 쇼핑몰이 없습니다",
                               "가져오기", self._collect_all(connected, draw), bool(connected))
                    self._step("2. 공급처 주문서", f"새 주문 {len(new)}건" + (f", 확인한 주문 {len(confirmed)}건" if confirmed else ""),
                               "확인하고 주문서 만들기", lambda: self._make_sheets(new, draw), bool(new or confirmed))
                    self._step("3. 송장 넣기", f"송장을 기다리는 주문 {len(waiting)}건", "송장 파일 넣기", lambda: self._invoice_dialog(draw), bool(waiting))
                    self._step("4. 보냈다고 알리기", f"송장이 있는 주문 {len(ready)}건", "송장 보내기", lambda: self._ship(ready, draw), bool(ready))
                told = [order for order in store.list_orders(tuple(store.STATUS_KO)) if order["alert"]]
                if told or count(store.HOLD):
                    self._alerts(told, count(store.HOLD), names, draw)
                unknown = [order for order in everything if order["goods_id"] is None]
                if unknown:
                    self._unknown(unknown, names, draw)
                self._trouble(names)
                self._order_table(names, draw)
                self._order_rules(names, draw)

        draw()

    def _no_orders(self, names: dict, connected: bool) -> None:
        """What to do before the first order, with a look at how one is handled."""
        ui = self.ui
        with ui.card().classes("w-full p-6 gap-3 bg-blue-50"):
            ui.label("아직 들어온 주문이 없습니다").classes("ss-card-title")
            ui.label("연결한 쇼핑몰의 주문은 [가져오기]로 받습니다. 엑셀로 주고받는 쇼핑몰은 그 쇼핑몰에서 받은 주문 파일을 여기에 넣으세요." if connected else
                     "쿠팡과 스마트스토어는 가게를 연결하면 주문을 가져옵니다. 다른 쇼핑몰은 그 쇼핑몰에서 받은 주문 파일을 여기에 넣으세요.")
            with ui.row().classes("gap-3 flex-wrap items-center"):
                ui.button("주문이 오면 어떻게 하는지 보기", on_click=self._order_example, icon="school").props("color=primary unelevated")
                ui.button("팔 상품 만들러 가기", on_click=lambda: ui.navigate.to("/goods"), icon="add_box").props("outline")
            with ui.expansion("주문 파일 넣기", icon="upload_file").classes("w-full"):
                places = {mall["key"]: mall["label"] for mall in list_malls() if mall["desk"] in (API, SHEET)}
                place = ui.select(places, value="shopee" if "shopee" in places else next(iter(places)), label="어느 쇼핑몰의 주문인가요?").classes("w-64")
                box = ui.column()

                def draw():
                    box.clear()
                    with box:
                        self._order_upload(place.value)

                place.on_value_change(draw)
                draw()

    def _order_example(self) -> None:
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[760px] max-w-[96vw] gap-3 rounded-2xl p-6"):
            ui.label("주문 하나를 처리하는 순서").classes("ss-card-title")
            ui.label("지어낸 주문으로 보여 드립니다. 실제로 저장되거나 보내지는 것은 없습니다.").classes("ss-help")
            for number, (title, text, sample) in enumerate((
                    ("주문 가져오기", "새 주문이 주문함에 들어오고 재고가 그만큼 줄어듭니다.", "쿠팡 · 신규 · 싱크대 물막이 1개 · 받는 분 김연습"),
                    ("공급처에 주문서 보내기", "공급처마다 엑셀 주문서가 만들어집니다. 이 파일을 공급처에 보내면 공급처가 손님에게 바로 보냅니다.", "주문키 A1 · 김연습 · 서울시 연습구 연습로 1 · 싱크대 물막이 1개 · 택배사 [빈칸] · 송장번호 [빈칸]"),
                    ("송장 넣기", "공급처가 택배사와 송장번호를 채워 돌려준 파일을 그대로 넣습니다.", "주문키 A1 · CJ대한통운 · 송장번호 1234-0000-0000"),
                    ("보냈다고 알리기", "보내기 직전에 취소된 주문인지 다시 확인하고, 쇼핑몰에 송장번호를 알립니다.", "김연습 님 주문을 보냄으로 바꿨습니다")), 1):
                with ui.column().classes("w-full gap-1 border border-slate-200 rounded-xl p-4"):
                    ui.label(f"{number}. {title}").classes("font-bold text-lg")
                    ui.label(text)
                    ui.label("예: " + sample).classes("bg-slate-100 rounded-lg px-3 py-2 w-full")
            ui.label("새 주문은 보통 하루 두 번, 아침과 공급처 마감 한 시간 전에 확인하면 됩니다. 마감 시각은 공급처에 물어보세요.")
            ui.button("닫기", on_click=dialog.close).props("flat").classes("self-end")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _step(self, title: str, status: str, button: str, action, usable: bool) -> None:
        ui = self.ui
        with ui.element("div").classes("hub-stage flex flex-col gap-2" + ("" if usable else " later")):
            ui.label(title).classes("text-lg font-bold")
            ui.label(status).classes("ss-help grow")
            ui.button(button, on_click=action).props("unelevated no-caps color=primary" + ("" if usable else " disable"))

    def _collect_all(self, connected: list[str], draw):
        async def go():
            problems = []
            for channel in connected:
                try:
                    await to_thread(self.trade.sync, channel)
                except Exception as exc:  # noqa: BLE001 - shown to the operator
                    problems.append(f"{SCOPE_KO[channel]}: {redact_text(exc, limit=300)}")
            self._report("주문을 확인했습니다.", problems)
            draw()
        return go

    def _make_sheets(self, new: list[dict], draw) -> None:
        async def go():
            confirmed = await self._call(self.trade.confirm, [order["order_id"] for order in new]) if new else {"done": 0, "problems": []}
            if confirmed is None:
                draw()
                return
            result = await self._call(self.trade.supplier_sheets)
            draw()
            if result is None:
                return
            problems = confirmed["problems"] + ([f"어떤 상품인지 모르는 주문이 {result['unknown']}건 있습니다. 아래에서 상품을 골라 주세요."] if result["unknown"] else [])
            self._report(f"주문 {result['orders']}건의 주문서 {len(result['files'])}개를 만들었습니다.", problems)
            if result["folder"]:
                self._open_folder(result["folder"])

        self._ask(f"새 주문 {len(new)}건을 확인할까요?" if new else "공급처 주문서를 만들까요?", ["쇼핑몰에 ‘곧 보내겠다’고 알리고, 공급처별로 주문서 엑셀을 만듭니다.",
                  "만든 파일을 공급처에 보내세요. 손님 주소가 들어 있으니 다른 사람에게 보내지 마세요."], "확인하고 만들기", go,
                  warn="확인한 뒤에는 재고가 없어도 보내야 합니다. 공급처 재고가 있는지 먼저 보세요." if new else "")

    def _invoice_dialog(self, draw) -> None:
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label("송장 넣기").classes("ss-card-title")
            ui.label("공급처가 채워 돌려준 주문서나, 택배사 프로그램에서 받은 송장 목록을 넣으세요. 주문번호나 받는 분과 전화번호로 짝을 찾아 줍니다. 한 건씩 넣으려면 주문표에서 [열기]를 누르면 됩니다.").classes("ss-help")
            courier = ui.select({"": "파일에 적혀 있음", **sheets.COURIERS}, value="", label="파일에 택배사가 없으면").classes("w-56")

            async def read(event):
                data, name = await uploaded(event)
                result = await self._call(self.trade.read_invoice_file, data, name, courier.value)
                if result:
                    dialog.close()
                    draw()
                    self._report(f"송장 {result['done']}개를 넣었습니다.", result["problems"])

            ui.upload(label="주문서 파일 고르기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-full")
            ui.button("닫기", on_click=dialog.close).props("flat").classes("self-end")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _ship(self, ready: list[dict], draw) -> None:
        async def go():
            result = await self._call(self.trade.ship, [order["order_id"] for order in ready])
            draw()
            if result:
                self._report(f"{result['done']}건을 보냄으로 바꿨습니다.", result["problems"])

        self._ask(f"송장 {len(ready)}건을 보낼까요?", ["보내기 직전에 취소나 주소 변경이 없는지 쇼핑몰에서 다시 확인합니다.", "취소된 주문은 보내지 않고 알려 드립니다."]
                  + (["엑셀로 주고받는 쇼핑몰의 주문은 여기서만 정리됩니다. 그 쇼핑몰에도 송장번호를 직접 넣어 주세요."]
                     if any(order["channel"] not in CONNECTORS for order in ready) else []),
                  "보내기", go, warn="보낸 송장번호는 이 프로그램에서 고칠 수 없습니다.")

    def _alerts(self, told: list[dict], held: list[dict], names: dict, draw) -> None:
        ui = self.ui
        rows = {order["order_id"]: order for order in [*told, *held]}
        with ui.card().classes("w-full p-6 gap-3 bg-amber-50"):
            ui.label(f"확인할 주문 {len(rows)}건").classes("ss-card-title")
            for order in list(rows.values())[:50]:
                with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                    with ui.column().classes("grow gap-0").style("flex-basis:300px"):
                        ui.label(f"{names.get(order['channel'], order['channel'])} · {order['receiver'] or order['order_no']} · {order['product_name']}").classes("font-semibold")
                        ui.label(order["alert"] or "쇼핑몰에서 상태를 확인해 주세요.")

                    async def seen(_=None, order_id=order["order_id"]):
                        await self._call(store.clear_alert, order_id)
                        draw()

                    async def cancel(_=None, order_id=order["order_id"]):
                        await self._call(store.set_status, [order_id], store.CANCELLED)
                        draw()

                    if order["status"] == store.HOLD:
                        ui.button("취소로 정리", on_click=cancel).props("outline")
                    else:
                        ui.button("확인했어요", on_click=seen).props("outline")

    def _unknown(self, orders: list[dict], names: dict, draw) -> None:
        ui, goods = self.ui, {item["goods_id"]: item["name"] for item in store.list_goods()}
        with ui.card().classes("w-full p-6 gap-3"):
            ui.label("어떤 상품인지 골라 주세요").classes("ss-card-title")
            ui.label("이 프로그램 밖에서 올린 상품의 주문입니다. 한 번만 고르면 기억해 두고, 같은 이름의 주문은 다음부터 자동으로 맞춥니다. "
                     "‘2개 세트’처럼 한 번 주문에 여러 개가 들어가면 개수도 바꿔 주세요.").classes("ss-help")
            same: dict[tuple, list[dict]] = {}
            for order in orders:
                same.setdefault((order["channel"], order["product_name"], order["option_name"]), []).append(order)
            for (channel, product, option), rows in list(same.items())[:30]:
                with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                    ui.label(f"{names.get(channel, channel)} · {product} {option} · 주문 {len(rows)}건").classes("grow").style("flex-basis:260px")
                    chosen = ui.select(goods, label="내 상품", with_input=True).classes("w-64")
                    units = ui.number("한 번에 몇 개", value=1, min=1, max=1000, format="%d").classes("w-28")

                    async def pick(_=None, order_id=rows[0]["order_id"], chosen=chosen, units=units):
                        if not chosen.value:
                            ui.notify("내 상품을 먼저 골라 주세요.", type="warning")
                            return
                        done = await self._call(store.assign_goods, order_id, chosen.value, units=int(units.value or 1))
                        if done:
                            self._report(f"주문 {done}건을 맞췄습니다. 다음부터는 자동으로 맞춥니다.", [])
                            draw()

                    ui.button("맞추기", on_click=pick).props("color=primary unelevated")

    def _trouble(self, names: dict) -> None:
        """Orders that will not go through by themselves."""
        found = orderdesk.exceptions()
        if not found:
            return
        ui, kinds = self.ui, {}
        for row in found:
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1

        async def save():
            path = await self._call(orderdesk.exception_table, found, names)
            if path:
                ui.download(path)

        with ui.expansion(f"그냥 두면 막히는 주문 {len({row['order_id'] for row in found})}건: " + ", ".join(f"{kind} {count}" for kind, count in kinds.items()), icon="report").classes("w-full bg-white rounded-xl").props('header-class="text-weight-bold"'):
            with ui.column().classes("w-full gap-2 p-3"):
                for row in found[:60]:
                    with ui.column().classes("w-full gap-0 border-b border-slate-200 pb-2"):
                        ui.label(f"{row['kind']} · {names.get(row['channel'], row['channel'])} · {row['who'] or row['order_no']} · {row['product']}").classes("font-semibold")
                        ui.label(row["what"])
                ui.button("엑셀로 받기", on_click=save, icon="download").props("outline").classes("self-start")

    def _order_table(self, names: dict, draw) -> None:
        """Every order the program knows: by state, mall, shop and words, to download or to print."""
        ui = self.ui
        view = getattr(self, "_order_view", {"view": "open", "channel": "", "shop": "", "words": ""})
        self._order_view = view
        columns = [{"name": key, "label": label, "field": key, "align": "left", "sortable": True} for key, label in (
            ("day", "주문일"), ("mall", "쇼핑몰"), ("status", "상태"), ("product", "상품"), ("quantity", "수량"), ("receiver", "받는 분"), ("printed", "출력"), ("invoice", "송장"))]
        with ui.card().classes("w-full p-6 gap-3"):
            heading = ui.label("").classes("ss-card-title")
            ui.toggle({key: label for key, (label, _) in orderdesk.VIEWS.items()}, value=view["view"], on_change=lambda event: change(view=event.value)).props("unelevated no-caps toggle-color=primary").classes("flex-wrap")
            with ui.row().classes("w-full items-end gap-3 flex-wrap"):
                used = {order["channel"] for order in store.list_orders(tuple(store.STATUS_KO))}
                ui.select({"": "모든 쇼핑몰", **{key: names.get(key, key) for key in sorted(used)}}, value=view["channel"] if view["channel"] in used else "", label="쇼핑몰", on_change=lambda event: change(channel=event.value)).classes("w-44")
                places = orderdesk.shops()
                if places:
                    ui.select({"": "모든 샵", **{name: name for name in places}}, value=view["shop"] if view["shop"] in places else "", label="나라·샵", on_change=lambda event: change(shop=event.value)).classes("w-36")
                ui.input("찾기", placeholder="이름, 상품, 주문번호, 송장", value=view["words"], on_change=lambda event: change(words=event.value or "")).props("clearable debounce=300").classes("w-64")
            table = ui.table(columns=columns, rows=[], row_key="id", pagination=15, selection="multiple").classes("w-full").props('flat wrap-cells no-data-label="여기에 해당하는 주문이 없습니다" rows-per-page-label="한 번에 보기"')
            table.add_slot("body-cell-invoice", '<q-td :props="props">{{ props.value }} <q-btn outline no-wrap label="열기" @click="() => $parent.$emit(\'invoice\', props.row.id)" /></q-td>')
            table.on("invoice", lambda event: self._one_order(self._orders_now[event.args], draw))
            with ui.row().classes("gap-3 flex-wrap"):
                ui.button("포장지 인쇄", on_click=lambda: self._print(chosen(), names, "slip", change), icon="print").props("color=primary unelevated")
                ui.button("해외 인보이스", on_click=lambda: self._print(chosen(), names, "invoice", change), icon="description").props("outline")
                ui.button("주문 엑셀 받기", on_click=lambda: self._save_orders(orderdesk.export, chosen(), names), icon="download").props("outline")
                ui.button("택배 접수표 받기", on_click=lambda: self._save_orders(orderdesk.courier_table, chosen()), icon="local_shipping").props("outline")
            ui.label("아무것도 고르지 않으면 지금 보이는 주문 모두에 적용합니다. 손님 정보가 든 파일은 다른 사람에게 보내지 마세요.").classes("ss-help")

        def chosen() -> list[dict]:
            return [self._orders_now[row["id"]] for row in table.selected if row["id"] in self._orders_now] or list(self._orders_now.values())

        def change(**values) -> None:
            view.update(values)
            rows = orderdesk.find(view["view"], view["channel"], view["words"], view["shop"])
            self._orders_now = {row["order_id"]: row for row in rows}
            table.selected.clear()
            table.rows = [{"id": row["order_id"], "day": f"{orderdesk.order_day(row):%m-%d}", "mall": f"{names.get(row['channel'], row['channel'])} {row['shop']}".strip(), "status": store.STATUS_KO[row["status"]],
                           "product": f"{row['goods_name'] or row['product_name']} {row['option_name']}".strip(), "quantity": row["quantity"], "receiver": row["receiver"], "printed": "출력함" if row["printed_at"] else "",
                           "invoice": f"{sheets.COURIERS.get(row['courier'], '')} {row['invoice']}".strip()} for row in rows]
            table.update()
            heading.set_text(f"{orderdesk.VIEWS[view['view']][0]} {len(rows)}건")

        change()

    async def _save_orders(self, make, *args) -> None:
        path = await self._call(make, *args)
        if path:
            self.ui.download(path)

    def _print(self, rows: list[dict], names: dict, what: str, again) -> None:
        ui = self.ui
        rows = [row for row in rows if row["status"] in (store.NEW, store.CONFIRMED, store.REQUESTED, store.SHIPPED)]
        if not rows:
            ui.notify("인쇄할 주문이 없습니다.", type="warning")
            return
        try:
            page = orderdesk.slips(rows, names, self.trade.licences()) if what == "slip" else orderdesk.commercial_invoices(rows, self.trade.licences())
        except ValueError as exc:
            self._error(exc)
            return
        path = orderdesk.save_page(page, "포장지" if what == "slip" else "인보이스")
        printed = sum(1 for row in rows if row["printed_at"])
        dialog, card = self._window_dialog("인쇄할 종이가 준비됐습니다", 560)
        with card:
            ui.label(f"주문 {len(rows)}건입니다." + (f" 이 가운데 {printed}건은 전에 출력했습니다. 두 번 보내지 않게 확인하세요." if printed and what == "slip" else ""))
            ui.link("새 창에서 열기", f"/print/{path.name}", new_tab=True).classes("text-lg font-bold")
            ui.label("새 창에서 [인쇄하기]를 누르세요. 끝나면 아래를 눌러 표시해 두면 다시 뽑는 실수를 막습니다.").classes("ss-help")

            async def done():
                await self._call(store.mark_printed, [row["order_id"] for row in rows])
                dialog.close()
                again()

            with ui.row().classes("w-full justify-end gap-3"):
                ui.button("닫기", on_click=dialog.close).props("flat")
                if what == "slip":
                    ui.button("출력했어요", on_click=done, icon="done").props("color=primary unelevated")

    def _order_rules(self, names: dict, draw) -> None:
        """What runs by itself, switched on by the operator, and the matches it has learned."""
        ui, rules, told = self.ui, orderdesk.auto_rules(), store.cache_get("orders:auto_result", {})
        with ui.expansion("자동으로 처리하기", icon="autorenew").classes("w-full bg-white rounded-xl").props('header-class="text-weight-bold"'):
            with ui.column().classes("w-full gap-3 p-3"):
                if told:
                    ui.label(f"마지막 자동 처리: {told['when']} · {told['text']}").classes("bg-blue-50 rounded-xl p-3 w-full")
                    if told.get("folder"):
                        ui.button("만든 주문서 폴더 열기", on_click=lambda: self._open_folder(told["folder"]), icon="folder_open").props("outline").classes("self-start")
                switch = ui.switch("날마다 한 번, 문제없는 새 주문을 확인하고 공급처 주문서까지 만들기", value=rules["auto_confirm"])
                with ui.row().classes("gap-4 flex-wrap"):
                    hour = ui.number("몇 시에 (0~23)", value=rules["auto_hour"], min=0, max=23, format="%d").classes("w-36")
                    most = ui.number("이 금액보다 큰 주문은 직접 보기 (원)", value=rules["auto_most"], min=1, step=10000, format="%d").classes("w-72")
                ui.label("모르는 상품, 재고가 모자란 상품, 손해 보는 주문, 취소 요청이 있는 주문은 건드리지 않습니다. 프로그램이 켜져 있어야 하고, 공급처에 보내는 일은 직접 하셔야 합니다.").classes("ss-help")

                async def save():
                    try:
                        values = orderdesk.check_rules(switch.value, hour.value, most.value)
                    except ValueError as exc:
                        self._error(exc)
                        return
                    if not values["auto_confirm"]:
                        self.trade.save_settings("seller", values)
                        ui.notify("저장했습니다. 자동 확인은 꺼져 있습니다.", type="positive")
                        return

                    async def go():
                        self.trade.save_settings("seller", values)
                        ui.notify(f"저장했습니다. 날마다 {values['auto_hour']}시쯤 처리합니다.", type="positive")

                    self._ask("자동 확인을 켤까요?", [f"날마다 {values['auto_hour']}시가 지나면 문제없는 새 주문을 쇼핑몰에 ‘곧 보내겠다’고 알립니다.", "공급처 주문서 엑셀을 만들어 둡니다."], "켜기", go, warn="확인한 주문은 꼭 보내야 합니다. 공급처 재고를 날마다 맞춰 두세요.")

                ui.button("저장", on_click=save, icon="save").props("color=primary unelevated").classes("self-start")
                matches = store.list_matches()
                if matches:
                    ui.label(f"기억해 둔 상품 짝 {len(matches)}개").classes("font-bold pt-2")
                    for row in matches[:50]:
                        with ui.row().classes("w-full items-center gap-3 border-b border-slate-200 py-1"):
                            ui.label(f"{names.get(row['channel'], row['channel'])} · {row['product_name']} {row['option_name']}").classes("grow")
                            ui.label(f"{row['goods_name']} {row['units']}개")

                            async def forget(_=None, row=row):
                                await self._call(store.forget_match, row["channel"], row["product_name"], row["option_name"])
                                draw()

                            ui.button("잊기", on_click=forget).props("flat dense")

    def _one_order(self, order: dict, draw) -> None:
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[460px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label(f"{order['receiver'] or order['order_no']}님 주문").classes("ss-card-title")
            ui.label(f"{order['goods_name'] or order['product_name']} {order['option_name']} · {order['quantity']}개" + (f" (보낼 것 {order['quantity'] * order['units']}개)" if order["units"] > 1 else ""))
            ui.label(f"{store.STATUS_KO[order['status']]} · {orderdesk.money(order)} · 주문번호 {order['order_no']}").classes("ss-help")
            if order["request_note"]:
                ui.label(f"배송 메시지: {order['request_note']}")
            can = order["status"] in (store.CONFIRMED, store.REQUESTED)
            ui.label(f"{order['address']} · {order['phone']}").classes("ss-help")
            if can:
                courier = ui.select(sheets.COURIERS, value=order["courier"] or "CJGLS", label="택배사").classes("w-full")
                number = ui.input("송장번호", value=order["invoice"]).classes("w-full")
            elif order["invoice"]:
                ui.label(f"송장 {sheets.COURIERS.get(order['courier'], '')} {order['invoice']}")
            elif order["status"] in store.OPEN:
                ui.label("주문을 확인한 뒤에 송장번호를 넣을 수 있습니다.").classes("ss-help")

            async def save():
                try:
                    store.set_invoice(order["order_id"], courier.value, number.value or "")
                except ValueError as exc:
                    self._error(exc)
                    return
                dialog.close()
                draw()

            def cancel():
                paid_back = order["group_id"] is not None  # group buyers paid the operator directly

                async def go():
                    await self._call(store.set_status, [order["order_id"]], store.REFUND if paid_back else store.CANCELLED)
                    dialog.close()
                    draw()

                self._ask("이 주문을 취소로 정리할까요?", ["재고 수를 되돌립니다. 공급처에 이미 넘겼다면 보내지 말라고 따로 알려 주세요.",
                          "환불할 사람 목록에 올라갑니다. 돈은 직접 돌려주셔야 합니다." if paid_back else "쇼핑몰의 취소 처리는 그 쇼핑몰에서 따로 해야 합니다."], "취소로 정리", go)

            with ui.row().classes("w-full justify-end"):
                ui.button("손님 답변 만들기", on_click=lambda: ui.navigate.to(f"/promo?part=ask&order={order['order_id']}"), icon="support_agent").props("flat")
                if order["channel"] not in CONNECTORS and order["status"] in store.OPEN:
                    ui.button("취소로 정리", on_click=cancel).props("flat color=negative")
                ui.button("닫기", on_click=dialog.close).props("flat")
                if can:
                    ui.button("저장", on_click=save).props("color=primary unelevated")
        dialog.on("hide", dialog.delete)
        dialog.open()
