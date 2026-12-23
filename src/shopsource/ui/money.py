"""정산과 세금: sales of a period, what the malls paid, VAT and the zero-rate list.

Only drawing happens here; the sums live in ``trade.ledger``.
"""
from __future__ import annotations

from datetime import date

from ..channels import list_malls
from ..trade import ledger, orderdesk
from .trade import uploaded, won

CARD = "w-full p-6 gap-4"
PARTS = {"sales": "판매 성적", "paid": "정산 맞춰 보기", "tax": "부가세 미리 보기", "abroad": "해외 판매 자료", "sum": "마진 계산기"}


def _signed(value) -> str:
    return f"{value:,.0f}원"


class MoneyScreens:
    """Mixed into the hub; uses its ``ui``, ``_steady``, ``_title``, ``_call``, ``_error`` and ``_report``."""

    def money(self) -> None:
        ui = self.ui
        self._steady()
        self._title("정산과 세금", "판 돈에서 무엇이 빠지고 얼마가 남는지 봅니다. 보냄으로 바꾼 주문으로 계산합니다.")
        self._names = {mall["key"]: mall["label"] for mall in list_malls()}
        chosen = ui.toggle(PARTS, value="sales", on_change=lambda event: draw(event.value)).props("unelevated no-caps toggle-color=primary").classes("flex-wrap bg-white")
        board = ui.column().classes("w-full gap-5")

        def draw(part: str) -> None:
            board.clear()
            with board:
                getattr(self, f"_money_{part}")()

        self._money_open = lambda part: chosen.set_value(part)
        draw("sales")

    def _figures(self, rows) -> None:
        ui = self.ui
        with ui.element("div").classes("w-full grid grid-cols-2 sm:grid-cols-4 gap-3"):
            for label, value, note in rows:
                with ui.column().classes("gap-0 bg-slate-100 rounded-xl p-4"):
                    ui.label(label).classes("ss-help")
                    ui.label(value).classes("hub-figure" + (" text-red-800" if value.startswith("-") else ""))
                    ui.label(note).classes("ss-help")

    def _plain_table(self, headings, rows, empty: str = "") -> None:
        ui = self.ui
        if not rows:
            ui.label(empty)
            return
        columns = [{"name": str(number), "label": label, "field": str(number), "align": "left" if number == 0 else "right", "sortable": False} for number, label in enumerate(headings)]
        ui.table(columns=columns, rows=[{"id": key, **{str(number): value for number, value in enumerate(row)}} for key, row in enumerate(rows)], row_key="id", pagination=10).classes("w-full").props(
            'flat wrap-cells rows-per-page-label="한 번에 보기"')

    def _month_choice(self, draw):
        months = {offset: f"{orderdesk.month(offset)[0]:%Y년 %m월}" for offset in range(0, -13, -1)}
        return self.ui.select(months, value=0, label="어느 달", on_change=lambda event: draw(event.value)).classes("w-48")

    # ---- sales -------------------------------------------------------------------------------------------------

    def _money_sales(self) -> None:
        ui = self.ui
        with ui.card().classes(CARD):
            top = ui.row().classes("w-full items-end gap-3 flex-wrap")
            box = ui.column().classes("w-full gap-4")

        def draw(offset: int = 0) -> None:
            start, end = orderdesk.month(offset)
            data, before = ledger.report(start, end), ledger.report(*orderdesk.month(offset - 1))["total"]
            total = data["total"]
            box.clear()
            with box:
                if not data["rows"]:
                    ui.label("이 달에 보낸 주문이 아직 없습니다.").classes("text-lg font-bold")
                    ui.label("주문함에서 송장을 넣고 보냄으로 바꾸면 여기에 자동으로 쌓입니다. 그 전에는 [마진 계산기]로 상품값부터 확인해 보세요.")
                    with ui.row().classes("gap-3 flex-wrap"):
                        ui.button("마진 계산기 열기", on_click=lambda: self._money_open("sum"), icon="calculate").props("color=primary unelevated")
                        ui.button("주문함으로 가기", on_click=lambda: ui.navigate.to("/orders"), icon="local_shipping").props("outline")
                    return
                change = f"지난달 {_signed(before['left'])}" if before["orders"] else "광고비와 세금은 빼기 전"
                self._figures((("판 돈", _signed(total["sale"]), f"{total['orders']}건"), ("받을 돈", _signed(total["got"]), "수수료를 뺀 돈"), ("상품값과 배송비", _signed(total["spent"]), "공급처에 낸 돈"), ("남는 돈", _signed(total["left"]), change)))
                if data["unknown"]:
                    ui.label(f"어떤 상품인지 모르거나 금액이 없는 주문이 {data['unknown']}건 있어 실제와 다를 수 있습니다.").classes("text-amber-900")
                if data["advice"]:
                    with ui.column().classes("w-full gap-1 bg-blue-50 rounded-xl p-4"):
                        ui.label("이번 달에 볼 것").classes("font-bold")
                        for line in data["advice"]:
                            ui.label("• " + line)
                most = max(data["days"].values()) or 1
                ui.label("날마다 판 돈").classes("font-bold")
                with ui.element("div").classes("w-full flex items-end gap-1").style("height:120px").props('role=img aria-label="날마다 판 돈 막대그래프"'):
                    for day, value in data["days"].items():
                        with ui.element("div").classes("flex-1 bg-blue-600 rounded-t").style(f"height:{max(3, value / most * 100):.0f}%;max-width:44px"):
                            ui.tooltip(f"{int(day[8:])}일 {value:,}원")
                ui.label(f"{next(iter(data['days']))[5:].replace('-', '월 ')}일부터 {list(data['days'])[-1][5:].replace('-', '월 ')}일까지, 가장 많이 판 날 {most:,}원").classes("ss-help")
                heads = ("이름", "주문", "판 돈", "받을 돈", "상품값과 배송비", "남는 돈")
                line = lambda row, name: (name, f"{row['orders']}건", _signed(row["sale"]), _signed(row["got"]), _signed(row["spent"]), _signed(row["left"]))
                ui.label("쇼핑몰마다").classes("font-bold")
                self._plain_table(heads, [line(row, self._names.get(row["name"], row["name"])) for row in data["malls"]])
                ui.label("상품마다 (많이 남긴 순서)").classes("font-bold")
                self._plain_table(heads, [line(row, row["name"]) for row in data["goods"]])

        async def save():
            path = await self._call(ledger.book, *orderdesk.month(choice.value), self._names)
            if path:
                ui.download(path)

        with top:
            choice = self._month_choice(draw)
            ui.button("엑셀로 받기", on_click=save, icon="download").props("outline")
        draw()

    # ---- settlements ----------------------------------------------------------------------------------------------

    def _money_paid(self) -> None:
        ui = self.ui
        malls = {key: label for key, label in self._names.items() if key not in ("ai_group", "health", "beauty", "farm", "shopify")}
        with ui.card().classes(CARD):
            ui.label("쇼핑몰이 제대로 줬는지 맞춰 보기").classes("ss-card-title")
            ui.label("쇼핑몰의 정산 화면에서 받은 엑셀을 넣으세요. 주문번호로 짝을 찾아, 아직 안 들어온 돈과 예상보다 적게 들어온 돈을 알려 줍니다.")
            place = ui.select(malls, value=next(iter(malls)), label="쇼핑몰", on_change=lambda _: draw()).classes("w-56")

            async def read(event):
                data, name = await uploaded(event)
                rows = await self._call(ledger.read_settlements, data, name)
                if rows is None:
                    return
                count = await self._call(ledger.save_settlements, place.value, rows)
                if count is not None:
                    ui.notify(f"주문 {count}건의 정산을 읽었습니다.", type="positive")
                    draw()

            ui.upload(label="정산 파일 고르기", on_upload=read, auto_upload=True).props('accept=".xlsx,.csv" flat bordered').classes("w-72")
            ui.label("같은 파일을 다시 넣어도 겹치지 않습니다. 파일에는 주문번호와 정산금액 칸이 있어야 합니다.").classes("ss-help")
        box = ui.column().classes("w-full gap-5")

        def draw() -> None:
            data = ledger.compare(place.value)
            box.clear()
            with box, ui.card().classes(CARD):
                if not data["read"]:
                    ui.label("아직 넣은 정산 파일이 없습니다.").classes("font-bold")
                    ui.label(f"보낸 주문 {len(data['unpaid'])}건이 정산을 기다립니다." if data["unpaid"] else "보낸 주문도 아직 없습니다.")
                    return
                self._figures((("들어온 돈", f"{data['paid']:,.0f}", f"주문 {data['read']}건"), ("맞는 주문", f"{data['fine']}건", "예상과 같습니다"), ("적게 들어온 주문", f"{len(data['short'])}건", "아래에서 확인"), ("안 들어온 주문", f"{len(data['unpaid'])}건", "정산일을 확인")))
                if data["real_percent"] is not None:
                    ui.label(f"실제로 뗀 수수료는 {data['real_percent']}%입니다. 가격 규칙에는 {data['percent']:g}%로 적혀 있습니다." + (" 규칙을 실제 값으로 고치세요." if abs(data["real_percent"] - data["percent"]) >= 1 else "")).classes("bg-blue-50 rounded-xl p-4 w-full")
                if data["short"]:
                    ui.label("적게 들어온 주문").classes("font-bold")
                    self._plain_table(("상품", "주문번호", "예상", "들어온 돈", "차이"), [(row["product"], row["order_no"], f"{row['expected']:,.0f}", f"{row['paid']:,.0f}", f"{row['gap']:,.0f}") for row in data["short"]])
                    ui.label("행사 할인, 광고비, 반품 배송비를 뺐을 수 있습니다. 이유를 모르면 주문번호를 쇼핑몰 고객센터에 물어보세요.").classes("ss-help")
                if data["unpaid"]:
                    ui.label("아직 안 들어온 주문").classes("font-bold")
                    self._plain_table(("상품", "주문번호", "주문일", "예상"), [(row["product"], row["order_no"], str(row["day"]), f"{row['expected']:,.0f}") for row in data["unpaid"]])
                if data["strange"]:
                    ui.label(f"정산에는 있는데 주문함에 없는 주문이 {len(data['strange'])}건 있습니다: {', '.join(data['strange'][:8])}").classes("text-amber-900")

        draw()

    # ---- VAT ---------------------------------------------------------------------------------------------------------

    def _money_tax(self) -> None:
        ui = self.ui
        saved = self.trade.settings("seller").get("tax_kind", "GENERAL")
        with ui.card().classes(CARD):
            ui.label("부가세로 떼어 둘 돈").classes("ss-card-title")
            ui.label("미리 돈을 떼어 두기 위한 어림셈입니다. 신고 금액이 아니니 신고 전에는 홈택스나 세무사에게 확인하세요.").classes("text-amber-900")
            with ui.row().classes("gap-4 flex-wrap items-end"):
                kind = ui.select(ledger.KINDS, value=saved, label="내 과세 유형", on_change=lambda event: change(event.value)).classes("w-48")
                periods = {}
                for offset in (0, -1, -2):
                    start, end, due = ledger.half(offset=offset)
                    periods[offset] = f"{start.year}년 {'상반기' if start.month == 1 else '하반기'}"
                when = ui.select(periods, value=0, label="기간", on_change=lambda _: draw()).classes("w-48")
            box = ui.column().classes("w-full gap-3")
        with ui.card().classes(CARD):
            ui.label("사업에 쓴 돈 적기").classes("ss-card-title")
            ui.label("세금계산서나 사업자 카드로 산 것은 부가세를 돌려받을 수 있습니다. 공급처 상품값, 포장재, 광고비를 적으세요.")
            with ui.row().classes("w-full gap-3 items-end flex-wrap"):
                day = ui.input("날짜", value=str(date.today())).props("type=date").classes("w-40")
                what = ui.input("무엇에 썼나요?", placeholder="예: 도매매 상품값").classes("w-60")
                amount = ui.number("쓴 돈 (부가세 포함, 원)", min=0, format="%d").classes("w-48")
                proof = ui.select(ledger.PROOF, value="TAX", label="증빙").classes("w-48")
                has_vat = ui.checkbox("부가세가 들어 있음", value=True)

                async def add():
                    if await self._call(ledger.add_spending, day.value, what.value or "", amount.value, proof.value, has_vat.value):
                        what.value, amount.value = "", None
                        draw()

                ui.button("적기", on_click=add, icon="add").props("color=primary unelevated")
            spent_box = ui.column().classes("w-full gap-1")

        def change(value) -> None:
            self.trade.save_settings("seller", {"tax_kind": value})
            draw()

        def draw() -> None:
            start, end, due = ledger.half(offset=when.value)
            yearly = kind.value == "SIMPLE"
            if yearly:
                start, end, due = date(start.year, 1, 1), date(start.year, 12, 31), date(start.year + 1, 1, 25)
            data = ledger.vat(start, end, kind.value)
            box.clear()
            with box:
                self._figures((("국내에서 판 돈", _signed(data["taxed"]), "부가세가 든 상품"), ("받은 부가세", _signed(data["out"]), "손님에게서"), ("뺄 부가세", _signed(data["in"]), "내가 산 것에서"),
                               ("떼어 둘 돈" if data["due"] >= 0 else "돌려받을 수 있는 돈", _signed(abs(data["due"])), f"{due:%Y년 %m월 %d일}까지 신고")))
                ui.label("신고하는 날이 쉬는 날이면 다음 평일로 미뤄집니다." + (" 간이과세자는 한 해에 한 번, 1월에 신고합니다. 계산에는 소매업 부가가치율 15%와 매입액의 0.5% 공제를 썼습니다." if yearly else " 반기마다 한 번 신고하고, 4월과 10월에는 미리 내라는 고지서가 올 수 있습니다.")).classes("ss-help")
                if data["small"]:
                    ui.label("한 해에 판 돈이 4,800만 원보다 적은 간이과세자는 부가세를 내지 않는다고 안내합니다. 그래도 신고는 해야 합니다.")
                if data["free"]:
                    ui.label(f"면세 상품 {data['free']:,}원은 부가세 계산에서 뺐습니다.")
                if data["zero"]:
                    ui.label(f"해외에 판 {data['zero']:,}원은 0%로 계산했습니다. 증빙이 있어야 하니 [해외 판매 자료]를 함께 준비하세요.")
                if data["lost"]:
                    ui.label(f"증빙이 없어 돌려받지 못하는 부가세가 약 {data['lost']:,}원입니다. 다음부터는 세금계산서나 사업자 카드로 사세요.").classes("text-amber-900")
            rows = ledger.spending(start, end)
            spent_box.clear()
            with spent_box:
                if not rows:
                    ui.label("이 기간에 적은 것이 없습니다.").classes("ss-help")
                for row in rows[:100]:
                    with ui.row().classes("w-full items-center gap-3 border-b border-slate-200 py-1"):
                        ui.label(row["spent_on"][5:].replace("-", "월 ") + "일").classes("ss-help")
                        ui.label(row["what"]).classes("grow")
                        ui.label(f"{row['amount']:,}원 · {ledger.PROOF[row['proof']]}")

                        async def drop(_=None, number=row["spend_id"]):
                            await self._call(ledger.drop_spending, number)
                            draw()

                        ui.button("지우기", on_click=drop).props("flat dense")

        draw()

    # ---- sales abroad ----------------------------------------------------------------------------------------------------

    def _money_abroad(self) -> None:
        ui = self.ui
        with ui.card().classes(CARD):
            ui.label("영세율 신고에 쓸 해외 판매 자료").classes("ss-card-title")
            ui.label("해외 손님에게 직접 보낸 상품은 부가세가 0%가 될 수 있고, 살 때 낸 부가세를 돌려받을 수 있습니다. 대신 증빙을 내야 합니다.")
            top = ui.row().classes("w-full items-end gap-3 flex-wrap")
            box = ui.column().classes("w-full gap-3")
            with ui.expansion("함께 준비할 서류", icon="folder").classes("w-full"):
                for line in ("수출실적명세서: 아래 엑셀의 내용을 홈택스에 옮겨 적습니다.", "보냈다는 증빙: 우체국 소포수령증, 특송업체의 발송 확인, 간이수출신고 내역 가운데 하나", "돈을 받았다는 증빙: 외화입금증명서나 정산 내역",
                             "환율: 물건을 실제로 실은 날의 기준환율로 바꾸라고 안내합니다. 접수한 날과 다를 수 있습니다.", "빠뜨리면 판 금액의 0.5%를 가산세로 낼 수 있다고 안내합니다. 쇼핑몰이 대신 파는 방식이면 다르게 볼 수 있으니 세무사에게 물어보세요."):
                    ui.label("• " + line)
                for name, address in ledger.SOURCES:
                    ui.link(name, address, new_tab=True)

        def draw(offset: int = 0) -> None:
            rows = ledger.zero_rows(*orderdesk.month(offset))
            box.clear()
            with box:
                if not rows:
                    ui.label("이 달에 해외로 보낸 주문이 없습니다.").classes("font-bold")
                    ui.label("쇼피나 큐텐 주문 파일을 넣고 보냄으로 바꾸면 여기에 모입니다.")
                    return
                self._plain_table(("상품", "보낸 날", "쇼핑몰", "주문번호", "해외 금액", "환율", "원화"), [
                    (row["goods_name"] or row["product_name"], str(row["sent_on"]), self._names.get(row["channel"], row["channel"]), row["order_no"], orderdesk.money(row) if row["currency"] != "KRW" else "", f"{row['rate']:,.2f}" if row["rate"] else "없음", _signed(row["amount"])) for row in rows])
                ui.label(f"모두 {sum(row['amount'] for row in rows):,}원").classes("text-lg font-bold")
                money = sorted({row["currency"] for row in rows if row["currency"] != "KRW"})
                if money:
                    with ui.row().classes("gap-3 items-end flex-wrap"):
                        days = sorted({str(row["sent_on"]) for row in rows})
                        day = ui.select(days, value=days[-1], label="보낸 날").classes("w-40")
                        currency = ui.select(money, value=money[0], label="통화").classes("w-28")
                        rate = ui.number("그날 환율 (1단위당 원)", min=0, step=0.01).classes("w-52")

                        async def fix():
                            chosen = [row["order_id"] for row in rows if str(row["sent_on"]) == day.value and row["currency"] == currency.value]
                            if not chosen:
                                ui.notify("그날 그 통화로 받은 주문이 없습니다.", type="warning")
                                return
                            if await self._call(ledger.set_rate, chosen, rate.value or 0) is not None:
                                ui.notify("환율을 고쳤습니다.", type="positive")
                                draw(offset)

                        ui.button("이 날 환율 고치기", on_click=fix).props("outline")

        async def save():
            path = await self._call(ledger.zero_table, *orderdesk.month(choice.value), self._names)
            if path:
                ui.download(path)

        with top:
            choice = self._month_choice(draw)
            ui.button("엑셀로 받기", on_click=save, icon="download").props("color=primary unelevated")
        draw()

    # ---- one sale ---------------------------------------------------------------------------------------------------------

    def _money_sum(self) -> None:
        ui = self.ui
        malls = {key: label for key, label in self._names.items() if key not in ("ai_group", "health", "beauty", "farm")}
        with ui.card().classes(CARD):
            ui.label("이 값에 팔면 얼마가 남을까요?").classes("ss-card-title")
            fields = {}
            with ui.element("div").classes("w-full grid grid-cols-1 sm:grid-cols-3 gap-3"):
                place = ui.select(malls, value="smartstore" if "smartstore" in malls else next(iter(malls)), label="쇼핑몰")
                for key, label, value in (("price", "판매가 (원)", 19900), ("cost", "공급가 (원)", 9000), ("ship", "배송비 (원)", 3000), ("ads", "한 개 팔 때 광고비 (원)", 0), ("want", "남기고 싶은 비율 (%)", 20)):
                    fields[key] = ui.number(label, value=value, min=0, format="%d")
                fields["fee"] = ui.number("수수료 (%)", value=ledger.fee_percent(place.value)[0], min=0, step=0.1)
            vat = ui.checkbox("부가세가 있는 상품이고 나는 일반과세 사업자", value=True)
            box = ui.column().classes("w-full gap-3")

        def draw(_=None) -> None:
            box.clear()
            value = {key: float(item.value or 0) for key, item in fields.items()}
            with box:
                try:
                    data = ledger.margin(value["price"], value["cost"], value["ship"], value["fee"], ads=value["ads"], vat=vat.value)
                    least = ledger.lowest_price(value["cost"], value["ship"], value["fee"], value["want"], ads=value["ads"], vat=vat.value)
                except ValueError as exc:
                    ui.label(str(exc)).classes("text-red-800")
                    return
                self._figures((("한 개 팔면 남는 돈", _signed(data["left"]), f"판매가의 {data['share']}%"), ("수수료", _signed(data["fee"]), f"{value['fee']:g}%"), ("부가세", _signed(data["vat"]), "떼어 둘 돈"), ("이만큼은 받아야", _signed(least), f"{value['want']:g}%를 남기려면")))
                if data["left"] <= 0:
                    ui.label("팔수록 손해입니다. 판매가를 올리거나 두 개 묶음으로 팔아 배송비를 나누세요.").classes("text-red-800 font-bold")
                two = ledger.margin(value["price"] * 2 * .95, value["cost"] * 2, value["ship"], value["fee"], ads=value["ads"], vat=vat.value)
                if value["price"]:
                    ui.label(f"두 개를 묶어 5% 싸게 {won(value['price'] * 2 * .95)}에 팔면 한 번에 {_signed(two['left'])}이 남습니다.").classes("bg-blue-50 rounded-xl p-4 w-full")

        def fee(_=None) -> None:
            fields["fee"].value = ledger.fee_percent(place.value)[0]
            vat.value = place.value not in orderdesk.ABROAD
            draw()

        place.on_value_change(fee)
        for item in (*fields.values(), vat):
            item.on_value_change(draw)
        draw()
        ui.label("수수료는 가격 규칙에 저장한 값이고, 저장하지 않았으면 시작 값입니다. 상품 분류마다 다르니 쇼핑몰의 판매자 화면에서 확인하세요.").classes("ss-help")
