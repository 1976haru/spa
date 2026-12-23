"""The shopping street: one equal storefront per mall, and one page per mall.

Every mall in ``channels.CHANNELS`` gets the same storefront, menu entry and four-stage page,
so adding a mall there is enough to make it appear everywhere.
"""
from __future__ import annotations

import asyncio
import json
from urllib.parse import quote
from dataclasses import dataclass

from ..autopilot import COLLECTING, NEEDS_USER, UPLOAD_NEEDED
from ..channels import API, BROKER, CONSIGN, DEFAULT_CHANNEL, GROUP, add_mall, addable_malls, list_malls, remove_mall
from ..db import connect
from ..pricing import get_policy
from ..trade import abroad, broker, customers
from ..trade import store as trade_store
from ..trade.guides import WORDS, in_order, rows
from .broker import BrokerScreens
from .collect import CollectScreens
from .design import DesignScreens
from .make import MakeScreens
from .easy import EasyScreens, duration_text, is_reference
from .money import MoneyScreens
from .promo import PromoScreens
from .trade import KIND_OF, TradeScreens
from .v2_service import list_stores
from .workshop import WorkshopScreens

HUB_CSS = """
<style>
:root { --ink:#1b2430; --muted:#516074; --line:#d9e0e8; --page:#edf1f5; }
body { color:var(--ink); font-family:Pretendard,'Pretendard Variable','Malgun Gothic','Apple SD Gothic Neo',Roboto,sans-serif; word-break:keep-all; }
.hub-page { background:var(--page) !important; }
.hub-brand { font-size:21px; font-weight:800; letter-spacing:-.02em; color:var(--ink); }
.hub-nav { display:flex; align-items:center; gap:12px; width:100%; min-height:42px; padding:6px 14px; border-radius:10px;
  color:var(--ink) !important; text-decoration:none !important; font-weight:600; }
.hub-nav:hover { background:#f1f4f8; }
.hub-nav.on { background:#e4eaf1; }
.hub-dot { width:14px; height:14px; border-radius:4px; background:var(--mall); flex:none; }
.hub-street { display:grid; width:100%; gap:26px 22px; grid-template-columns:repeat(auto-fill,minmax(196px,1fr)); }
.hub-shop { display:flex; flex-direction:column; min-height:268px; background:#fff; border-radius:6px 6px 14px 14px;
  color:var(--ink) !important; text-decoration:none !important; box-shadow:0 1px 2px rgba(27,36,48,.10),0 10px 22px -14px rgba(27,36,48,.35);
  transition:transform .16s ease, box-shadow .16s ease; }
.hub-shop:hover { transform:translateY(-4px); box-shadow:0 2px 4px rgba(27,36,48,.12),0 20px 30px -16px rgba(27,36,48,.45); }
.hub-awning { height:44px; border-radius:6px 6px 0 0;
  background:repeating-linear-gradient(90deg,var(--mall) 0 26px,color-mix(in srgb,var(--mall) 16%,#fff) 26px 52px);
  -webkit-mask:linear-gradient(#000 0 0) top/100% calc(100% - 12px) no-repeat, radial-gradient(13px at 50% 0,#000 96%,transparent) bottom left/26px 13px repeat-x;
  mask:linear-gradient(#000 0 0) top/100% calc(100% - 12px) no-repeat, radial-gradient(13px at 50% 0,#000 96%,transparent) bottom left/26px 13px repeat-x;
  filter:drop-shadow(0 2px 1px rgba(27,36,48,.18)); }
.hub-shop-body { display:flex; flex-direction:column; gap:10px; padding:14px 18px 18px; flex:1; }
.hub-shop-name { font-size:20px; font-weight:800; letter-spacing:-.02em; line-height:1.3; }
.hub-window { flex:1; display:flex; flex-direction:column; justify-content:center; gap:2px; min-height:82px; padding:12px 14px; border-radius:8px;
  background:color-mix(in srgb,var(--mall) 9%,#fff); }
.hub-window.shut { background:repeating-linear-gradient(180deg,#eef1f5 0 9px,#e1e6ec 9px 11px); align-items:center; }
.hub-sign { background:#fff; border:1px solid var(--line); border-radius:6px; padding:5px 12px; font-weight:700; font-size:15px; white-space:nowrap; }
.hub-figure { font-size:26px; font-weight:800; line-height:1.15; font-variant-numeric:tabular-nums; }
.hub-door { color:var(--mall); font-weight:700; }
.hub-lot { align-items:center; justify-content:center; gap:10px; padding:24px; text-align:center; background:transparent; box-shadow:none;
  border:2px dashed #a9b6c5; border-radius:14px; cursor:pointer; width:100%; font:inherit; min-height:268px; display:flex; flex-direction:column; }
.hub-lot:hover { background:#fff; }
.hub-next { width:100%; display:flex; align-items:center; gap:18px 28px; flex-wrap:wrap; padding:26px 30px; border-radius:16px; background:var(--ink); color:#fff; }
.hub-next-title { font-size:27px; font-weight:800; letter-spacing:-.02em; line-height:1.3; }
.hub-next-help { color:#c6d0dc; font-size:16px; }
.hub-next .q-btn { background:#ffd84d !important; color:#1b2430 !important; font-weight:800; font-size:18px !important; min-height:56px; padding:0 26px; border-radius:12px; }
.hub-head { width:100%; background:#fff; border-radius:6px 6px 16px 16px; }
.hub-stages { display:grid; width:100%; gap:12px; grid-template-columns:repeat(4,minmax(0,1fr)); }
@media (max-width:760px) { .hub-stages { grid-template-columns:repeat(2,minmax(0,1fr)); } }
.hub-stage { background:#fff; border-radius:12px; padding:16px 18px; border-top:4px solid var(--mall); }
.desk-spot { height:0; margin-bottom:-24px; scroll-margin-top:80px; }
.hub-stage.later { border-top-color:#b9c4d0; }
.hub-tab { padding:10px 16px; border-radius:10px; font-weight:700; color:var(--ink) !important; text-decoration:none !important; background:#fff; }
.hub-tab.on { background:var(--mall); color:#fff !important; }
.hub-plain .q-card { box-shadow:none; border:1px solid var(--line); border-radius:14px; }
.design-studio { display:grid; width:100%; gap:18px; grid-template-columns:340px minmax(0,1fr); align-items:start; }
.design-panel { min-width:0; }
.design-window { width:100%; height:760px; background:#fff; border:1px solid var(--line); border-radius:12px; overflow:hidden; container-type:inline-size; }
.design-window iframe { border:0; display:block; width:1240px; --fit:tan(atan2(100cqw,1240px)); height:calc(760px / var(--fit)); transform:scale(var(--fit)); transform-origin:0 0; }
.design-window.phone { width:390px; max-width:100%; margin-inline:auto; }
.design-window.phone iframe { width:100% !important; height:100% !important; transform:none !important; }
.design-look { text-align:left; background:#fff; border:2px solid var(--line); border-radius:10px; padding:8px; cursor:pointer; font:inherit; color:inherit; }
.design-look[aria-pressed=true] { border-color:#2563eb; background:#eff5ff; }
.design-swatch { display:flex; gap:6px; align-items:end; height:46px; padding:8px; border-radius:6px; border:1px solid var(--line); margin-bottom:6px; }
.design-swatch i { width:22px; height:22px; border-radius:50%; } .design-swatch i:first-child { height:28px; border-radius:4px; flex:1; }
@media (max-width:1020px) { .design-studio { grid-template-columns:minmax(0,1fr); } .design-panel { order:2; } }
.make-steps { display:flex; gap:8px; width:100%; overflow-x:auto; padding-bottom:4px; }
.make-step { flex:1 0 auto; display:flex; align-items:center; gap:8px; justify-content:center; background:#fff; border:1px solid var(--line); border-radius:999px; padding:10px 14px; font:inherit; font-weight:600; color:#475569; cursor:pointer; }
.make-step:disabled { opacity:.55; cursor:default; } .make-step.now { background:#2563eb; border-color:#2563eb; color:#fff; } .make-step.done { color:#166534; }
.make-number { font-variant-numeric:tabular-nums; }
.make-body { display:grid; width:100%; gap:18px; grid-template-columns:minmax(0,1fr) 290px; align-items:start; }
.make-shop { width:390px; max-width:100%; margin-inline:auto; border:1px solid var(--line); border-radius:22px; padding:18px; background:#fff; }
.make-photo { aspect-ratio:1; border-radius:14px; background:#eef2f7; display:flex; flex-direction:column; align-items:center; justify-content:center; color:#475569; }
@media (max-width:760px) { .make-step:not(.now) .make-label { display:none; } .make-step { padding:10px 12px; } }
@media (max-width:900px) { .make-body { grid-template-columns:minmax(0,1fr); } }
.money-bar { display:flex; width:100%; height:34px; border-radius:8px; overflow:hidden; gap:2px; }
.money-bar > div { min-width:3px; }
.money-key { width:12px; height:12px; border-radius:3px; flex:none; }
@media (max-width:640px) { .hub-street { grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px 12px; } .hub-shop, .hub-lot { min-height:236px; }
  .hub-shop-body { padding:12px; } .hub-window { padding:10px; } .hub-tab { padding:8px 10px; } .hub-next { padding:20px; } .hub-next-title { font-size:22px; } }
@media (prefers-reduced-motion:reduce) { .hub-shop { transition:none; } .hub-shop:hover { transform:none; } }
</style>
"""

