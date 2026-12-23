"""What the screens and the background loop call.  One job at a time, whichever asks first."""
from __future__ import annotations

import logging
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ..paths import EXPORT_DIR
from ..security import redact_text
from . import http, orderdesk, store
from .coupang import Coupang
from .http import MallError
from .rules import blocked, goods_findings
from .sheets import read_invoices, supplier_sheet
from .smartstore import SmartStore
from .store import CONFIRMED, HOLD, NEW, REQUESTED, SENDING, SHIPPED

logger = logging.getLogger(__name__)
CONNECTORS = {"coupang": Coupang, "smartstore": SmartStore}
COUPANG_KEY_DAYS = 180
AUTO_MINUTES = 10
_LOCK = threading.RLock()
_SETTINGS_LOCK = threading.Lock()                           # separate, so a switch never waits for a mall


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Trade:
    def __init__(self, db=None, *, client_factory=None, keys=None, export_root: Path | None = None):
        self.db, self.export_root = db, export_root or EXPORT_DIR / "orders"
        self._factory, self._keys = client_factory, keys or http.load_keys

    # ---- connections ------------------------------------------------------------------------------

    def settings(self, channel: str) -> dict:
        return store.cache_get(f"settings:{channel}", {}, self.db)

    def save_settings(self, channel: str, values: dict) -> dict:
        with _SETTINGS_LOCK:
            merged = {**self.settings(channel), **values}
            store.cache_set(f"settings:{channel}", merged, self.db)
        return merged

    def licences(self) -> dict:
        return self.settings("seller")

    def client(self, channel: str):
        if channel not in CONNECTORS:
            raise MallError("이 쇼핑몰은 엑셀로 주고받습니다.")
        keys = self._keys(channel)
        if not keys:
            raise MallError("먼저 이 쇼핑몰을 연결해 주세요.")
        return (self._factory or CONNECTORS[channel])(keys, self.settings(channel))

    def connect(self, channel: str, access: str, secret: str, values: dict) -> str:
        """Store what the operator typed and prove it works.  The keys go to Windows, never into a file."""
        with _LOCK:
            if access.strip() or secret.strip():
                http.save_keys(channel, access, secret)
                values = {**values, "issued_on": date.today().isoformat()}
            elif channel in CONNECTORS and not self._keys(channel):
                raise MallError("쇼핑몰에서 받은 두 값을 빈칸에 넣은 다음 눌러 주세요. 받는 방법은 바로 위의 준비 순서에 있습니다.")
            self.save_settings(channel, {**values, "connected": False})
            result = self.client(channel).check()
            note = result.pop("note")
            self.save_settings(channel, {**result, "connected": True, "stopped": ""})
            return note

    def disconnect(self, channel: str) -> None:
        http.delete_keys(channel)
        self.save_settings(channel, {"connected": False})

    def state(self, channel: str) -> dict:
        settings = self.settings(channel)
        left = None
        if channel == "coupang" and settings.get("issued_on"):
            left = COUPANG_KEY_DAYS - (date.today() - date.fromisoformat(settings["issued_on"])).days
        return {"api": channel in CONNECTORS, "connected": bool(settings.get("connected")), "key_days_left": left,
                "stopped": settings.get("stopped") or "", "last": settings.get("last") or "", "auto": bool(self.settings("seller").get("auto"))}

    def _remember(self, channel: str, message: str) -> None:
        self.save_settings(channel, {"last": f"{datetime.now():%m월 %d일 %H:%M} · {message}"})

    # ---- products -------------------------------------------------------------------------------------

    def categories(self, words: str) -> dict[str, str]:
        """Naver categories whose path contains every word."""
        rows = store.cache_get("smartstore:categories", None, self.db)
        if not rows:
            with _LOCK:
                rows = self.client("smartstore").categories()
            store.cache_set("smartstore:categories", rows, self.db)
        parts = words.split()
        return {row["id"]: row["name"] for row in rows if parts and all(part in row["name"] for part in parts)} if parts else {}

    def findings(self, goods: dict, channel: str = ""):
        return goods_findings(goods, channel, self.licences(), self.db)

    def send(self, goods_id: int, channel: str) -> str:
        """Create a hidden product in the mall.  A product is never created twice."""
        with _LOCK:
            goods = store.get_goods(goods_id, self.db)
            stop = blocked(self.findings(goods, channel))
            if stop:
                raise MallError(stop)
            client, price = self.client(channel), store.sale_price(goods, channel, self.db)
            if not store.claim_listing(goods_id, channel, self.db):
                raise MallError("이미 올렸거나, 올라갔는지 확인이 필요한 상품입니다.")
            try:
                made = client.create(goods, price)
            except Exception as exc:
                if getattr(exc, "unsure", False):
                    store.save_listing(goods_id, channel, self.db, status=SENDING,
                                       message="대답을 받지 못했습니다. 쇼핑몰에 이 상품이 있는지 먼저 확인해 주세요.")
                else:
                    store.save_listing(goods_id, channel, self.db, status=store.FAILED, message=redact_text(exc, limit=300))
                raise
            store.save_listing(goods_id, channel, self.db, **made, price_sent=price, stock_sent=store.sellable(goods))
            return made["message"]

    def publish(self, goods_id: int, channel: str) -> str:
        with _LOCK:
            goods = store.get_goods(goods_id, self.db)
            stop = blocked(self.findings(goods, channel))
            if stop:
                raise MallError(stop)
            listing = self._listing(goods_id, channel)
            message = self.client(channel).publish(listing)
            store.save_listing(goods_id, channel, self.db, message=message)
            return message

    def look(self, goods_id: int, channel: str) -> str:
        with _LOCK:
            found = self.client(channel).look(self._listing(goods_id, channel))
            store.save_listing(goods_id, channel, self.db, **found)
            return found["message"] or "바뀐 것이 없습니다."

    def _listing(self, goods_id: int, channel: str) -> dict:
        listing = store.list_listings(self.db).get((goods_id, channel))
        if not listing or not listing["remote_id"]:
            raise MallError("아직 이 쇼핑몰에 올리지 않은 상품입니다.")
        return listing

    def price_changes(self, channel: str) -> list[dict]:
        """Products whose calculated price no longer matches what the mall shows."""
        listings, rows = store.list_listings(self.db), []
        for goods in store.list_goods(db=self.db):
            listing = listings.get((goods["goods_id"], channel))
            price = store.sale_price(goods, channel, self.db)
            if listing and listing["remote_id"] and price and listing["price_sent"] and price != listing["price_sent"]:
                rows.append({"goods_id": goods["goods_id"], "name": goods["name"], "old": listing["price_sent"], "new": price})
        return rows

    def push_prices(self, channel: str, goods_ids: list[int]) -> int:
        with _LOCK:
            client, done = self.client(channel), 0
            for row in self.price_changes(channel):
                if row["goods_id"] not in goods_ids:
                    continue
                listing = self._ready_for_changes(client, row["goods_id"], channel)
                if listing:
                    client.set_price(listing, row["new"])
                    store.save_listing(row["goods_id"], channel, self.db, price_sent=row["new"])
                    done += 1
            return done

    def _ready_for_changes(self, client, goods_id: int, channel: str) -> dict | None:
        """Coupang only accepts changes once a product is approved and has its sales number."""
        listing = self._listing(goods_id, channel)
        if channel == "coupang" and not listing["item_id"]:
            found = client.look(listing)
            store.save_listing(goods_id, channel, self.db, **found)
            listing.update(found)
        return listing if channel != "coupang" or listing["item_id"] else None

    def push_stock(self, channel: str) -> int:
        """Tell the mall the shared stock count where it differs from what was last sent."""
        with _LOCK:
            client, listings, done = self.client(channel), store.list_listings(self.db), 0
            for goods in store.list_goods(db=self.db):
                listing = listings.get((goods["goods_id"], channel))
                left = store.sellable(goods)
                if not listing or not listing["remote_id"] or listing["stock_sent"] == left:
                    continue
                listing = self._ready_for_changes(client, goods["goods_id"], channel)
                if listing:
                    client.set_stock(listing, left)
                    store.save_listing(goods["goods_id"], channel, self.db, stock_sent=left)
                    done += 1
            return done

    # ---- orders ----------------------------------------------------------------------------------------

    def collect(self, channel: str) -> dict:
        with _LOCK:
            client = self.client(channel)
            lines, cursor = client.collect(self.settings(channel).get("cursor"))
            seen = {line["line_id"] for line in lines}
            stats = store.save_orders(channel, lines, self.db)
            if channel == "coupang":  # its lists leave out cancelled orders, so look at those we still wait for
                rest = [order for order in store.list_orders((NEW, CONFIRMED, REQUESTED), channel, db=self.db) if order["line_id"] not in seen]
                for key, value in store.save_orders(channel, client.refresh(rest[:100]), self.db).items():
                    stats[key] += value
            self.save_settings(channel, {"cursor": cursor})  # only after everything is stored
            self._remember(channel, f"새 주문 {stats['new']}건")
            return stats

    def sync(self, channel: str) -> str:
        """Orders first, then stock, so the mall never gets a count that ignores its own sales."""
        with _LOCK:
            stats = self.collect(channel)
            moved = self.push_stock(channel)
            text = f"새 주문 {stats['new']}건, 바뀐 주문 {stats['changed']}건, 재고 맞춘 상품 {moved}개"
            self.save_settings(channel, {"stopped": ""})
            self._remember(channel, text)
            return text

    def confirm(self, order_ids: list[int]) -> dict:
        """Promise the mall that these orders will be sent, then read the address again."""
        with _LOCK:
            chosen = [order for order in store.list_orders((NEW,), db=self.db) if order["order_id"] in set(order_ids)]
            done, problems = 0, []
            for channel in dict.fromkeys(order["channel"] for order in chosen):
                rows = [order for order in chosen if order["channel"] == channel]
                if channel not in CONNECTORS:
                    done += store.set_status([row["order_id"] for row in rows], CONFIRMED, self.db)
                    continue
                client = self.client(channel)
                for start in range(0, len(rows), client.batch):
                    part = rows[start:start + client.batch]
                    results = client.confirm(part)
                    good = [row for row in part if not results[row["line_id"]]]
                    problems += [f"{row['receiver'] or row['order_no']}: {results[row['line_id']]}" for row in part if results[row["line_id"]]]
                    done += store.set_status([row["order_id"] for row in good], CONFIRMED, self.db)
                    if good:
                        store.save_orders(channel, client.refresh(good), self.db)
            return {"done": done, "problems": problems}

    def supplier_sheets(self, order_ids: list[int] | None = None) -> dict:
        """One Excel file per supplier for the confirmed orders."""
        with _LOCK:
            wanted = set(order_ids) if order_ids is not None else None
            orders = [order for order in store.list_orders((CONFIRMED,), db=self.db) if wanted is None or order["order_id"] in wanted]
            unknown = [order for order in orders if order["goods_id"] is None]
            orders = [order for order in orders if order["goods_id"] is not None]
            files = []
            folder = self.export_root / f"{datetime.now():%Y-%m-%d_%H%M%S}"
            for supplier in dict.fromkeys(order["supplier"] for order in orders):
                rows = [order for order in orders if order["supplier"] == supplier]
                name = re.sub(r'[\\/:*?"<>|.\s]+', "_", supplier).strip("_")[:40] or "공급처_미정"
                target, number = folder / f"주문서_{name}.xlsx", 2
                while target.exists():
                    target, number = folder / f"주문서_{name}_{number}.xlsx", number + 1
                files.append(supplier_sheet(target, rows, supplier))
                store.set_status([row["order_id"] for row in rows], REQUESTED, self.db)
            return {"files": files, "folder": folder if files else None, "orders": len(orders), "unknown": len(unknown)}

    def read_invoice_file(self, data: bytes, filename: str, courier: str = "") -> dict:
        """The supplier's filled sheet, or a courier's own list.  ``courier`` is used where the file names none."""
        pairs, problems = orderdesk.match_invoices(read_invoices(data, filename), courier, self.db)
        done = 0
        for order, code, number in pairs:
            try:
                store.set_invoice(order["order_id"], code, number, self.db)
                done += 1
            except ValueError as exc:
                problems.append(f"{order['receiver'] or order['order_no']}: {exc}")
        return {"done": done, "problems": problems}

    def ship(self, order_ids: list[int] | None = None) -> dict:
        """Send invoice numbers to the malls.  Every order is read again first: a cancelled one stays here."""
        with _LOCK:
            wanted = set(order_ids) if order_ids is not None else None
            ready = lambda: [order for order in store.list_orders((CONFIRMED, REQUESTED), db=self.db) if order["invoice"]
                             and (wanted is None or order["order_id"] in wanted)]
            done, problems = 0, []
            for channel in dict.fromkeys(order["channel"] for order in ready()):
                rows = [order for order in ready() if order["channel"] == channel]
                if channel not in CONNECTORS:
                    done += store.set_status([row["order_id"] for row in rows], SHIPPED, self.db)
                    continue
                try:
                    client = self.client(channel)
                    for start in range(0, len(rows), client.batch):
                        part = rows[start:start + client.batch]
                        fresh = {line["line_id"]: line for line in client.refresh(part)}
                        store.save_orders(channel, list(fresh.values()), self.db)
                        now = {order["order_id"]: order for order in store.list_orders((CONFIRMED, REQUESTED, HOLD, SHIPPED), channel, db=self.db)}
                        go = []
                        for row in part:
                            current = now.get(row["order_id"])
                            if row["line_id"] not in fresh:
                                problems.append(f"{row['receiver']}: 쇼핑몰에서 주문을 다시 확인하지 못해 보내지 않았습니다.")
                            elif current is None or current["status"] == HOLD:
                                problems.append(f"{row['receiver']}: 취소되었거나 확인이 필요해 보내지 않았습니다.")
                            elif current["status"] == SHIPPED:
                                done += 1  # an earlier try did arrive
                            elif current["alert"]:
                                problems.append(f"{row['receiver']}: {current['alert']} 확인한 뒤 다시 눌러 주세요.")
                            else:
                                go.append(current)
                        results = client.ship(go) if go else {}
                        problems += [f"{row['receiver']}: {results[row['line_id']]}" for row in go if results[row["line_id"]]]
                        done += store.set_status([row["order_id"] for row in go if not results[row["line_id"]]], SHIPPED, self.db)
                except MallError as exc:
                    problems.append(f"{CONNECTORS[channel].label}: {exc}")
            return {"done": done, "problems": problems}

    # ---- background ---------------------------------------------------------------------------------------

    def auto_round(self) -> None:
        """Every connected mall gets its orders read and its stock corrected.

        Orders are confirmed only when the operator switched that on, and only the ones without any doubt.
        """
        self._auto_confirm()
        if not self.settings("seller").get("auto"):
            return
        for channel in CONNECTORS:
            state = self.state(channel)
            if not state["connected"] or state["stopped"]:
                continue
            try:
                self.sync(channel)
            except Exception as exc:  # noqa: BLE001 - one mall must not stop the others
                message = redact_text(exc, limit=200)
                logger.warning("Order collection failed for %s: %s", channel, getattr(exc, "code", type(exc).__name__))
                # A refused key or address will be refused again: wait for the operator instead of knocking.
                refused = isinstance(exc, MallError) and (exc.status in (401, 403, 429) or exc.code.startswith("GW."))
                self.save_settings(channel, {"stopped": message if refused else "", "last": f"{datetime.now():%m월 %d일 %H:%M} · {message}"})


    def _auto_confirm(self) -> None:
        if not orderdesk.due(self.db):
            return
        store.cache_set("orders:auto_day", str(date.today()), self.db)
        rules = orderdesk.auto_rules(self.db)
        try:
            chosen = [order["order_id"] for order in orderdesk.safe_to_confirm(self.db, rules["auto_most"])]
            confirmed = self.confirm(chosen) if chosen else {"done": 0, "problems": []}
            made = self.supplier_sheets(chosen) if confirmed["done"] else {"files": [], "folder": None}
            text = f"{confirmed['done']}건을 확인하고 공급처 주문서 {len(made['files'])}개를 만들었습니다." + (f" 확인하지 못한 주문 {len(confirmed['problems'])}건." if confirmed["problems"] else "")
            folder = str(made["folder"] or "")
        except Exception as exc:  # noqa: BLE001 - told on the order screen
            text, folder = redact_text(exc, limit=200), ""
        store.cache_set("orders:auto_result", {"when": f"{datetime.now():%m월 %d일 %H:%M}", "text": text, "folder": folder}, self.db)


class TradeLoop:
    def __init__(self, trade: Trade | None = None, minutes: float = AUTO_MINUTES):
        self.trade, self.seconds = trade or Trade(), minutes * 60
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="shopsource-trade", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.seconds):
            try:
                self.trade.auto_round()
            except Exception as exc:  # noqa: BLE001 - e.g. a briefly locked database
                logger.warning("Order loop error: %s", type(exc).__name__)


def key_deadline(days_left: int | None) -> str:
    if days_left is None:
        return ""
    if days_left <= 0:
        return "쿠팡 키의 기간이 끝났을 수 있습니다. WING에서 새로 발급해 주세요."
    if days_left <= 14:
        return f"쿠팡 키가 약 {days_left}일 뒤에 끝납니다. WING에서 다시 발급해 주세요."
    return f"쿠팡 키는 {date.today() + timedelta(days=days_left):%Y년 %m월 %d일}쯤 끝납니다."
