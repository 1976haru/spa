"""Beginner screens: home, my shops, Spark Center and first-time setup.

Plain Korean, one main action per screen.  Business rules live in ``autopilot``,
``pricing``, ``niche_templates`` and ``design_presets``; this module only draws them.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from ..autopilot import (COLLECTING, DONE, EMPTY, FAILED, MAX_PER_SHOP, NEEDS_USER, QUEUED, ROUTES,
                         SPARK, UPLOAD_NEEDED, Autopilot)
from ..capture.service import CaptureService
from ..channels import add_mall, addable_malls, channel_of, find_route, list_malls, remove_mall
from ..connectors.spark_desktop_staging import spark_desktop_datasets_root
from ..design_presets import PRESETS, SHOPPER_CHECKLIST
from ..niche_templates import NICHES, available_angles, create_shops
from ..paths import PROJECT_ROOT
from ..pricing import DEFAULT_POLICIES, LABELS, LABELS_KRW, compute_price, estimate_profit, get_policy, save_policy, validate_policy
from ..security import redact_text
from ..shopify_auth import bind_existing_app_profile, list_app_profiles, verify_and_bind_app_profile
from ..shopify_collections import get_connection
from ..store_portfolio import store_metadata
from .v2_service import change_store_profile, get_app_setting, list_stores, open_package, set_app_settings

EXTENSION_DIR = PROJECT_ROOT / "browser_extension" / "shopsource_capture"
STATUS_STYLE = {QUEUED: "bg-slate-100 text-slate-700", COLLECTING: "bg-blue-100 text-blue-800",
                NEEDS_USER: "bg-amber-100 text-amber-900", UPLOAD_NEEDED: "bg-violet-100 text-violet-900",
                DONE: "bg-green-100 text-green-800", EMPTY: "bg-slate-200 text-slate-800",
                FAILED: "bg-red-100 text-red-800"}
RUN_KO = {"RUNNING": "자동 실행 중", "PAUSED": "잠시 멈춤", "FINISHED": "자동 실행이 끝났습니다", "CANCELLED": "중단했습니다"}


def is_reference(store: dict) -> bool:
    """The reference shop is read-only and stays out of automatic runs."""
    return store_metadata(store["store_id"]).get("role") == "GOLDEN_REFERENCE"


def spark_program_ready() -> bool:
    try:
        return spark_desktop_datasets_root().is_dir()
    except RuntimeError:
        return False


def duration_text(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes}분"
    hours, rest = divmod(minutes, 60)
    return f"{hours}시간 {rest}분" if rest else f"{hours}시간"


class EasyScreens:
    def __init__(self, ui, autopilot: Autopilot | None = None):
        self.ui = ui
        self.autopilot = autopilot or Autopilot()

    # ---- shared pieces --------------------------------------------------------------------------

    def _title(self, title: str, help_text: str) -> None:
        with self.ui.column().classes("gap-1"):
            self.ui.label(title).classes("ss-page-title")
            self.ui.label(help_text).classes("ss-help")

    def _error(self, exc: Exception) -> None:
        self.ui.notify(redact_text(exc, limit=300), type="negative", multi_line=True, timeout=8000)

    async def _call(self, function, *args, **kwargs):
        """Run a service call off the UI thread and show a readable message if it fails."""
        try:
            return await asyncio.to_thread(function, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - shown to the operator
            self._error(exc)
            return None

    def _open_folder(self, folder) -> None:
        try:
            open_package(folder)
        except (OSError, AttributeError) as exc:
            self._error(exc)

    def _setup_state(self) -> dict[str, bool]:
        return {"price": get_policy() is not None, "chrome": self.autopilot.extension_seen()}

    # ---- home ---------------------------------------------------------------------------------------

    def home(self) -> None:
        ui = self.ui
        self._title("내 쇼핑몰", "모든 쇼핑몰을 여기서 보고, 버튼 한 번으로 자동 실행합니다.")
        board = ui.column().classes("w-full gap-6")
        drawn = {"key": None}

        def snapshot():
            run = self.autopilot.latest()
            return run, self._setup_state(), list_malls()

        async def refresh(force: bool = False):
            state = await asyncio.to_thread(snapshot)
            key = json.dumps(state, ensure_ascii=False, default=str)
            if key != drawn["key"] or force:
                drawn["key"] = key
                board.clear()
                with board:
                    self._home_board(*state, refresh)

        ui.timer(0.05, refresh, once=True)
        ui.timer(3.0, refresh)

    def _home_board(self, run, setup, malls, refresh) -> None:
        self._mall_tiles(malls, setup, run, refresh)
        if not all(setup.values()):
            self._setup_hint(setup)
        if run and run["status"] in {"RUNNING", "PAUSED"}:
            self._run_card(run, refresh)
        else:
            self._start_card(refresh)
            if run:
                self._run_card(run, refresh)

    def _mall_tiles(self, malls, setup, run, refresh) -> None:
        ui = self.ui
        with ui.element("div").classes("w-full grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4"):
            for mall in malls:
                border = "border-2 border-blue-300" if mall["ready"] else "border border-slate-200 bg-slate-50"
                with ui.card().classes(f"rounded-xl p-5 gap-2 {border}"):
                    with ui.row().classes("w-full items-center justify-between no-wrap"):
                        ui.label(mall["label"]).classes("ss-card-title")
                        ui.label("사용 중" if mall["ready"] else "준비 중").classes(
                            "rounded-full px-3 py-1 whitespace-nowrap "
                            + ("bg-green-100 text-green-800" if mall["ready"] else "bg-slate-200 text-slate-800"))
                    ui.label(mall["note"]).classes("ss-help")
                    if mall["ready"]:
                        ui.label(f"샵 {mall['shops']}개 · 준비했거나 올린 상품 {mall['products']}개").classes("font-semibold")
                    ui.button("시작 순서 보기" if mall["ready"] else "안내 보기", icon="checklist",
                              on_click=lambda _=None, item=mall: self._mall_dialog(item, setup, run, refresh)).props("outline")
            with ui.card().classes("rounded-xl p-5 gap-2 border-2 border-dashed border-slate-300"):
                ui.label("새 쇼핑몰").classes("ss-card-title")
                ui.label("앞으로 팔고 싶은 곳을 목록에 넣어 두세요.").classes("ss-help")
                ui.button("쇼핑몰 추가", on_click=lambda: self._add_mall_dialog(refresh), icon="add").props("color=primary")

    def _mall_dialog(self, mall, setup, run, refresh) -> None:
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-3"):
            ui.label(mall["label"]).classes("ss-card-title")
            if mall["ready"]:
                own = [store for store in list_stores() if not is_reference(store) and channel_of(store["profile"]) == mall["key"]]
                steps = (("판매가 규칙 저장하기", setup["price"], "/setup"), ("크롬 확장 프로그램 연결하기", setup["chrome"], "/setup"),
                         ("샵 만들기", bool(own), "/shops"), ("홈에서 자동 실행 시작하기", bool(run), "/"),
                         ("만들어진 상품 묶음 올리기", mall["products"] > 0 and not (run and run["counts"].get(UPLOAD_NEEDED)), "/spark"))
                for number, (label, finished, path) in enumerate(steps, 1):
                    with ui.row().classes("w-full items-center gap-2 no-wrap"):
                        ui.icon("check_circle" if finished else "radio_button_unchecked").classes(
                            "text-green-700" if finished else "text-amber-800")
                        ui.label(f"{number}. {label}").classes("grow")
                        if path == "/":
                            ui.button("보기", on_click=dialog.close).props("flat")
                        else:
                            ui.button("열기", on_click=lambda _=None, target=path: ui.navigate.to(target)).props("flat")
            else:
                ui.label("아직 연결할 수 없습니다. 지금은 목록에만 넣어 둔 상태이고, 상품이 올라가지 않습니다.")
                ui.label("이 쇼핑몰의 연결 방법과 규정을 조사한 뒤 기능을 붙이면 여기에 시작 순서가 나타납니다.").classes("ss-help")

                async def drop():
                    await self._call(remove_mall, mall["key"])
                    dialog.close()
                    await refresh(True)

                ui.button("목록에서 빼기", on_click=drop, icon="remove").props("flat color=negative")
            ui.button("닫기", on_click=dialog.close).props("flat")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _add_mall_dialog(self, refresh) -> None:
        ui = self.ui
        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-3"):
            ui.label("쇼핑몰 추가").classes("ss-card-title")
            choice = ui.select({**addable_malls(), "": "직접 이름 쓰기"}, label="쇼핑몰 고르기",
                               value=next(iter(addable_malls()), "")).classes("w-full")
            name = ui.input("쇼핑몰 이름", placeholder="새로 배운 쇼핑몰 이름").classes("w-full")
            name.bind_visibility_from(choice, "value", backward=lambda value: not value)
            ui.label("목록에 '준비 중'으로 들어갑니다. 실제 판매 기능은 연결 방법을 조사한 뒤 하나씩 붙입니다.").classes("ss-help")

            async def add():
                if await self._call(add_mall, choice.value or "", name=name.value or ""):
                    dialog.close()
                    await refresh(True)

            with ui.row().classes("w-full justify-end"):
                ui.button("취소", on_click=dialog.close).props("flat")
                ui.button("추가", on_click=add, icon="add").props("color=primary")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _setup_hint(self, setup) -> None:
        ui = self.ui
        with ui.card().classes("w-full rounded-xl border-2 border-amber-300 bg-amber-50 p-5"):
            ui.label("시작 전에 한 번만 해 주세요").classes("ss-card-title")
            for key, label in (("price", "판매가 규칙 저장하기"), ("chrome", "크롬 확장 프로그램 연결하기 (크롬이 켜져 있어야 합니다)")):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("check_circle" if setup[key] else "radio_button_unchecked").classes(
                        "text-green-700" if setup[key] else "text-amber-800")
                    ui.label(label)
            ui.button("처음 설정 열기", on_click=lambda: ui.navigate.to("/setup"), icon="settings").props("color=primary")

    def _start_card(self, refresh) -> None:
        ui = self.ui
        stores = [store for store in list_stores() if not is_reference(store)]
        with ui.card().classes("w-full rounded-xl border-2 border-blue-300 p-6 gap-4"):
            ui.label("한 번에 자동 실행").classes("ss-card-title")
            if not stores:
                ui.label("아직 샵이 없습니다. 먼저 미국에서 팔 분야를 골라 샵을 만들어 주세요.")
                ui.button("샵 만들러 가기", on_click=lambda: ui.navigate.to("/shops"), icon="add_business").props("color=primary size=lg")
                return
            choice = {store["store_id"]: self._shop_label(store) for store in stores}
            profiles = {store["store_id"]: store["profile"] for store in stores}
            saved = get_app_setting("autopilot_products_per_shop", "30")
            with ui.row().classes("w-full items-end gap-4 flex-wrap"):
                route = ui.select(ROUTES, value=SPARK, label="보낼 곳").classes("w-64")
                count = ui.number("샵마다 올릴 상품 수", value=int(saved), min=1, max=MAX_PER_SHOP, step=1, format="%d").classes("w-48")
            everything = ui.switch(f"모든 샵 실행 ({len(stores)}개)", value=True)
            picked = ui.select(choice, value=[], multiple=True, label="실행할 샵 고르기", with_input=True).classes("w-full").props("use-chips")
            picked.bind_visibility_from(everything, "value", backward=lambda value: not value)

            async def ask():
                ids = list(choice) if everything.value else list(picked.value or [])
                channel, target = find_route(route.value)
                ids = [store_id for store_id in ids if channel_of(profiles[store_id]) == channel.key]
                if target.connected:
                    ids = [store_id for store_id in ids if target.connected(store_id)]
                    if not ids:
                        ui.notify(f"{channel.label}에 연결된 샵이 없습니다. [내 샵]에서 먼저 연결해 주세요.", type="warning"); return
                if not ids:
                    ui.notify("실행할 샵을 골라 주세요.", type="warning"); return
                self._confirm_start(ids, route.value, int(count.value or 0), refresh)

            ui.button("딸깍! 자동 실행 시작", on_click=ask, icon="play_arrow").props("color=primary size=xl").classes("w-full md:w-auto")

    def _confirm_start(self, ids, route, count, refresh) -> None:
        ui = self.ui
        live = find_route(route)[1].live
        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-3"):
            ui.label(f"샵 {len(ids)}개를 자동 실행할까요?").classes("ss-card-title")
            ui.label(f"샵마다 상품을 최대 {count}개씩 준비합니다. 상품이 모자라면 크롬에서 아마존 검색을 열어 천천히 모읍니다.")
            copy_box = None
            if route == SPARK:
                ui.label("스파크에 올릴 묶음까지 만들고, 마지막 업로드는 직접 눌러 주셔야 합니다.")
                if spark_program_ready():
                    copy_box = ui.checkbox("이 컴퓨터의 스파크 프로그램에도 새 데이터로 넣기 (기존 데이터는 건드리지 않습니다)",
                                           value=get_app_setting("autopilot_copy_to_spark", "0") == "1")
            elif live:
                ui.label("쇼피파이 샵에 실제로 상품이 만들어집니다. 모두 비공개 초안이라 손님에게는 보이지 않고, "
                         "사진은 사용 권리를 확인한 뒤 따로 넣습니다.").classes("text-amber-900")

            async def go():
                copy = bool(copy_box and copy_box.value)
                run = await self._call(self.autopilot.start, ids, route=route, products_per_shop=count,
                                       copy_to_spark=copy, upload_confirmed=live)
                if run:
                    set_app_settings({"autopilot_products_per_shop": count, "autopilot_copy_to_spark": int(copy)})
                    dialog.close()
                    ui.notify("시작했습니다. 프로그램과 크롬을 켜 두세요.", type="positive")
                    await refresh(True)

            with ui.row().classes("w-full justify-end"):
                ui.button("취소", on_click=dialog.close).props("flat")
                ui.button("비공개 초안으로 올리기" if live else "시작", on_click=go, icon="play_arrow").props("color=primary")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _run_card(self, run, refresh) -> None:
        ui, pilot = self.ui, self.autopilot
        counts = run["counts"]

        def action(function, *args):
            async def handler():
                await self._call(function, *args)
                await refresh(True)
            return handler

        with ui.card().classes("w-full rounded-xl border border-slate-200 p-6 gap-4"):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label(RUN_KO[run["status"]]).classes("ss-card-title")
                ui.label(f"샵 {run['total']}개 중 {run['total'] - run['remaining']}개 끝남 · 상품 {run['products']}개").classes("ss-help")
            ui.linear_progress(value=run["progress"], show_value=False).classes("w-full").props("size=14px rounded")
            if run["status"] == "RUNNING" and run["estimated_minutes"]:
                ui.label(f"아마존 수집이 남아 있어 대략 {duration_text(run['estimated_minutes'])}쯤 더 걸립니다. "
                         "컴퓨터가 꺼져도 다시 켜면 이어집니다.").classes("ss-help")
            if run["extension_needed"]:
                with ui.row().classes("w-full items-center bg-amber-50 border border-amber-300 rounded-lg p-3"):
                    ui.icon("warning").classes("text-amber-800")
                    ui.label("크롬 확장 프로그램의 신호가 없습니다. 크롬을 켜고 연결을 확인해 주세요.").classes("grow")
                    ui.button("연결 확인", on_click=lambda: ui.navigate.to("/setup")).props("outline")
            if counts.get(NEEDS_USER):
                with ui.row().classes("w-full items-center bg-amber-50 border border-amber-300 rounded-lg p-3"):
                    ui.icon("person_search").classes("text-amber-800")
                    ui.label("아마존이 사람인지 묻고 있습니다. 크롬의 아마존 탭에서 직접 확인한 뒤 눌러 주세요.").classes("grow")
                    ui.button("확인했어요, 계속", on_click=action(pilot.amazon_check_done, run["run_id"])).props("color=primary")
            if counts.get(UPLOAD_NEEDED):
                with ui.row().classes("w-full items-center bg-violet-50 border border-violet-300 rounded-lg p-3"):
                    ui.icon("outbox").classes("text-violet-900")
                    ui.label(f"스파크에 올릴 묶음이 {counts[UPLOAD_NEEDED]}개 있습니다.").classes("grow")
                    ui.button("스파크센터 화면 열기", on_click=lambda: ui.navigate.to("/spark")).props("color=primary")
            with ui.row().classes("gap-3"):
                if run["status"] == "RUNNING":
                    ui.button("잠시 멈춤", on_click=action(pilot.pause, run["run_id"]), icon="pause").props("outline")
                if run["status"] == "PAUSED":
                    ui.button("이어서 실행", on_click=action(pilot.resume, run["run_id"]), icon="play_arrow").props("color=primary")
                if run["status"] in {"RUNNING", "PAUSED"}:
                    ui.button("그만하기", on_click=action(pilot.cancel, run["run_id"]), icon="stop").props("flat color=negative")
                if run["status"] != "CANCELLED" and (counts.get(FAILED) or counts.get(EMPTY)):
                    ui.button(f"안 된 샵 다시 시도 ({counts.get(FAILED, 0) + counts.get(EMPTY, 0)}개)",
                              on_click=action(pilot.retry, run["run_id"]), icon="refresh").props("outline")
            self._shop_rows(run["shops"])

    def _shop_rows(self, shops) -> None:
        ui = self.ui
        order = {NEEDS_USER: 0, COLLECTING: 1, FAILED: 2, UPLOAD_NEEDED: 3, EMPTY: 4, QUEUED: 5, DONE: 6}
        rows = [{"id": shop["store_id"], "shop": f"{shop['store_id']} · {shop['store_name']}", "niche": shop["niche"],
                 "status": shop["status_ko"], "style": STATUS_STYLE[shop["status"]], "message": shop["message"]}
                for shop in sorted(shops, key=lambda shop: (order[shop["status"]], shop["position"]))]
        columns = [{"name": key, "label": label, "field": key, "align": "left"} for key, label in
                   (("shop", "샵"), ("niche", "분야"), ("status", "상태"), ("message", "지금 하는 일"))]
        table = ui.table(columns=columns, rows=rows, row_key="id", pagination=10).classes("w-full").props("flat wrap-cells")
        table.add_slot("body-cell-status", '<q-td :props="props"><span :class="props.row.style + \' rounded-full px-3 py-1 whitespace-nowrap\'">{{ props.value }}</span></q-td>')

    @staticmethod
    def _shop_label(store: dict) -> str:
        niche = store["profile"].get("niche_label_ko")
        return f"{store['store_id']} · {store['store_name']}" + (f" ({niche})" if niche else "")

    # ---- my shops ------------------------------------------------------------------------------------

    def shops(self) -> None:
        ui = self.ui
        self._title("내 샵", "미국에서 팔 분야를 고르면 샵 계획을 한꺼번에 만들고, 어울리는 디자인까지 정해 줍니다.")
        free = len(available_angles())
        with ui.card().classes("w-full rounded-xl border-2 border-blue-200 p-6 gap-4"):
            ui.label("샵 한꺼번에 만들기").classes("ss-card-title")
            ui.label(f"준비된 분야로 {free}개를 더 만들 수 있습니다. 서로 다른 상품을 다루는 샵만 만들어집니다.").classes("ss-help")
            with ui.row().classes("w-full items-end gap-4 flex-wrap"):
                count = ui.number("만들 샵 수", value=min(5, free), min=1, max=max(1, free), step=1, format="%d").classes("w-40")
                design = ui.select({"": "분야에 맞춰 자동으로", **{key: row["label"] for key, row in PRESETS.items()}},
                                   value="", label="디자인").classes("w-64")
            niches = ui.select({key: row[0] for key, row in NICHES.items()}, value=[], multiple=True,
                               label="분야 (비워 두면 골고루)").classes("w-full").props("use-chips")

            async def create():
                made = await self._call(create_shops, int(count.value or 0), niches=list(niches.value or []) or None,
                                        preset=design.value or None)
                if made:
                    ui.notify(f"샵 {len(made)}개를 만들었습니다.", type="positive")
                    ui.navigate.to("/shops")

            ui.button("샵 만들기", on_click=create, icon="add_business").props("color=primary size=lg" + ("" if free else " disable"))
            ui.label("여기서 만드는 것은 샵 계획입니다. 실제 쇼피파이 샵은 쇼피파이에서 하나씩 직접 만들어야 하고, 샵마다 요금이 따로 나갑니다. "
                     "샵 이름은 임시 이름이니 상표와 주소를 확인한 뒤 정하세요.").classes("ss-help")

        stores = list_stores()
        profiles = {store["store_id"]: store for store in stores}
        rows = [{"id": store["store_id"], "name": store["store_name"],
                 "niche": store["profile"].get("niche_label_ko") or store["category"],
                 "design": PRESETS.get(store["profile"].get("design_preset"), {}).get("label", "기본"),
                 "shopify": "연결됨" if get_connection(store["store_id"]) else "연결 안 됨",
                 "locked": is_reference(store)} for store in stores]
        columns = [{"name": key, "label": label, "field": key, "align": "left", "sortable": True} for key, label in
                   (("id", "번호"), ("name", "샵 이름"), ("niche", "분야"), ("design", "디자인"), ("shopify", "쇼피파이"))]
        columns.insert(2, {"name": "edit", "label": "", "field": "id", "align": "left"})  # stays visible on small screens
        with ui.card().classes("w-full rounded-xl border border-slate-200 p-6 gap-3"):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label(f"샵 {len(rows)}개").classes("ss-card-title")
                search = ui.input(placeholder="이름이나 분야로 찾기").props("outlined dense clearable")
            table = ui.table(columns=columns, rows=rows, row_key="id", pagination=15).classes("w-full").props("flat wrap-cells")
            table.bind_filter_from(search, "value")
            table.add_slot("body-cell-edit", '<q-td :props="props"><q-btn v-if="!props.row.locked" outline no-wrap class="whitespace-nowrap" label="바꾸기" @click="() => $parent.$emit(\'edit\', props.row.id)" /><span v-else>참고용 샵</span></q-td>')
            table.on("edit", lambda event: self._edit_shop(profiles[event.args]))
        self._design_gallery()

    def _design_gallery(self) -> None:
        ui = self.ui
        ui.label("디자인 미리보기").classes("ss-card-title")
        with ui.element("div").classes("w-full grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4"):
            for preset in PRESETS.values():
                colors = preset["colors"]
                with ui.card().classes("rounded-xl border border-slate-200 p-0 gap-0 overflow-hidden"):
                    with ui.column().classes("w-full p-4 gap-2").style(f"background:{colors['secondary']}"):
                        ui.label("Everyday, made easier").style(f"color:{colors['primary']};font-size:20px;font-weight:700;line-height:1.25")
                        ui.label("Free shipping over $50").style(f"color:{colors['primary']};font-size:14px")
                        ui.label("Shop now").style(f"background:{colors['accent']};color:#fff;padding:6px 14px;border-radius:8px;font-weight:600")
                    with ui.column().classes("p-4 gap-1"):
                        ui.label(preset["label"]).classes("font-semibold")
                        ui.label(preset["note"]).classes("ss-help")
        with ui.expansion("미국 손님이 믿고 사게 하는 점검표", icon="fact_check").classes("w-full"):
            for line in SHOPPER_CHECKLIST:
                ui.label("• " + line)

    def _edit_shop(self, store: dict) -> None:
        ui, store_id, profile = self.ui, store["store_id"], store["profile"]
        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-[95vw] gap-4"):
            ui.label(f"{store_id} 샵 바꾸기").classes("ss-card-title")
            name = ui.input("샵 이름", value=store["store_name"]).classes("w-full")
            design = ui.select({key: row["label"] for key, row in PRESETS.items()},
                               value=profile.get("design_preset") or "clean_modern", label="디자인").classes("w-full")

            async def save():
                if await self._call(change_store_profile, store_id, store_name=name.value, design_preset=design.value):
                    dialog.close()
                    ui.notify("저장했습니다.", type="positive")
                    ui.navigate.to("/shops")

            ui.button("이름과 디자인 저장", on_click=save, icon="save").props("color=primary")
            ui.separator()
            self._shopify_form(store_id)
            ui.button("닫기", on_click=dialog.close).props("flat")
        dialog.on("hide", dialog.delete)
        dialog.open()

    def _shopify_form(self, store_id: str) -> None:
        ui, connection = self.ui, get_connection(store_id) or {}
        apps = {row["profile_id"]: row["display_name"] for row in list_app_profiles()}
        ui.label("쇼피파이 연결 (쇼피파이로 바로 올릴 때만 필요)").classes("font-semibold")
        domain = ui.input("샵 주소", placeholder="my-shop.myshopify.com", value=connection.get("shop_domain") or "").classes("w-full")
        app = ui.select({"": "새 앱 정보 입력", **apps}, value=next(iter(apps), ""), label="사용할 쇼피파이 앱").classes("w-full")
        client_id = ui.input("Client ID").classes("w-full")
        secret = ui.input("Client Secret").props("type=password autocomplete=new-password").classes("w-full")
        for field in (client_id, secret):
            field.bind_visibility_from(app, "value", backward=lambda value: not value)
        ui.label("앱 정보는 이 컴퓨터의 Windows 자격 증명 관리자에만 저장합니다. 한 번 넣으면 다른 샵은 앱만 고르면 됩니다.").classes("ss-help")

        async def connect_shop():
            if app.value:
                result = await self._call(bind_existing_app_profile, store_id, domain.value or "", app.value)
            elif client_id.value and secret.value:
                result = await self._call(verify_and_bind_app_profile, store_id, domain.value or "", client_id.value, secret.value)
                secret.value = ""
            else:
                ui.notify("Client ID와 Client Secret을 모두 넣어 주세요.", type="warning"); return
            if result:
                ui.notify("쇼피파이 샵을 확인하고 연결했습니다.", type="positive")

        ui.button("쇼피파이 확인하고 연결", on_click=connect_shop, icon="link").props("outline")

    # ---- Spark Center ---------------------------------------------------------------------------------

    def spark(self) -> None:
        ui = self.ui
        self._title("스파크센터에 올리기", "자동 실행이 만든 상품 묶음을 샵별로 올리고, 끝난 것은 완료로 표시하세요.")
        with ui.card().classes("w-full rounded-xl border border-violet-200 p-5 gap-2"):
            ui.label("올리는 순서").classes("ss-card-title")
            ui.label("1. [폴더 열기]를 눌러 상품 묶음 폴더를 확인합니다.")
            ui.label("2. 스파크에 로그인해 알맞은 샵을 고르고 그 폴더를 올립니다. "
                     "스파크 프로그램에 넣어 둔 묶음은 [데이터 불러오기]에서 같은 이름의 폴더를 고르면 됩니다.")
            ui.label("3. 상품 수가 맞는지 확인하고 [올렸어요]를 누릅니다.")
            ui.label("처음에는 상품 5개짜리 묶음 하나로 먼저 시험해 보세요. 스파크센터 웹 화면에서 끝까지 올라가는지는 아직 확인되지 않았습니다.").classes("text-amber-900")
        board = ui.column().classes("w-full gap-3")

        def draw():
            run = self.autopilot.latest()
            waiting = [shop for shop in run["shops"] if shop["status"] == UPLOAD_NEEDED] if run else []
            board.clear()
            with board:
                if not waiting:
                    ui.label("올릴 묶음이 없습니다. 홈에서 자동 실행을 시작하면 여기에 나타납니다.")
                    ui.button("홈으로", on_click=lambda: ui.navigate.to("/"), icon="home").props("outline")
                    return
                with ui.row().classes("w-full items-center justify-between"):
                    ui.label(f"올릴 묶음 {len(waiting)}개").classes("ss-card-title")

                    async def all_done():
                        with ui.dialog() as dialog, ui.card():
                            ui.label(f"묶음 {len(waiting)}개를 모두 스파크에 올리셨나요?")
                            with ui.row():
                                ui.button("아니요", on_click=lambda: dialog.submit(False)).props("flat")
                                ui.button("네, 모두 올렸어요", on_click=lambda: dialog.submit(True)).props("color=primary")
                        if await dialog:
                            await done(None)

                    ui.button("모두 올렸어요", on_click=all_done, icon="done_all").props("outline")

                async def done(store_id):
                    await self._call(self.autopilot.mark_uploaded, run["run_id"], [store_id] if store_id else None)
                    draw()

                async def discard(store_id):
                    await self._call(self.autopilot.discard_package, run["run_id"], store_id)
                    draw()

                for shop in waiting[:50]:
                    store_id, folder = shop["store_id"], shop["folder"]
                    with ui.card().classes("w-full rounded-xl border border-slate-200 p-4"):
                        with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                            with ui.column().classes("grow gap-0"):
                                ui.label(f"{store_id} · {shop['store_name']} · 상품 {shop['product_count']}개").classes("font-semibold")
                                ui.label("폴더 이름: " + shop["package_id"]
                                         + (" · 스파크 프로그램에 넣어 둠" if shop["dataset_id"] else "")).classes("ss-help break-all")
                            ui.button("폴더 열기", on_click=lambda _=None, path=folder: self._open_folder(path), icon="folder_open").props("outline")
                            ui.button("추천 판매가 표", on_click=lambda _=None, row=shop: self._open_folder(self._price_file(row)), icon="table_view").props("outline")
                            ui.button("올렸어요", on_click=lambda _=None, sid=store_id: done(sid), icon="check").props("color=primary")
                            ui.button("묶음 취소", on_click=lambda _=None, sid=store_id: discard(sid)).props("flat")
                if len(waiting) > 50:
                    ui.label(f"나머지 {len(waiting) - 50}개는 위의 묶음을 완료하면 나타납니다.").classes("ss-help")

        draw()

    @staticmethod
    def _price_file(shop: dict) -> Path:
        # Metadata folders sit beside the folder that holds the upload packages.
        return Path(shop["folder"]).parent.parent / "manifests" / f"{shop['package_id']}.prices.csv"

    # ---- setup ------------------------------------------------------------------------------------------

    def setup(self) -> None:
        self._title("처음 설정", "위에서부터 차례로 한 번만 하면 됩니다.")
        self._price_card("USD", "1. 판매가 규칙", "아마존 가격에 수수료와 이익을 더해 판매가를 자동으로 정합니다. "
                         "수수료는 예상값이니 본인 결제 회사와 쇼피파이 요금제에 맞게 고치세요.")
        self._chrome_card()
        self._spark_card()
        with self.ui.expansion("한국 쇼핑몰을 준비한다면: 원화 판매가 규칙", icon="payments").classes("w-full"):
            self._price_card("KRW", "원화 판매가 규칙", "공급가에 수수료와 이익을 더해 원화 판매가를 정합니다. 수수료는 임시값이니 "
                             "쇼핑몰을 연결할 때 실제 수수료로 고치세요. 쇼피파이 샵에는 영향이 없습니다.")

    def _price_card(self, currency: str, title: str, help_text: str) -> None:
        ui, saved = self.ui, get_policy(currency=currency)
        won = currency == "KRW"
        policy, labels = saved or dict(DEFAULT_POLICIES[currency]), LABELS_KRW if won else LABELS
        endings = {900.0: "900원으로 끝내기", 500.0: "500원으로 끝내기", 0.0: "000원으로 끝내기"} if won else {
            0.99: "$ .99로 끝내기", 0.95: "$ .95로 끝내기", 0.0: "$ .00으로 끝내기"}
        with ui.card().classes("w-full rounded-xl border border-slate-200 p-5 gap-3"):
            ui.label(title).classes("ss-card-title")
            ui.label(help_text).classes("ss-help")
            fields = {}

            def field(key):
                if key == "ending":
                    fields[key] = ui.select(endings, value=policy[key], label=labels[key], on_change=lambda: show()).classes("w-56")
                else:
                    fields[key] = ui.number(labels[key], value=policy[key], min=0, step=0.5 if not won or key.endswith("percent") else 100, on_change=lambda: show()).classes("w-56")

            with ui.row().classes("w-full gap-4 flex-wrap"):
                for key in ("margin_percent", "min_profit", "ending"):
                    field(key)
            with ui.expansion("수수료 자세히", icon="tune").classes("w-full"):
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    for key in ("payment_fee_percent", "payment_fee_fixed", "platform_fee_percent", "refund_buffer_percent", "extra_cost"):
                        field(key)
            example = ui.label("").classes("font-semibold")

            def values():
                return {**{key: item.value for key, item in fields.items()}, "currency": currency}

            def show():
                if len(fields) < len(DEFAULT_POLICIES[currency]):
                    return
                try:
                    rule = validate_policy(values())
                except ValueError as exc:
                    example.set_text(str(exc)); return
                parts = []
                for cost in ((10000, 30000) if won else (30, 60)):
                    price = compute_price(cost, rule, currency)
                    profit = estimate_profit(cost, price, rule)
                    parts.append(f"공급가 {cost:,}원 → 판매가 {price:,.0f}원 (예상 이익 {profit:,.0f}원)" if won else
                                 f"아마존 ${cost} → 판매가 ${price:.2f} (예상 이익 ${profit:.2f})")
                example.set_text(" · ".join(parts))

            show()

            async def save():
                if await self._call(save_policy, values()):
                    ui.notify("판매가 규칙을 저장했습니다. " + ("원화 샵에만 적용됩니다." if won else "모든 쇼피파이 샵에 적용됩니다."), type="positive")
                    state.set_text("저장됨")

            with ui.row().classes("items-center gap-3"):
                ui.button("이 규칙으로 저장", on_click=save, icon="save").props("color=primary")
                state = ui.label("저장됨" if saved else "아직 저장하지 않았습니다").classes("ss-help")
            ui.label("예상 이익에는 광고비와 세금이 들어 있지 않습니다.").classes("ss-help")

    def _chrome_card(self) -> None:
        ui = self.ui
        with ui.card().classes("w-full rounded-xl border border-slate-200 p-5 gap-3"):
            ui.label("2. 크롬 확장 프로그램").classes("ss-card-title")
            ui.label("아마존 상품 정보를 모아 주는 작은 프로그램입니다. 크롬에 한 번만 설치하세요.").classes("ss-help")
            ui.label("① 크롬 주소창에 chrome://extensions 를 넣고 엽니다.")
            ui.label("② 오른쪽 위 [개발자 모드]를 켭니다.")
            ui.label("③ [압축해제된 확장 프로그램을 로드]를 누르고 아래 폴더를 고릅니다.")
            with ui.row().classes("items-center gap-3 flex-wrap"):
                ui.label(str(EXTENSION_DIR)).classes("bg-slate-100 rounded px-3 py-2 break-all")
                ui.button("폴더 열기", on_click=lambda: self._open_folder(EXTENSION_DIR), icon="folder_open").props("outline")
            ui.label("④ 이 화면을 크롬에서 열어 새로고침한 뒤 아래 버튼을 누릅니다. 예전 버전을 쓰고 있었다면 확장 프로그램도 새로고침하세요.")
            status = ui.label("").classes("font-semibold")

            def show():
                status.set_text("연결됨" if self.autopilot.extension_seen() else "아직 연결 신호가 없습니다")

            async def pair():
                code = await self._call(CaptureService().create_pairing_code)
                if not code:
                    return
                try:
                    result = await ui.run_javascript(PAIR_SCRIPT % json.dumps(code), timeout=12)
                except TimeoutError:
                    result = {"ok": False, "error": ""}
                if result and result.get("ok"):
                    ui.notify("크롬과 연결했습니다.", type="positive")
                else:
                    ui.notify("확장 프로그램이 대답하지 않습니다. 크롬에서 이 화면을 열었는지, 설치 후 새로고침했는지 확인해 주세요. "
                              + str((result or {}).get("error") or ""), type="warning", multi_line=True, timeout=8000)

            ui.button("크롬과 연결", on_click=pair, icon="link").props("color=primary")
            show()
            ui.timer(3.0, show)

    def _spark_card(self) -> None:
        ui = self.ui
        with ui.card().classes("w-full rounded-xl border border-slate-200 p-5 gap-2"):
            ui.label("3. 스파크").classes("ss-card-title")
            if spark_program_ready():
                ui.label("이 컴퓨터에서 스파크 프로그램의 데이터 폴더를 찾았습니다. 자동 실행을 시작할 때 묶음을 바로 넣도록 고를 수 있습니다.")
            else:
                ui.label("이 컴퓨터에서 스파크 프로그램의 데이터 폴더를 찾지 못했습니다. 설치하고 한 번 실행하면 나타납니다. "
                         "없어도 묶음 폴더는 만들어집니다.")
            ui.label("스파크 로그인과 마지막 업로드는 직접 하셔야 합니다. 프로그램이 대신 접속할 수 있는 공식 연결 방법이 공개되어 있지 않습니다.").classes("ss-help")


PAIR_SCRIPT = """return await new Promise(resolve => {
  const finish = value => { window.removeEventListener('message', listen); clearTimeout(timer); resolve(value); };
  const listen = event => {
    if (event.source !== window || event.data?.source !== 'shopsource-capture-extension' || event.data?.type !== 'pair-result') return;
    finish({ok: event.data.ok === true, error: event.data.error || ''});
  };
  const timer = setTimeout(() => finish({ok: false, error: ''}), 8000);
  window.addEventListener('message', listen);
  window.postMessage({source: 'shopsource-studio-ui', type: 'pair', code: %s}, location.origin);
});"""