# Mall menu entries whose page is one of the older shared screens.
SHOPIFY_TABS = (("/design", "1. 샵 디자인"), ("/mall/shopify", "2. 아마존 소싱"), ("/spark", "3. 스파크센터"), ("/identity", "로고와 내 상품"), ("/shops", "샵 목록"))


@dataclass(frozen=True)
class NextStep:
    title: str
    help: str
    button: str
    path: str


def next_step(run: dict | None, setup: dict, shops: int, trade: dict | None = None) -> NextStep:
    """The single most useful thing to do now.  Blocked work comes before new work."""
    counts = run["counts"] if run else {}
    active = bool(run) and run["status"] in {"RUNNING", "PAUSED"}
    if active and counts.get(NEEDS_USER):
        return NextStep("아마존에서 사람인지 확인해 주세요", "크롬의 아마존 탭에서 확인하면 이어서 모읍니다.", "확인하러 가기", "/mall/shopify")
    if trade and trade["alerts"]:
        return NextStep(f"확인할 주문이 {trade['alerts']}건 있습니다", "취소나 주소 변경이 들어왔습니다. 보내기 전에 먼저 보세요.", "주문 확인하기", "/orders")
    fresh = sum(counts.get(trade_store.NEW, 0) for counts in trade["orders"].values()) if trade else 0
    if fresh:
        return NextStep(f"새 주문이 {fresh}건 들어왔습니다", "버튼 한 번으로 확인하고 공급처 주문서까지 만듭니다.", "주문함 열기", "/orders")
    if trade and trade.get("questions"):
        return NextStep(f"답할 손님 질문이 {trade['questions']}개 있습니다", "보낼 답을 만들어 두었습니다. 고쳐서 보내기만 하면 됩니다.", "답하러 가기", "/promo?part=ask")
    if trade and trade.get("boost"):
        return NextStep(f"쇼피 상품을 끌어올릴 차례입니다 ({', '.join(trade['boost'])})", "네 시간이 지났습니다. 다음 상품 다섯 개를 골라 두었습니다.", "순서표 보기", "/mall/shopee")
    urgent = (trade.get("broker") or {}).get("urgent") if trade else None
    if urgent:
        return NextStep(f"공동구매: {urgent['text']}", f"{urgent['title']} · {urgent['why']}", "공동구매 열기", "/mall/ai_group")
    if not shops:
        return NextStep("첫 샵을 만들어 주세요", "팔고 싶은 분야만 고르면 샵 화면이 바로 그려집니다. 가입하지 않아도 됩니다.", "내 샵 만들기", "/design")
    if not setup["price"]:
        return NextStep("얼마를 남길지 정해 주세요", "한 번만 정하면 모든 상품 가격이 자동으로 계산됩니다.", "이익 정하기", "/setup")
    if active and run["extension_needed"]:
        return NextStep("크롬을 켜 주세요", "크롬 확장 프로그램이 있어야 상품을 계속 모읍니다.", "크롬 연결 확인", "/setup")
    if active and run["status"] == "PAUSED":
        return NextStep("자동 실행이 멈춰 있습니다", f"샵 {run['total']}개 중 {run['remaining']}개가 남았습니다.", "이어서 하기", "/mall/shopify")
    if counts.get(UPLOAD_NEEDED):
        return NextStep(f"스파크센터에 올릴 묶음이 {counts[UPLOAD_NEEDED]}개 있습니다", "폴더를 올리고 [올렸어요]만 누르면 끝납니다.", "올리러 가기", "/spark")
    if active:
        left = f"약 {duration_text(run['estimated_minutes'])} 남았습니다." if run["estimated_minutes"] else "곧 끝납니다."
        return NextStep(f"샵 {run['total']}개 중 {run['total'] - run['remaining']}개를 끝냈습니다", left + " 프로그램과 크롬을 켜 두세요.", "진행 보기", "/mall/shopify")
    if not setup["chrome"] and not setup.get("collected"):
        return NextStep("아마존 상품을 모아 주세요", "스파크에 넣을 소싱 목록을 만들어 드리고, 모은 상품을 가져옵니다.", "상품 모으러 가기", "/spark")
    return NextStep(f"샵 {shops}개가 시작을 기다립니다", "버튼 한 번으로 상품 모으기부터 올릴 준비까지 합니다.", "자동 실행하러 가기", "/mall/shopify")


def mall_path(key: str) -> str:
    return "/mall/" + quote(key, safe="")


def own_shops() -> int:
    return sum(1 for store in list_stores() if not is_reference(store))


class HubScreens(MoneyScreens, PromoScreens, CollectScreens, DesignScreens, MakeScreens, WorkshopScreens, BrokerScreens, TradeScreens, EasyScreens):
    # ---- menu ---------------------------------------------------------------------------------

    def menu(self, path: str, mall_key: str = "") -> None:
        ui = self.ui
        current = mall_key or (DEFAULT_CHANNEL if path in {"/design", "/shops", "/spark", "/identity"} else "")
        self._menu_link("/", "상점가", path == "/", icon="storefront")
        ui.label("쇼핑몰").classes("ss-help px-3 pt-4 pb-1")
        for mall in list_malls():
            self._menu_link(mall_path(mall["key"]), mall["label"], mall["key"] == current, color=mall["color"])
        ui.label("함께 쓰는 도구").classes("ss-help px-3 pt-4 pb-1")
        self._menu_link("/orders", "주문함", path == "/orders", icon="local_shipping")
        self._menu_link("/goods", "내 상품", path in {"/goods", "/collect"}, icon="sell")
        self._menu_link("/promo", "홍보와 손님", path == "/promo", icon="campaign")
        self._menu_link("/money", "정산과 세금", path == "/money", icon="payments")
        self._menu_link("/tools", "작업 도구", path == "/tools", icon="handyman")
        self._menu_link("/products", "모은 상품 (아마존)", path == "/products", icon="inventory_2")
        self._menu_link("/setup", "처음 설정", path == "/setup", icon="settings")

    def _menu_link(self, target: str, label: str, on: bool, *, icon: str = "", color: str = "") -> None:
        ui = self.ui
        with ui.link(target=target).classes("hub-nav" + (" on" if on else "")):
            if icon:
                ui.icon(icon).classes("text-xl")
            else:
                ui.element("span").classes("hub-dot").style(f"--mall:{color}")
            ui.label(label)

    # ---- street ----------------------------------------------------------------------------------

    def home(self) -> None:
        def snapshot():
            return self.autopilot.latest(), self._setup_state(), list_malls(), own_shops(), {**trade_store.summary(), "broker": broker.glance(), "questions": customers.waiting(), "boost": abroad.boost_due()}

        def draw(state, refresh):
            run, setup, malls, shops, trade = state
            self._next_banner(next_step(run, setup, shops, trade))
            self.ui.button("쇼핑몰이 처음이신가요? 무엇부터 할지 보기", on_click=lambda: self._first_time_dialog(malls), icon="menu_book").props(
                "outline no-caps").classes("bg-white")
            with self.ui.element("div").classes("hub-street"):
                for mall in malls:
                    self._storefront(mall, run, trade)
                with self.ui.element("button").classes("hub-lot").props("type=button").on(
                        "click", lambda: self._add_mall_dialog(refresh)):
                    self.ui.icon("add").classes("text-4xl")
                    self.ui.label("새 쇼핑몰 들이기").classes("hub-shop-name")
                    self.ui.label("새로 배운 판매처를 빈자리에 넣어 두세요.").classes("ss-help")

        self._live(snapshot, draw)

    def _live(self, snapshot, draw) -> None:
        """Redraw a part of the page only when its data changed."""
        ui = self.ui
        board = ui.column().classes("w-full gap-7")
        drawn = {"key": None}

        async def refresh(force: bool = False):
            state = await asyncio.to_thread(snapshot)
            key = json.dumps(state, ensure_ascii=False, default=str)
            if key != drawn["key"] or force:
                drawn["key"] = key
                board.clear()
                with board:
                    draw(state, refresh)

        ui.timer(0.05, refresh, once=True)
        ui.timer(3.0, refresh)

    def _next_banner(self, step: NextStep) -> None:
        ui = self.ui
        with ui.element("section").classes("hub-next"):
            with ui.column().classes("gap-1 grow").style("flex-basis:320px"):
                ui.label("지금 할 일").classes("hub-next-help")
                ui.label(step.title).classes("hub-next-title")
                ui.label(step.help).classes("hub-next-help")
            ui.button(step.button, color=None, on_click=lambda: ui.navigate.to(step.path)).props("unelevated no-caps")

    def _storefront(self, mall: dict, run: dict | None, trade: dict) -> None:
        ui = self.ui
        with ui.link(target=mall_path(mall["key"])).classes("hub-shop").style(f"--mall:{mall['color']}"):
            ui.element("div").classes("hub-awning")
            with ui.element("div").classes("hub-shop-body"):
                with ui.column().classes("gap-0"):
                    ui.label(mall["label"]).classes("hub-shop-name")
                    ui.label(mall["note"]).classes("ss-help")
                if mall["desk"]:
                    with ui.element("div").classes("hub-window"):
                        for index, line in enumerate(self._window(mall, trade)):
                            ui.label(line).classes("hub-figure" if index == 0 else "")
                    ui.label("들어가기").classes("hub-door")
                elif mall["ready"]:
                    with ui.element("div").classes("hub-window"):
                        ui.label(f"샵 {mall['shops']}개").classes("hub-figure")
                        ui.label(f"준비한 상품 {mall['products']}개")
                        if run and run["status"] == "RUNNING":
                            ui.linear_progress(value=run["progress"], show_value=False, color=mall["color"]).props("rounded size=8px")
                    ui.label("들어가기").classes("hub-door")

    @staticmethod
    def _window(mall: dict, trade: dict) -> tuple[str, str]:
        """The two facts worth seeing from the street."""
        if mall["desk"] == BROKER:
            return f"진행 {trade['broker']['open']}건", f"오늘 할 일 {trade['broker']['todo']}개"
        key, fresh = mall["key"], trade["orders"].get(mall["key"], {}).get(trade_store.NEW, 0)
        if mall["desk"] == CONSIGN:
            return f"상품 {trade['kinds'].get(KIND_OF[key], 0)}개", "공급처가 보내 줍니다"
        if mall["desk"] == GROUP:
            return f"모집 {trade['groups'].get(key, 0)}개", f"보낼 주문 {fresh}건"
        return f"주문 {fresh}건", f"올린 상품 {trade['listed'].get(key, 0)}개" if mall["desk"] == API else "엑셀로 올립니다"

    def _first_time_dialog(self, malls: list[dict]) -> None:
        ui, names = self.ui, {mall["key"]: mall for mall in malls}
        with ui.dialog() as dialog, ui.card().classes("w-[860px] max-w-[96vw] gap-4 rounded-2xl p-6"):
            ui.label("무엇부터 하면 좋을까요?").classes("ss-card-title")
            ui.label("상품을 사 두지 않아도 되고 준비할 것이 적은 순서로 놓았습니다. 한 번에 하나만 해 보고, 첫 정산까지 끝낸 다음 다음 것으로 넘어가세요.")
            for number, (key, guide) in enumerate(in_order(names), 1):
                with ui.expansion(f"{number}. {names[key]['label']}: {guide.what}", value=number == 1).classes("w-full border-b border-slate-200"):
                    for label, text in rows(guide):
                        with ui.row().classes("w-full gap-3 no-wrap py-1"):
                            ui.label(label).classes("font-bold").style("min-width:120px")
                            ui.label(text)
                    ui.button("들어가기", on_click=lambda _, key=key: ui.navigate.to(mall_path(key))).props("outline")
            with ui.expansion("쉬운 말 풀이", icon="translate").classes("w-full"):
                for word, meaning in WORDS.items():
                    with ui.row().classes("w-full gap-3 no-wrap py-1"):
                        ui.label(word).classes("font-bold").style("min-width:104px")
                        ui.label(meaning)
            ui.label("강의나 후기에 나오는 수입은 광고인 경우가 많고 확인할 수 없습니다. 돈을 내기 전에 무료로 할 수 있는 첫 시도부터 해 보세요.").classes("ss-help")
            ui.button("닫기", on_click=dialog.close).props("flat").classes("self-end")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _add_mall_dialog(self, refresh) -> None:
        ui, known = self.ui, addable_malls()
        with ui.dialog() as dialog, ui.card().classes("w-[520px] max-w-[95vw] gap-3 rounded-2xl p-6"):
            ui.label("새 쇼핑몰 들이기").classes("ss-card-title")
            choice = ui.select({**known, "": "직접 이름 쓰기"}, label="어디에서 파나요?", value="").classes("w-full")
            name = ui.input("쇼핑몰 이름", placeholder="새로 배운 쇼핑몰 이름").classes("w-full")
            name.bind_visibility_from(choice, "value", backward=lambda value: not value)
            ui.label("상점가에 자리가 생깁니다. 가격 계산, 상품표 엑셀, 주문 파일 넣기를 바로 쓸 수 있습니다. 자동 연결은 그 쇼핑몰에 맞게 따로 만들어야 합니다.").classes("ss-help")

            async def add():
                if await self._call(add_mall, choice.value or "", name=name.value or ""):
                    ui.navigate.to("/")

            with ui.row().classes("w-full justify-end"):
                ui.button("취소", on_click=dialog.close).props("flat")
                ui.button("들이기", on_click=add).props("color=primary unelevated")
        dialog.on("hide", dialog.delete)
        dialog.open()

    # ---- one mall ----------------------------------------------------------------------------------

    def mall_header(self, mall: dict, path: str) -> None:
        ui = self.ui
        with ui.element("section").classes("hub-head").style(f"--mall:{mall['color']}"):
            ui.element("div").classes("hub-awning")
            with ui.row().classes("w-full items-center justify-between px-6 pt-3 pb-5 gap-4"):
                with ui.column().classes("gap-0"):
                    ui.label(mall["label"]).classes("ss-page-title")
                    ui.label(mall["note"]).classes("ss-help")
                if mall["key"] == DEFAULT_CHANNEL:
                    with ui.row().classes("gap-2"):
                        for target, label in SHOPIFY_TABS:
                            ui.link(label, target).classes("hub-tab" + (" on" if target == path else ""))

    def mall(self, key: str) -> None:
        ui = self.ui
        mall = next((item for item in list_malls() if item["key"] == key), None)
        if mall is None:
            ui.label("이 쇼핑몰은 상점가에 없습니다.").classes("ss-card-title")
            ui.link("상점가로 가기", "/")
            return
        self.mall_header(mall, f"/mall/{key}")
        if mall["desk"]:
            self.desk(mall)
        else:
            self._steady()
            self._path_card(key)
            self._live(lambda: (self.autopilot.latest(), self._setup_state(), self._collected()),
                       lambda state, refresh: self._working_mall(mall, state, refresh))
            self._guide_card(key)
            self._count_card(key)
        if mall["removable"]:
            async def drop():
                await self._call(remove_mall, key)
                ui.navigate.to("/")

            ui.button("상점가에서 빼기", on_click=drop, icon="remove").props("flat color=negative")

    @staticmethod
    def _collected() -> int:
        with connect() as con:
            return con.execute("SELECT COUNT(*) FROM products WHERE archived=0").fetchone()[0]

    def _working_mall(self, mall: dict, state, refresh) -> None:
        run, setup, collected = state
        counts = run["counts"] if run else {}
        waiting = counts.get(UPLOAD_NEEDED, 0)
        gather = "지금 모으는 중입니다" if counts.get(COLLECTING) else f"{collected}개 모았습니다"
        self._stage_cards(mall, [
            (mall["stages"][0], gather, True, "/spark"),
            (mall["stages"][1], "자동으로 계산합니다" if get_policy() else "규칙을 정해 주세요", True, "/setup"),
            (mall["stages"][2], f"올릴 묶음 {waiting}개" if waiting else "아래에서 자동 실행을 누르세요", True, "/spark" if waiting else "#desk-run"),
            (mall["stages"][3], "들어온 주문은 쇼피파이에서 봅니다", True, self._orders_link())])
        if not (run and run["status"] in {"RUNNING", "PAUSED"}):
            self._spot("run")
            self._start_card(refresh)
        if run:
            self._run_card(run, refresh)

    @staticmethod
    def _orders_link() -> str:
        from ..shopify_collections import get_connection
        with connect() as con:
            ids = [row["store_id"] for row in con.execute("SELECT store_id FROM stores WHERE enabled=1")]
        shops = [row["shop_domain"].removesuffix(".myshopify.com") for row in map(get_connection, ids) if row]
        return f"https://admin.shopify.com/store/{shops[0]}/orders" if len(shops) == 1 else "https://admin.shopify.com"

    def _spot(self, name: str) -> None:
        """A place the stage cards can jump to."""
        self.ui.element("div").classes("desk-spot").props(f"id=desk-{name}")

    def _stage_cards(self, mall: dict, stages) -> None:
        ui = self.ui
        with ui.element("div").classes("hub-stages").style(f"--mall:{mall['color']}"):
            for number, (label, status, usable, path) in enumerate(stages, 1):
                with ui.element("div").classes("hub-stage" + ("" if usable else " later")):
                    ui.label(f"{number}. {label}").classes("text-lg font-bold")
                    ui.label(status).classes("ss-help")
                    if callable(path):
                        ui.button("열기", on_click=path).props("flat dense no-caps").classes("font-bold self-start")
                    elif path:
                        ui.link("열기", path, new_tab=path.startswith("https://")).classes("font-bold")
